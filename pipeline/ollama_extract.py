"""Gemini で収支報告書の該当ページ画像から支出明細を JSON 化する。"""

from __future__ import annotations

import io
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pipeline.extract_cache import (
    ExtractCache,
    ExtractError,
    file_sha256,
    normalize_extracted,
    parse_model_json,
)
from pipeline.pdf_sections import select_expenditure_pages
from pipeline.progress import ProgressBar

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
MAX_PDF_BYTES = 45 * 1024 * 1024
DEFAULT_DPI = 160
MAX_IMAGE_SIDE = 800
JPEG_QUALITY = 70
DEFAULT_WORKERS = 5
MAX_GEMINI_ATTEMPTS = 12
_LOG_LOCK = threading.Lock()
_POPPLER_LOCK = threading.Lock()
_GEMINI_LOCK = threading.Lock()
_RESOLVED_POPPLER: str | None = None
_POPPLER_RESOLVED = False
_GEMINI_CLIENT = None
_ACTIVE_GEMINI_MODEL: str | None = None
_MODEL_NOTICE_SEEN: set[str] = set()

POPPLER_CANDIDATES = (
    Path(r"C:\poppler\Library\bin"),
    Path(r"C:\poppler\bin"),
    Path(r"C:\Program Files\poppler\Library\bin"),
    Path(r"C:\poppler"),
)

EXTRACT_PROMPT = (
    "政治資金収支報告書の支出ページ（その14 / その15）から支出行を漏れなく抽出してください。\n"
    "キーは短縮名のみ使うこと: p=支出の目的, a=金額(数値), d=年月日(YYYY-MM-DD), n=相手先名称, addr=相手先住所。\n"
    '出力は [{"p":"...","a":123,"d":"2024-01-01","n":"...","addr":"..."}] のJSON配列のみ。\n'
    "空行・小計・合計は除外し、1件もなければ [] を返すこと。"
)
IMAGE_PROMPT = "これらは支出ページの画像です。複数ある場合は全ページを対象にしてください。\n" + EXTRACT_PROMPT
TEXT_PROMPT = "以下は支出ページのテキストです。全ページを対象にしてください。\n" + EXTRACT_PROMPT + "\n---\n"


def compact_page_list(pages: list[int]) -> str:
    if not pages:
        return "[]"
    ranges: list[str] = []
    start = prev = pages[0]
    for number in pages[1:]:
        if number == prev + 1:
            prev = number
            continue
        ranges.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = number
    ranges.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(ranges)


def _locked_log(log, message: str) -> None:
    with _LOG_LOCK:
        log(message)


def _pdftoppm_names() -> tuple[str, ...]:
    if os.name == "nt":
        return ("pdftoppm.exe", "pdftoppm")
    return ("pdftoppm",)


def _bin_has_pdftoppm(directory: Path) -> bool:
    return any((directory / name).is_file() for name in _pdftoppm_names())


def _looks_like_poppler_bin(directory: Path) -> bool:
    return directory.is_dir() and _bin_has_pdftoppm(directory)


def _search_poppler_under(root: Path, *, depth: int = 3) -> Path | None:
    """root 自身と子フォルダから pdftoppm のある bin を探す。"""
    if not root.exists():
        return None
    if root.is_file():
        return root.parent if root.name.lower().startswith("pdftoppm") else None

    stack: list[tuple[Path, int]] = [(root, 0)]
    seen: set[Path] = set()
    while stack:
        current, level = stack.pop()
        try:
            resolved = current.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if _looks_like_poppler_bin(current):
            return current
        for child in (
            current / "Library" / "bin",
            current / "bin",
            current / "Library",
        ):
            if _looks_like_poppler_bin(child):
                return child
        if level >= depth or not current.is_dir():
            continue
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for child in entries:
            if child.is_dir():
                stack.append((child, level + 1))
    return None


def _discover_poppler_path() -> str | None:
    tried: list[Path] = []
    explicit = os.environ.get("POPPLER_PATH", "").strip().strip('"').strip("'")
    if explicit:
        raw = Path(explicit)
        tried.append(raw)
        found = _search_poppler_under(raw)
        if found:
            return str(found)
        parent = raw
        for _ in range(4):
            parent = parent.parent
            if not str(parent) or parent == parent.parent:
                break
            tried.append(parent)
            found = _search_poppler_under(parent)
            if found:
                return str(found)

    for candidate in POPPLER_CANDIDATES:
        tried.append(candidate)
        found = _search_poppler_under(candidate)
        if found:
            return str(found)
    return None


def resolve_poppler_path(*, force: bool = False) -> str | None:
    """POPPLER_PATH を優先し、無ければ C:\\poppler 配下などから pdftoppm を探す。"""
    global _RESOLVED_POPPLER, _POPPLER_RESOLVED
    with _POPPLER_LOCK:
        if _POPPLER_RESOLVED and not force:
            return _RESOLVED_POPPLER
        _RESOLVED_POPPLER = _discover_poppler_path()
        _POPPLER_RESOLVED = True
        if _RESOLVED_POPPLER:
            current_path = os.environ.get("PATH", "")
            if _RESOLVED_POPPLER.lower() not in current_path.lower():
                os.environ["PATH"] = _RESOLVED_POPPLER + os.pathsep + current_path
        return _RESOLVED_POPPLER


def _prepare_gray(image, size: int = 480):
    gray = image.convert("L")
    width, height = gray.size
    long_side = max(width, height)
    if long_side > size:
        scale = size / long_side
        from PIL import Image

        gray = gray.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))),
            resample=Image.Resampling.BILINEAR,
        )
    return gray


def _orientation_score(image) -> float:
    """横線の多さ・縦長・上側のインク量で、帳票として正立しているかを見る。"""
    gray = _prepare_gray(image)
    width, height = gray.size
    pixels = list(gray.getdata())
    horizontal_rules = 0
    for y in range(height):
        run = 0
        max_run = 0
        for value in pixels[y * width : (y + 1) * width]:
            if value < 90:
                run += 1
                if run > max_run:
                    max_run = run
            else:
                run = 0
        if max_run >= width * 0.55:
            horizontal_rules += 1
    top_h = max(1, int(height * 0.35))
    top_dark = sum(1 for value in pixels[: top_h * width] if value < 140)
    bottom_dark = sum(1 for value in pixels[(height - top_h) * width :] if value < 140)
    top_bias = (top_dark - bottom_dark) / max(1, top_h * width)
    portrait_bonus = 80.0 if height >= width else 0.0
    return portrait_bonus + horizontal_rules * 3.0 + top_bias * 12.0


def upright_document_image(image):
    """横向き（幅 > 高さ）なら時計回り 90/270 度のうち表が正立する方へ回す。"""
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(image) or image
    image = image.convert("RGB")
    if image.width <= image.height:
        return image
    clockwise_90 = image.transpose(Image.Transpose.ROTATE_270)
    clockwise_270 = image.transpose(Image.Transpose.ROTATE_90)
    return max((clockwise_90, clockwise_270), key=_orientation_score)


def resize_for_gemini(image, *, max_side: int = MAX_IMAGE_SIDE):
    """長辺が max_side を超える画像だけ縮小する（拡大はしない）。"""
    from PIL import Image

    width, height = image.size
    if width <= max_side and height <= max_side:
        return image
    scale = min(max_side / width, max_side / height)
    new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    return image.resize(new_size, Image.Resampling.LANCZOS)


def pil_to_jpeg_bytes(image, *, quality: int = JPEG_QUALITY) -> bytes:
    """PIL Image を Gemini 送信用の縮小 JPEG バイト列にする。"""
    upright = resize_for_gemini(upright_document_image(image))
    buffer = io.BytesIO()
    upright.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def encode_page_image(image, *, quality: int = JPEG_QUALITY) -> bytes:
    return pil_to_jpeg_bytes(image, quality=quality)


def _contiguous_ranges(page_numbers: list[int]) -> list[tuple[int, int]]:
    if not page_numbers:
        return []
    ranges: list[tuple[int, int]] = []
    start = prev = page_numbers[0]
    for number in page_numbers[1:]:
        if number == prev + 1:
            prev = number
            continue
        ranges.append((start, prev))
        start = prev = number
    ranges.append((start, prev))
    return ranges


def render_pdf_pages(path: Path, page_numbers: list[int], *, dpi: int = DEFAULT_DPI) -> list[bytes]:
    try:
        from pdf2image import convert_from_path
    except ImportError as exc:
        raise ExtractError(
            "pdf2image がインストールされていません。pip install -r requirements.txt"
        ) from exc

    poppler = resolve_poppler_path()
    if not poppler:
        raise ExtractError(
            "PDF の画像化に Poppler が必要です。"
            r" POPPLER_PATH を設定するか、C:\poppler\Library\bin に配置してください。"
        )
    kwargs: dict[str, Any] = {"dpi": dpi, "poppler_path": poppler, "thread_count": 1}

    images_by_page: dict[int, bytes] = {}
    try:
        for first, last in _contiguous_ranges(page_numbers):
            frames = convert_from_path(
                str(path),
                first_page=first,
                last_page=last,
                **kwargs,
            )
            expected = last - first + 1
            if len(frames) != expected:
                raise ExtractError(
                    f"ページ {first}-{last} を画像化できませんでした: {path.name}"
                )
            for offset, frame in enumerate(frames):
                images_by_page[first + offset] = encode_page_image(frame)
    except ExtractError:
        raise
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if "poppler" in message.lower() or "pdftoppm" in message.lower():
            raise ExtractError(
                "PDF の画像化に Poppler が必要です。Windows なら Poppler を入れ、"
                "POPPLER_PATH に bin フォルダを指定してください。"
            ) from exc
        raise ExtractError(f"PDF の画像化に失敗しました: {path} ({exc})") from exc
    return [images_by_page[number] for number in page_numbers]


def gemini_api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()


def gemini_status(model: str = DEFAULT_GEMINI_MODEL) -> str | None:
    try:
        from google import genai  # noqa: F401
    except ImportError:
        return "google-genai がありません。py -m pip install -r requirements.txt"
    if not gemini_api_key():
        return "GEMINI_API_KEY が未設定です。.env に Google AI Studio のキーを書いてください。"
    return None


def _gemini_client():
    global _GEMINI_CLIENT
    with _GEMINI_LOCK:
        if _GEMINI_CLIENT is None:
            from google import genai

            key = gemini_api_key()
            if not key:
                raise ExtractError("GEMINI_API_KEY が未設定です。.env にキーを書いてください。")
            _GEMINI_CLIENT = genai.Client(api_key=key)
        return _GEMINI_CLIENT


def _generate_config(*, thinking_mode: str = "budget0"):
    """thinking_mode: budget0 / minimal / off。2.5 は budget=0、3.6 は budget=0 が 400 になる。"""
    from google.genai import types

    kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
    }
    if thinking_mode == "budget0":
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    elif thinking_mode == "minimal":
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)
    return types.GenerateContentConfig(**kwargs)


def _is_invalid_argument(exc: BaseException) -> bool:
    message = str(exc)
    lowered = message.lower()
    return "invalid_argument" in lowered or "invalid argument" in lowered or (
        "400" in message and "argument" in lowered
    )


def _unavailable_replacement(exc: BaseException) -> str | None:
    """404 'no longer available to new users' のとき、Google が示す後継モデル名を返す。"""
    message = str(exc)
    if "404" not in message and "not_found" not in message.lower() and "not found" not in message.lower():
        return None
    match = re.search(r"use models/([A-Za-z0-9._-]+)", message)
    if match:
        return match.group(1)
    return None


def _note_model_switch(requested: str, actual: str, log=print) -> None:
    key = f"{requested}->{actual}"
    with _GEMINI_LOCK:
        if key in _MODEL_NOTICE_SEEN:
            return
        _MODEL_NOTICE_SEEN.add(key)
    _locked_log(log, f"[gemini] {requested} は新規キーでは利用できないため {actual} を使用します")


def _is_retryable_gemini(exc: BaseException) -> bool:
    return _is_rate_limited(exc) or _is_transient_http(exc)


def _generate_content_resilient(client, model: str, contents, config):
    """429 / 503 は tenacity の指数バックオフでリトライし、強制停止しない。"""
    try:
        from tenacity import (
            Retrying,
            retry_if_exception,
            stop_after_attempt,
            wait_exponential_jitter,
        )
    except ImportError:
        last_error: Exception | None = None
        for attempt in range(MAX_GEMINI_ATTEMPTS):
            try:
                return client.models.generate_content(
                    model=model, contents=contents, config=config
                )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if _is_retryable_gemini(exc):
                    time.sleep(backoff_seconds(exc, attempt))
                    continue
                raise
        raise last_error  # type: ignore[misc]

    retrying = Retrying(
        stop=stop_after_attempt(MAX_GEMINI_ATTEMPTS),
        wait=wait_exponential_jitter(initial=1, exp_base=2, max=60),
        retry=retry_if_exception(_is_retryable_gemini),
        reraise=True,
    )
    for attempt in retrying:
        with attempt:
            return client.models.generate_content(
                model=model, contents=contents, config=config
            )
    raise ExtractError("Gemini 抽出に失敗しました")


def _is_rate_limited(exc: BaseException) -> bool:
    message = str(exc)
    lowered = message.lower()
    return (
        "429" in message
        or "resource_exhausted" in lowered
        or "resource exhausted" in lowered
        or "rate limit" in lowered
        or "ratelimit" in lowered
        or "too many requests" in lowered
        or ("quota" in lowered and "exceed" in lowered)
    )


def _is_transient_http(exc: BaseException) -> bool:
    lowered = str(exc).lower()
    return any(
        token in lowered
        for token in (
            "unavailable",
            "overloaded",
            "deadline exceeded",
            "timeout",
            "temporarily",
            " 500",
            " 502",
            " 503",
            "internal server error",
        )
    )


def backoff_seconds(exc: BaseException, attempt: int) -> float:
    """429 / 一時障害の待ち秒。Retry-After があればそれを使い、なければ指数バックオフ+ジッタ。"""
    message = str(exc)
    match = re.search(r"retry[- ]after[:\s]*([0-9]+(?:\.[0-9]+)?)", message, re.I)
    if match:
        return min(90.0, float(match.group(1)))
    match = re.search(r"retry in ([0-9]+(?:\.[0-9]+)?)\s*s", message, re.I)
    if match:
        return min(90.0, float(match.group(1)))
    delay = min(60.0, float(2**attempt))
    return delay + random.uniform(0.0, delay * 0.25)


def _image_part(image: bytes):
    from google.genai import types

    return types.Part.from_bytes(data=image, mime_type="image/jpeg")


THINKING_MODES = ("budget0", "minimal", "off")


def _format_page_texts(pages: list[int], texts: list[str]) -> str:
    chunks: list[str] = []
    for page_no in pages:
        body = texts[page_no - 1] if 0 < page_no <= len(texts) else ""
        chunks.append(f"[p.{page_no}]\n{body.strip()}")
    return "\n\n".join(chunks)


def _chat_gemini(
    model: str,
    *,
    prompt: str,
    images: list[bytes] | None = None,
    log=print,
) -> dict[str, Any]:
    """テキストまたは画像を1リクエストで送る。"""
    from google.genai import types

    global _ACTIVE_GEMINI_MODEL
    parts: list[Any] = []
    if images:
        parts.extend(_image_part(image) for image in images)
    parts.append(types.Part.from_text(text=prompt))
    contents = [types.Content(role="user", parts=parts)]
    with _GEMINI_LOCK:
        current_model = _ACTIVE_GEMINI_MODEL or model
    thinking_index = 0
    last_error: Exception | None = None
    for _ in range(MAX_GEMINI_ATTEMPTS):
        thinking_mode = THINKING_MODES[thinking_index]
        try:
            response = _generate_content_resilient(
                _gemini_client(),
                current_model,
                contents,
                _generate_config(thinking_mode=thinking_mode),
            )
            content = getattr(response, "text", None) or ""
            with _GEMINI_LOCK:
                _ACTIVE_GEMINI_MODEL = current_model
            return parse_model_json(content)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            replacement = _unavailable_replacement(exc)
            if replacement and replacement != current_model:
                _note_model_switch(current_model, replacement, log)
                current_model = replacement
                thinking_index = 0
                continue
            if thinking_index < len(THINKING_MODES) - 1 and _is_invalid_argument(exc):
                thinking_index += 1
                continue
            raise ExtractError(f"Gemini 抽出に失敗しました: {exc}") from exc
    raise ExtractError(f"Gemini 抽出に失敗しました: {last_error}")


def _is_false_table(payload: dict[str, Any]) -> bool:
    value = payload.get("has_expenditure_table")
    if value is False or value in {0, "0", "false", "False", "no", "なし"}:
        return True
    return False


def extract_pdf(
    path: Path,
    *,
    model: str = DEFAULT_GEMINI_MODEL,
    cache: ExtractCache | None = None,
    force: bool = False,
    dpi: int = DEFAULT_DPI,
    log=print,
) -> dict[str, Any]:
    if path.stat().st_size > MAX_PDF_BYTES:
        raise ExtractError(f"PDF が大きすぎます ({path.stat().st_size:,} bytes): {path}")

    digest = file_sha256(path)
    if cache and not force:
        cached = cache.get(digest)
        if cached:
            return cached

    pages, source, page_texts = select_expenditure_pages(path)
    if not pages:
        result = {
            "politician_name": "",
            "source_pdf": path.name,
            "expenditures": [],
            "model": "local-none",
            "sha256": digest,
            "pages": [],
            "page_source": "none",
        }
        _locked_log(log, f"[gemini] {path.name}: その14/15なし → 支出0件 (Gemini未送信)")
        if cache:
            cache.set(digest, result)
        return result

    try:
        from google import genai  # noqa: F401
    except ImportError as exc:
        raise ExtractError("google-genai がインストールされていません。pip install -r requirements.txt") from exc
    if not gemini_api_key():
        raise ExtractError("GEMINI_API_KEY が未設定です。.env にキーを書いてください。")

    page_label = compact_page_list(pages)
    images: list[bytes] | None = None
    if source == "text":
        prompt = TEXT_PROMPT + _format_page_texts(pages, page_texts)
        _locked_log(log, f"[gemini] {path.name}: テキスト層その14/15 {page_label} ({len(pages)}頁・画像なし)")
    else:
        prompt = IMAGE_PROMPT
        if source == "ocr":
            _locked_log(log, f"[gemini] {path.name}: OCRでその14/15 {page_label} ({len(pages)}頁)")
        else:
            _locked_log(log, f"[gemini] {path.name}: その14/15 {page_label} ({len(pages)}頁)")
        images = render_pdf_pages(path, pages, dpi=dpi)
    try:
        payload = _chat_gemini(model, prompt=prompt, images=images, log=log)
        if source != "text" and _is_false_table(payload):
            _locked_log(log, f"[gemini] {path.name}: 支出明細表なし ({len(pages)}頁/1リクエスト)")
            rows: list[dict[str, Any]] = []
            politician = ""
        else:
            normalized = normalize_extracted(payload, path.name)
            politician = normalized.get("politician_name") or ""
            rows = normalized["expenditures"]
            mode = "テキスト" if source == "text" else f"{len(pages)}頁画像"
            _locked_log(log, f"[gemini] {path.name}: {len(rows)} 件 ({mode}/1リクエスト)")
    except Exception as exc:  # noqa: BLE001
        raise ExtractError(f"Gemini での抽出に失敗しました: {path} ({exc})") from exc

    result = {
        "politician_name": politician,
        "source_pdf": path.name,
        "expenditures": rows,
        "model": _ACTIVE_GEMINI_MODEL or model,
        "sha256": digest,
        "pages": pages,
        "page_source": source,
    }
    if cache:
        cache.set(digest, result)
    return result


def extract_pdfs_parallel(
    paths: list[Path],
    *,
    model: str = DEFAULT_GEMINI_MODEL,
    cache: ExtractCache | None = None,
    force: bool = False,
    workers: int = DEFAULT_WORKERS,
    dpi: int = DEFAULT_DPI,
    limit: int | None = None,
    log=print,
    progress: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    documents: list[dict[str, Any]] = []
    pending: list[Path] = []
    skipped_cached = 0
    for path in paths:
        if cache and not force:
            cached = cache.get(file_sha256(path))
            if cached:
                skipped_cached += 1
                continue
        pending.append(path)
        if limit is not None and limit > 0 and len(pending) >= limit:
            break

    failures: list[str] = []
    worker_count = max(1, min(workers, len(pending))) if pending else 1
    poppler = resolve_poppler_path()
    limit_note = f" / 上限 {limit} 件" if limit is not None and limit > 0 else ""
    _locked_log(
        log,
        f"[gemini] 解析済み {skipped_cached} 件をスキップ / 新規 {len(pending)} 件を最大 {worker_count} 並列 ({model})"
        + limit_note
        + (f" / Poppler {poppler}" if poppler else ""),
    )

    def run(path: Path) -> dict[str, Any]:
        return extract_pdf(
            path,
            model=model,
            cache=cache,
            force=force,
            dpi=dpi,
            log=log,
        )

    with ProgressBar(total=len(pending), desc="Gemini抽出", unit="件", disable=not progress) as bar:
        bar.set_postfix(cached=skipped_cached, new=0, fail=0)
        if not pending:
            return documents, failures
        done_new = 0
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = {pool.submit(run, path): path for path in pending}
            for future in as_completed(futures):
                path = futures[future]
                try:
                    documents.append(future.result())
                    done_new += 1
                except ExtractError as exc:
                    failures.append(str(exc))
                    _locked_log(log, f"[gemini] スキップ: {exc}")
                except Exception as exc:  # noqa: BLE001
                    failures.append(f"{path}: {exc}")
                    _locked_log(log, f"[gemini] スキップ: {path} ({exc})")
                bar.update(1)
                bar.set_postfix(cached=skipped_cached, new=done_new, fail=len(failures))
    if cache:
        cache.save()
    return documents, failures
