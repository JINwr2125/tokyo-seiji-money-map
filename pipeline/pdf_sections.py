"""収支報告書 PDF から「その14 / その15」ページ番号を拾う。"""

from __future__ import annotations

import os
import re
import threading
import unicodedata
from pathlib import Path

SECTION_RE = re.compile(
    r"その\s*[第]?\s*[1１][4４]|その\s*[第]?\s*[1１][5５]|経常経費の内訳|政治活動費の内訳",
    re.MULTILINE,
)
HEADER_14_15_RE = re.compile(
    r"その\s*[第]?\s*14|その\s*[第]?\s*15"
)
EXPENSE_WORD_RE = re.compile(r"経常経費|政治活動費|经常经费|政治活动费")
SONO_NUM_RE = re.compile(
    r"その\s*[第]?\s*(\d{1,3})|[\(（]\s*の\s*(\d{1,3})\s*[\)）]|[\(（]\s*その\s*(\d{1,3})\s*[\)）]"
)
STOP_RE = re.compile(r"宣誓書|領収書の写し|領収書を添付")
CONTINUE_RE = re.compile(r"続き|支出先|金\s*額|年月日|相手先")
OTHER_FORM_RE = re.compile(r"その\s*[第]?\s*[1１][0-36-9]")

HEADER_LINES = 15
HEADER_CHARS = 500
OCR_DPI = 120
OCR_PAGE_CHUNK = 10
HEADER_CROP = 0.38
EXPENSE_FORM_NUMBERS = {14, 15}
STOP_FORM_NUMBERS = {20}

_OCR_INIT_LOCK = threading.Lock()
_OCR_LOCAL = threading.local()
_OCR_AVAILABLE: bool | None = None


def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").replace("\u3000", " ")


def header_region(text: str) -> str:
    blob = _nfkc(text)
    lines = [line.strip() for line in blob.splitlines() if line.strip()][:HEADER_LINES]
    header = "\n".join(lines)
    if header:
        return header[:HEADER_CHARS]
    return blob[:HEADER_CHARS]


def sono_numbers(text: str) -> list[int]:
    numbers: list[int] = []
    for match in SONO_NUM_RE.finditer(_nfkc(text)):
        token = next((group for group in match.groups() if group), None)
        if not token:
            continue
        try:
            numbers.append(int(token))
        except ValueError:
            continue
    return numbers


def page_is_stop_section(text: str) -> bool:
    header = header_region(text)
    if STOP_RE.search(header) or STOP_RE.search(_nfkc(text)[:800]):
        return True
    return any(number in STOP_FORM_NUMBERS for number in sono_numbers(header))


def page_is_other_form(text: str) -> bool:
    header = header_region(text)
    if re.search(r"資産等の総括|資産等の項目", header):
        return True
    return any(number not in EXPENSE_FORM_NUMBERS for number in sono_numbers(header))


def page_is_expenditure_header(text: str) -> bool:
    header = header_region(text)
    numbers = sono_numbers(header)
    if any(number in EXPENSE_FORM_NUMBERS for number in numbers):
        return True
    return bool(HEADER_14_15_RE.search(header))


def page_is_expenditure_section(text: str) -> bool:
    return page_is_expenditure_header(text)


def page_looks_like_continuation(text: str) -> bool:
    blob = _nfkc(text)
    if page_is_expenditure_header(blob):
        return True
    if page_is_stop_section(blob) or page_is_other_form(blob):
        return False
    if OTHER_FORM_RE.search(blob) and not SECTION_RE.search(blob):
        return False
    return bool(CONTINUE_RE.search(blob))


def extract_page_text(page) -> str:
    try:
        text = page.extract_text() or ""
    except Exception:  # noqa: BLE001
        text = ""
    return _nfkc(text)


def select_pages_from_texts(texts: list[str]) -> list[int]:
    """全ページのヘッダーから その14/15 ブロックを漏れなく拾う。"""
    selected: list[int] = []
    in_expenditure = False
    for index, text in enumerate(texts, start=1):
        if page_is_stop_section(text):
            in_expenditure = False
            continue
        if page_is_expenditure_header(text):
            in_expenditure = True
            selected.append(index)
            continue
        if in_expenditure:
            if page_is_other_form(text):
                in_expenditure = False
                continue
            selected.append(index)
    return selected


def pages_until_stop(page_count: int, texts: list[str] | None = None) -> list[int]:
    """互換用。ヘッダー未検出時にページを丸投げしない。"""
    return []


def fallback_scan_page_numbers(page_count: int) -> list[int]:
    """ヘッダー未検出なら Gemini に送るページはない。"""
    return []


def _ocr_result_text(result) -> str:
    if result is None:
        return ""
    if isinstance(result, tuple):
        result = result[0]
    txts = getattr(result, "txts", None)
    if txts:
        return "\n".join(str(item) for item in txts if item)
    lines: list[str] = []
    for item in result or []:
        if isinstance(item, dict):
            lines.append(str(item.get("text") or item.get("txt") or ""))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            lines.append(str(item[1]))
        elif isinstance(item, str):
            lines.append(item)
    return "\n".join(line for line in lines if line)


def _limit_onnx_threads() -> None:
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "ORT_NUM_THREADS"):
        os.environ.setdefault(key, "1")


def _create_ocr_engine():
    _limit_onnx_threads()
    try:
        from rapidocr_onnxruntime import RapidOCR

        return RapidOCR()
    except Exception:  # noqa: BLE001
        pass
    try:
        from rapidocr import RapidOCR

        return RapidOCR()
    except Exception:  # noqa: BLE001
        return None


def _get_ocr_engine():
    """スレッドごとに独立した RapidOCR を持つ。推論はロックしない。"""
    global _OCR_AVAILABLE
    cached = getattr(_OCR_LOCAL, "engine", None)
    if cached is not None:
        return None if cached is False else cached
    with _OCR_INIT_LOCK:
        cached = getattr(_OCR_LOCAL, "engine", None)
        if cached is not None:
            return None if cached is False else cached
        if _OCR_AVAILABLE is False:
            _OCR_LOCAL.engine = False
            return None
        engine = _create_ocr_engine()
        if engine is None:
            _OCR_AVAILABLE = False
            _OCR_LOCAL.engine = False
            return None
        _OCR_AVAILABLE = True
        _OCR_LOCAL.engine = engine
        return engine


def _header_upright(image):
    """ヘッダーOCR用の軽い正立。画素スキャンはしない。"""
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(image) or image
    image = image.convert("RGB")
    if image.width > image.height:
        return image.transpose(Image.Transpose.ROTATE_270)
    return image


def _ocr_header_image(image) -> str:
    try:
        image = _header_upright(image)
    except Exception:  # noqa: BLE001
        return ""
    width, height = image.size
    crop_height = max(1, int(height * HEADER_CROP))
    crops = [
        image.crop((0, 0, width, crop_height)),
        image.crop((int(width * 0.55), 0, width, max(1, int(height * 0.22)))),
    ]

    engine = _get_ocr_engine()
    chunks: list[str] = []
    if engine is not None:
        try:
            import numpy as np

            for crop in crops:
                chunks.append(_ocr_result_text(engine(np.array(crop))))
        except Exception:  # noqa: BLE001
            pass
    if not any(chunks):
        try:
            import pytesseract

            for crop in crops:
                chunks.append(pytesseract.image_to_string(crop, lang="jpn+eng") or "")
        except Exception:  # noqa: BLE001
            pass
    return _nfkc("\n".join(chunks))


def _header_scan_should_stop(header_text: str, in_expenditure: bool) -> bool:
    if not in_expenditure:
        return False
    if page_is_stop_section(header_text):
        return True
    if page_is_other_form(header_text) and sono_numbers(header_text):
        return any(
            number in STOP_FORM_NUMBERS or number > 15 for number in sono_numbers(header_text)
        )
    return False


def _ocr_page_headers(path: Path, page_count: int) -> list[str]:
    try:
        from pdf2image import convert_from_path
        from pipeline.ollama_extract import resolve_poppler_path
    except ImportError:
        return []

    poppler = resolve_poppler_path()
    if not poppler:
        return []

    texts: list[str] = []
    in_expenditure = False
    kwargs = {
        "dpi": OCR_DPI,
        "fmt": "jpeg",
        "poppler_path": poppler,
        "thread_count": 1,
    }
    page_no = 1
    while page_no <= page_count:
        last = min(page_no + OCR_PAGE_CHUNK - 1, page_count)
        try:
            frames = convert_from_path(
                str(path),
                first_page=page_no,
                last_page=last,
                **kwargs,
            )
        except Exception:  # noqa: BLE001
            texts.extend([""] * (last - page_no + 1))
            page_no = last + 1
            continue
        if not frames:
            texts.extend([""] * (last - page_no + 1))
            page_no = last + 1
            continue
        stop = False
        for frame in frames:
            header_text = _ocr_header_image(frame)
            texts.append(header_text)
            if page_is_expenditure_header(header_text):
                in_expenditure = True
            elif _header_scan_should_stop(header_text, in_expenditure):
                stop = True
                break
        if stop:
            break
        page_no = last + 1
    if len(texts) < page_count:
        texts.extend([""] * (page_count - len(texts)))
    return texts


def load_pdf_page_texts(path: Path) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf がインストールされていません。pip install -r requirements.txt") from exc

    reader = PdfReader(str(path))
    return [extract_page_text(page) for page in reader.pages]


def select_expenditure_pages(path: Path) -> tuple[list[int], str, list[str]]:
    """1始まりのページ番号と選定方法 (text / ocr / none)。未検出なら Gemini に送らない。
    第3戻り値はテキスト層の全ページ本文（スキャンPDFなら空）。"""
    texts = load_pdf_page_texts(path)
    page_count = len(texts)
    extracted_chars = sum(len(re.sub(r"\s+", "", text)) for text in texts)
    selected = select_pages_from_texts(texts)
    if selected and extracted_chars >= 30:
        return selected, "text", texts

    ocr_texts = _ocr_page_headers(path, page_count)
    ocr_selected = select_pages_from_texts(ocr_texts) if any(ocr_texts) else []
    if ocr_selected:
        return ocr_selected, "ocr", []
    return [], "none", []
