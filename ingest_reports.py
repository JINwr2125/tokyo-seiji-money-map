#!/usr/bin/env python3
"""東京都選管の政治資金収支報告書 PDF を取得し、Gemini で支出を抽出して GeoJSON を更新する。

処理:
  1. 都選管の公表ページから PDF リンクを収集
  2. その14/その15ページだけ画像化し、Gemini 2.0 Flash-Lite で支出明細を JSON 化
  3. 住所を無料 API でジオコード（キャッシュ付き）
  4. 店舗単位に集計し、web/public/data/payees.geojson を上書き

使い方:
  python ingest_reports.py --dry-run --limit 5
    python ingest_reports.py --from-pdf-dir tmp/pdfs --workers 5 --skip-nominatim
  python ingest_reports.py --self-check
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from aggregate_expenditures import (
    _row_to_expenditure,
    aggregate_payees,
    print_summary,
    to_geojson,
)
from pipeline.extract_cache import (
    ExtractCache,
    file_sha256,
    flatten_expenditures,
    merge_cached_documents,
    normalize_extracted,
    normalize_report_date,
    parse_model_json,
)
from pipeline.geocode import geocode_aggregates_free, should_skip_geocode
from pipeline.ollama_extract import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_WORKERS,
    JPEG_QUALITY,
    MAX_IMAGE_SIDE,
    backoff_seconds,
    extract_pdfs_parallel,
    gemini_status,
    pil_to_jpeg_bytes,
    resolve_poppler_path,
    upright_document_image,
)
from pipeline.pdf_sections import (
    fallback_scan_page_numbers,
    page_is_expenditure_section,
    select_pages_from_texts,
)
from pipeline.progress import write_log
from pipeline.scraper import (
    DEFAULT_PERIODIC_URL,
    DEFAULT_USER_AGENT,
    collect_pdf_and_listing_links,
    crawl_pdf_links,
    download_pdfs,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_PDF_DIR = ROOT / "tmp" / "pdfs"
DEFAULT_EXTRACTED = ROOT / "data" / "extracted_expenditures.json"
DEFAULT_OUTPUT = ROOT / "output" / "payees.geojson"
DEFAULT_WEB_OUTPUT = ROOT / "web" / "public" / "data" / "payees.geojson"
DEFAULT_CACHE = ROOT / ".geocode_cache.json"
DEFAULT_EXTRACT_CACHE = ROOT / ".extract_cache.json"
DEFAULT_PARSED_DIR = ROOT / "tmp" / "parsed"


def _configure_stdio() -> None:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except AttributeError:
            pass


ENV_FILENAMES = (".env", ".env.local")


def _decode_env_bytes(raw: bytes) -> str:
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    for encoding in ("utf-8", "utf-8-sig", "cp932"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _apply_env_text(text: str) -> None:
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lstrip("\ufeff")
        value = value.strip().strip("'").strip('"')
        if not key:
            continue
        current = os.environ.get(key)
        if current is None or not str(current).strip():
            os.environ[key] = value


def _candidate_env_files(explicit: Path | None) -> list[Path]:
    found: list[Path] = []
    if explicit is not None:
        found.append(explicit.expanduser())
    try:
        from dotenv import find_dotenv

        for name in ENV_FILENAMES:
            located = find_dotenv(filename=name, usecwd=True)
            if located:
                found.append(Path(located))
            from_script = find_dotenv(filename=name, usecwd=False)
            if from_script:
                found.append(Path(from_script))
    except ImportError:
        pass
    for base in (ROOT, Path.cwd()):
        for name in ENV_FILENAMES:
            found.append(base / name)
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in found:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(resolved)
    return unique


def load_env(explicit: Path | None = None) -> list[Path]:
    loaded: list[Path] = []
    try:
        from dotenv import load_dotenv
    except ImportError:
        load_dotenv = None  # type: ignore[assignment]

    for path in _candidate_env_files(explicit):
        if not path.is_file():
            continue
        if load_dotenv is not None:
            try:
                load_dotenv(path, override=False, encoding="utf-8-sig")
            except TypeError:
                load_dotenv(path, override=False)
        _apply_env_text(_decode_env_bytes(path.read_bytes()))
        loaded.append(path)
    return loaded


def report_env_status(loaded: list[Path], searched: list[Path]) -> None:
    print("[env] 読み込み対象:")
    for path in searched:
        mark = "OK" if path in loaded else ("なし" if not path.exists() else "未読込")
        print(f"  [{mark}] {path}")
    if loaded:
        print("[env] 実際に読んだファイル:")
        for path in loaded:
            print(f"  {path}")
    else:
        print("[env] .env / .env.local が見つかりません。`.env.example` を `.env` にコピーしてください。")
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    print(f"[env] GEMINI_API_KEY: {'設定済み' if key.strip() else '未設定'}")
    print(f"[env] POPPLER_PATH: {os.environ.get('POPPLER_PATH', '').strip() or '(未設定)'}")
    poppler = resolve_poppler_path(force=True)
    if poppler:
        print(f"[env] Poppler: {poppler}")
    else:
        print("[env] Poppler: 見つかりません。C:\\poppler に入れるか POPPLER_PATH を設定してください。")
    status = gemini_status()
    if status:
        print(f"[env] Gemini: {status}")
    else:
        print(f"[env] Gemini: 接続準備OK / モデル {DEFAULT_GEMINI_MODEL}")


def run_self_check() -> None:
    html = """
    <html><body>
      <a href="/documents/d/senkyo/20260325-06tsuika01">井上勇一郎後援会（PDF形式：105KB）</a>
      <a href="/documents/d/senkyo/06_gaiyo">政治資金収支報告書の概要本文（PDF形式:586KB）</a>
      <a href="/organization/shuushihoukoku-syokan/shikin20251120">令和6年分定期公表</a>
      <a href="/organization/shuushihoukoku-syokan/shikin20251120/komei20251120">公明党</a>
      <a href="/organization/shuushihoukoku-syokan/shikin20251120/kokkai20251120">国会議員関係政治団体（再掲）</a>
      <a href="/organization/shuushihoukoku-syokan/seijishikin-tsuika20260325">追加公表</a>
      <a href="/organization/shuushihoukoku-syokan_this_is_branch/shikin20241121">令和5年分定期公表</a>
      <a href="/organization/shuushihoukoku-kouhou">政治資金収支報告書の概要</a>
      <a href="/documents/d/global/logo.svg">ロゴ</a>
    </body></html>
    """
    base = "https://www.senkyo.metro.tokyo.lg.jp/organization/shuushihoukoku-syokan/x"
    pdfs, pages = collect_pdf_and_listing_links(html, base, slugs={"shikin20251120"})
    if len(pdfs) != 1 or "20260325-06tsuika01" not in pdfs[0].url:
        raise AssertionError(f"PDF リンク抽出が想定と違います: {pdfs}")
    if any("kouhou" in page for page in pages):
        raise AssertionError(f"概要ページを辿ってはいけません: {pages}")
    if any("kokkai" in page for page in pages):
        raise AssertionError(f"国会議員関係の再掲を辿ってはいけません: {pages}")
    if any("tsuika" in page or "20241121" in page for page in pages):
        raise AssertionError(f"別年次・追加公表を辿ってはいけません: {pages}")
    if not any("komei20251120" in page for page in pages):
        raise AssertionError(f"政党支部ページを辿るべきです: {pages}")

    payload = parse_model_json(
        '```json\n{"politician_name":"テスト","expenditures":[{"payee_name":"日本交通","amount":1200}]}\n```'
    )
    if payload["politician_name"] != "テスト":
        raise AssertionError("JSON フェンス除去が失敗しました")
    fenced = parse_model_json(
        '以下です。\n```json\n[{"p":"事務所費","a":"1,200","d":"R6/10/21","n":"日本交通","addr":"東京都新宿区"}]\n```\n以上'
    )
    short_row = normalize_extracted(fenced, "sample.pdf")["expenditures"][0]
    if (
        short_row["purpose"] != "事務所費"
        or short_row["amount"] != 1200
        or short_row["date"] != "2024-10-21"
        or short_row["payee_name"] != "日本交通"
        or short_row["payee_address"] != "東京都新宿区"
    ):
        raise AssertionError(f"短縮キーの展開が失敗しました: {short_row}")
    repaired = parse_model_json(
        '[{"purpose":"事務所費","amount":1200,"date":"2024-10-21","payee_name":"日本交通","payee_address":"東京都新宿区"}'
    )
    if not repaired.get("expenditures"):
        raise AssertionError("途中切れ JSON を json_repair で修復できるべきです")
    array_payload = parse_model_json(
        '[{"purpose":"事務所費","amount":"1,200","date":"R6/10/21","payee_name":"日本交通","payee_address":"東京都新宿区"}]'
    )
    normalized = normalize_extracted(array_payload, "sample.pdf")
    if len(normalized["expenditures"]) != 1:
        raise AssertionError("JSON 配列の支出行を正規化できません")
    row = normalized["expenditures"][0]
    if row["amount"] != 1200 or row["date"] != "2024-10-21" or row["purpose"] != "事務所費":
        raise AssertionError(f"カラム正規化が想定と違います: {row}")
    if normalize_report_date("令和6年10月21日") != "2024-10-21":
        raise AssertionError("和暦日付の変換に失敗しました")
    totals = normalize_extracted(
        {
            "expenditures": [
                {
                    "purpose": "合計",
                    "amount": 999,
                    "payee_name": "合計",
                    "payee_address": "東京都",
                }
            ]
        },
        "sample.pdf",
    )
    if totals["expenditures"]:
        raise AssertionError("集計行を除外すべきです")
    if not page_is_expenditure_section("（その14）経常経費の内訳"):
        raise AssertionError("その14 ページ判定が失敗しました")
    if not page_is_expenditure_section("その１５ 政治活動費の内訳"):
        raise AssertionError("その15 ページ判定が失敗しました")
    if page_is_expenditure_section("その13 収入の内訳"):
        raise AssertionError("その13 を支出ページと誤認しています")
    long_form = (
        ["その1 収支の総括表", "その13 収入の内訳"]
        + ["その14 経常経費の内訳"]
        + ["続き"] * 20
        + ["その15 政治活動費の内訳"]
        + ["その15 続き"] * 5
        + ["その20 宣誓書", "領収書の写し"]
    )
    selected_long = select_pages_from_texts(long_form)
    if selected_long != list(range(3, 30)):
        raise AssertionError(f"20ページ超のその14/15を取りこぼしています: {selected_long}")
    late_start = ["表紙", "その1 総括表"] + ["資産"] * 12 + ["その14 経常経費の内訳", "続き", "その20 宣誓書"]
    if select_pages_from_texts(late_start) != [15, 16]:
        raise AssertionError("後半から始まるその14を取りこぼしています")
    if select_pages_from_texts(["表紙", "その1 総括表", "その13 収入", "その20 宣誓書"]) != []:
        raise AssertionError("その14/15が無い PDF を支出対象にしてはいけません")
    if fallback_scan_page_numbers(1) != []:
        raise AssertionError("ヘッダー未検出時にページを丸投げしない")
    if fallback_scan_page_numbers(10) != []:
        raise AssertionError("ヘッダー未検出時に 2〜5 ページを送ってはいけない")
    if not should_skip_geocode("155Almaden Blvd, 6th Floor San Jose, CA USA", "Zoom"):
        raise AssertionError("海外住所はジオコードをスキップすべきです")
    if not should_skip_geocode("参政党東京都第21支部", "参政党東京都第21支部"):
        raise AssertionError("団体名のみの行はジオコードをスキップすべきです")
    if should_skip_geocode("東京都新宿区西新宿2-8-1", "東京都庁"):
        raise AssertionError("国内住所までスキップしてはいけません")
    poppler = resolve_poppler_path(force=True)
    if Path(r"C:\poppler").exists():
        if not poppler:
            raise AssertionError(r"C:\poppler があるのに pdftoppm を見つけられません")
        if not (Path(poppler) / "pdftoppm.exe").is_file() and not (Path(poppler) / "pdftoppm").is_file():
            raise AssertionError(f"解決した Poppler パスに pdftoppm がありません: {poppler}")
    from PIL import Image, ImageDraw

    landscape = Image.new("RGB", (200, 100), "white")
    draw = ImageDraw.Draw(landscape)
    draw.rectangle((10, 40, 190, 52), fill="black")
    upright = upright_document_image(landscape)
    if upright.height < upright.width:
        raise AssertionError("横向きスキャンを縦向きに直すべきです")
    from io import BytesIO

    huge = Image.new("RGB", (2400, 1800), "white")
    jpeg = pil_to_jpeg_bytes(huge)
    sent = Image.open(BytesIO(jpeg))
    if max(sent.size) > MAX_IMAGE_SIDE:
        raise AssertionError(f"Gemini送信画像が {MAX_IMAGE_SIDE}px を超えています: {sent.size}")
    if JPEG_QUALITY != 70:
        raise AssertionError("JPEG quality は 70 であるべきです")
    if MAX_IMAGE_SIDE != 800:
        raise AssertionError("Gemini送信画像の長辺は 800px であるべきです")
    from pipeline.ollama_extract import _is_rate_limited

    class _RateLimit(Exception):
        pass

    if not _is_rate_limited(_RateLimit("429 RESOURCE_EXHAUSTED")):
        raise AssertionError("429 をレート制限と判定すべきです")
    retry_wait = backoff_seconds(_RateLimit("Please retry in 4.0s"), 0)
    if abs(retry_wait - 4.0) > 0.05:
        raise AssertionError(f"retry in の待ち時間が違います: {retry_wait}")
    if DEFAULT_WORKERS < 4 or DEFAULT_WORKERS > 8:
        raise AssertionError("既定 workers は 4〜8 であるべきです")
    if DEFAULT_GEMINI_MODEL != "gemini-2.5-flash":
        raise AssertionError("既定モデルは gemini-2.5-flash であるべきです")
    from pipeline.ollama_extract import _unavailable_replacement

    class _Gone(Exception):
        pass

    suggested = _unavailable_replacement(
        _Gone(
            "404 NOT_FOUND. Please update your code to use models/gemini-3.6-flash "
            "for the latest features and improvements."
        )
    )
    if suggested != "gemini-3.6-flash":
        raise AssertionError(f"404 時の後継モデル解決が違います: {suggested}")

    from pipeline.scraper import filename_from_url, publication_slug

    parsed_dir = ROOT / "tmp" / "self-check-parsed"
    cache_path = ROOT / "tmp" / "self-check-extract-cache.json"
    cache_path.unlink(missing_ok=True)
    if parsed_dir.exists():
        for leftover in parsed_dir.rglob("*"):
            if leftover.is_file():
                leftover.unlink()
    cache = ExtractCache(cache_path, parsed_dir=parsed_dir)
    cache.set("abc", {"sha256": "abc", "source_pdf": "a.pdf", "expenditures": []})
    if cache.get("abc") is None:
        raise AssertionError("空配列の抽出結果もキャッシュすべきです")
    parsed_file = parsed_dir / "abc.json"
    if not parsed_file.is_file():
        raise AssertionError("tmp/parsed に PDF 単位 JSON を保存すべきです")
    reloaded = ExtractCache(ROOT / "tmp" / "self-check-extract-cache-empty.json", parsed_dir=parsed_dir)
    if reloaded.get("abc") is None:
        raise AssertionError("parsed JSON から再開できない")
    cache_path.unlink(missing_ok=True)
    parsed_file.unlink(missing_ok=True)
    (parsed_dir / "by_name" / "a.json").unlink(missing_ok=True)
    if filename_from_url("https://example.test/documents/d/senkyo/06teiki-koumei_01", 1) != "06teiki-koumei_01.pdf":
        raise AssertionError("PDF ファイル名が URL から安定して決まりません")
    if publication_slug(DEFAULT_PERIODIC_URL) != "shikin20251120":
        raise AssertionError("定期公表の slug が取れません")

    print("self-check: OK (scraper HTML parse / JSON parse / その14判定 / cache / resume)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="都選管 PDF を取得し、Gemini で支出を抽出して GeoJSON を更新します。",
    )
    parser.add_argument(
        "--index-url",
        action="append",
        dest="index_urls",
        help="PDF 一覧またはその親ページ URL。複数指定可。未指定時は令和6年分定期公表。",
    )
    parser.add_argument(
        "--urls-file",
        type=Path,
        help="PDF または一覧ページの URL を1行ずつ書いたテキスト。",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="解析済みを除いた未処理 PDF を Gemini に送る最大件数。未指定なら未処理を全件。",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=0,
        help="クローリングする HTML ページの上限。0 は無制限。",
    )
    parser.add_argument(
        "--pdf-dir",
        type=Path,
        default=DEFAULT_PDF_DIR,
        help="PDF の一時保存先。",
    )
    parser.add_argument(
        "--extracted",
        type=Path,
        default=DEFAULT_EXTRACTED,
        help="抽出 JSON の保存先。",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="GeoJSON 出力先。",
    )
    parser.add_argument(
        "--web-output",
        type=Path,
        default=DEFAULT_WEB_OUTPUT,
        help="フロントが読む GeoJSON（既定: web/public/data/payees.geojson）。",
    )
    parser.add_argument("--no-web", action="store_true", help="フロント用 GeoJSON を上書きしない。")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="PDF の収集・保存までで停止（Gemini もジオコードもしない）。",
    )
    parser.add_argument(
        "--from-extracted",
        type=Path,
        help="既存の抽出 JSON から集計・ジオコードだけ行う。",
    )
    parser.add_argument(
        "--from-parsed",
        action="store_true",
        help="tmp/parsed の抽出済み JSON から集計・ジオコードする（Gemini を呼ばない）。",
    )
    parser.add_argument(
        "--skip-nominatim",
        action="store_true",
        help="ジオコードで Nominatim を使わない（一括更新を速くする）。",
    )
    parser.add_argument(
        "--from-pdf-dir",
        type=Path,
        help="すでに保存済みの PDF ディレクトリを解析する（スクレイプをスキップ）。",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_GEMINI_MODEL,
        help="Gemini モデル名（既定: gemini-2.5-flash）。",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=160,
        help="その14/15ページを画像化する DPI（既定 160）。",
    )
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="ジオコードキャッシュ。")
    parser.add_argument(
        "--extract-cache",
        "--gemini-cache",
        type=Path,
        default=DEFAULT_EXTRACT_CACHE,
        help="抽出結果の索引（PDF の sha256 キー）。実体は tmp/parsed。",
    )
    parser.add_argument(
        "--parsed-dir",
        type=Path,
        default=DEFAULT_PARSED_DIR,
        help="解析済み PDF を1件ずつ JSON 保存するディレクトリ（既定: tmp/parsed）。",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="事前スキャンと Gemini の並列数（既定 5）。",
    )
    parser.add_argument(
        "--force-extract",
        action="store_true",
        help="解析済みキャッシュを無視して再解析する。",
    )
    parser.add_argument(
        "--include-additional",
        action="store_true",
        help="追加公表・解散公表のページも巡回する。",
    )
    parser.add_argument(
        "--include-geocoding-jp",
        action="store_true",
        help="国土地理院・HeartRails で失敗した住所だけ Geocoding.jp を使う（10秒間隔）。",
    )
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    parser.add_argument("--env-file", type=Path, default=None, help="読み込む .env のパス。未指定なら .env と .env.local を探索。")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--self-check", action="store_true", help="ネットワークなしの健全性チェック。")
    parser.add_argument("--check-env", action="store_true", help=".env と Gemini API キーの状況を表示する。")
    return parser


def read_url_file(path: Path) -> list[str]:
    urls: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            urls.append(line)
    return urls


def load_extracted_documents(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []
    documents = payload.get("documents") if isinstance(payload, dict) else None
    if not isinstance(documents, list):
        return []
    return [item for item in documents if isinstance(item, dict)]


def seed_extract_cache(cache: ExtractCache, extracted_path: Path, pdf_paths: list[Path], log) -> None:
    previous = load_extracted_documents(extracted_path)
    by_name = {path.name: path for path in pdf_paths}
    enriched: list[dict] = []
    for document in previous:
        digest = str(document.get("sha256") or "")
        if not digest:
            local = by_name.get(str(document.get("source_pdf") or ""))
            if local is not None and local.is_file():
                document = dict(document)
                document["sha256"] = file_sha256(local)
        enriched.append(document)
    added = cache.ingest_documents(enriched)
    if added:
        log(f"[extract] 既存抽出 JSON からキャッシュに {added} 件取り込み")


def records_from_extracted(payload: dict) -> tuple[list, int]:
    if not isinstance(payload, dict):
        raise ValueError("抽出 JSON のルートはオブジェクトである必要があります")
    documents = payload.get("documents")
    if documents is None and "expenditures" in payload:
        documents = [payload]
    if documents is None:
        raise ValueError("抽出 JSON に documents / expenditures がありません")
    if not documents:
        return [], 0
    rows = flatten_expenditures(documents)
    records = []
    skipped = 0
    for index, row in enumerate(rows):
        try:
            records.append(_row_to_expenditure(row, index))
        except ValueError:
            skipped += 1
    return records, skipped


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    log = (lambda *_a, **_k: None) if args.quiet else (lambda *a, **_k: write_log(" ".join(str(x) for x in a)))
    show_progress = not args.quiet

    if args.self_check:
        run_self_check()
        return 0

    searched = _candidate_env_files(args.env_file)
    loaded = load_env(args.env_file)
    if args.check_env:
        report_env_status(loaded, searched)
        return 0 if gemini_status() is None else 1

    if args.from_extracted:
        payload = json.loads(args.from_extracted.read_text(encoding="utf-8-sig"))
        records, skipped = records_from_extracted(payload)
        source_label = str(args.from_extracted)
    elif args.from_parsed:
        cache = ExtractCache(args.extract_cache, parsed_dir=args.parsed_dir)
        previous_documents = load_extracted_documents(args.extracted)
        documents = merge_cached_documents(cache, [], extras=previous_documents)
        extracted_payload = {
            "source": "tokyo-senkan",
            "pdf_count": len(documents),
            "documents": documents,
            "failures": [],
        }
        args.extracted.parent.mkdir(parents=True, exist_ok=True)
        args.extracted.write_text(
            json.dumps(extracted_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        log(f"[extract] parsed から {len(documents)} 件を読み込み: {args.extracted}")
        records, skipped = records_from_extracted(extracted_payload)
        source_label = "tokyo-senkan + gemini (parsed cache)"
    else:
        pdf_paths: list[Path]
        if args.from_pdf_dir:
            pdf_paths = sorted(args.from_pdf_dir.glob("*.pdf"))
            log(f"[pdf] 既存ファイル {len(pdf_paths)} 件（limit は未処理の新規のみに適用）")
        else:
            start_urls = list(args.index_urls or [])
            if args.urls_file:
                start_urls.extend(read_url_file(args.urls_file))
            if not start_urls:
                start_urls = [DEFAULT_PERIODIC_URL]
            limit_label = "全件" if not args.limit else str(args.limit)
            log(f"[scrape] 開始 URL: {len(start_urls)} / limit={limit_label}")
            links = crawl_pdf_links(
                start_urls,
                user_agent=args.user_agent,
                max_pdfs=args.limit,
                max_pages=args.max_pages or None,
                include_additional=args.include_additional,
                log=log,
                progress=show_progress,
            )
            if not links:
                print("PDF リンクが見つかりませんでした。", file=sys.stderr)
                return 1
            pdf_paths = download_pdfs(
                links,
                args.pdf_dir,
                user_agent=args.user_agent,
                log=log,
                progress=show_progress,
            )

        if args.dry_run:
            log(f"dry-run: {len(pdf_paths)} 件の PDF を保存して停止しました ({args.pdf_dir})")
            return 0

        missing = gemini_status(args.model)
        if missing:
            print(missing, file=sys.stderr)
            return 1

        cache = ExtractCache(args.extract_cache, parsed_dir=args.parsed_dir)
        previous_documents = load_extracted_documents(args.extracted)
        seed_extract_cache(cache, args.extracted, pdf_paths, log)
        try:
            documents, failures = extract_pdfs_parallel(
                pdf_paths,
                model=args.model,
                cache=cache,
                force=args.force_extract,
                workers=args.workers,
                dpi=args.dpi,
                limit=args.limit,
                log=log,
                progress=show_progress,
            )
        except KeyboardInterrupt:
            cache.save()
            log("中断しました。解析済みは tmp/parsed に保存済みです。同じコマンドで再開できます。")
            return 130
        documents = merge_cached_documents(cache, documents, extras=previous_documents)
        cache.save()

        extracted_payload = {
            "source": "tokyo-senkan",
            "pdf_count": len(documents),
            "documents": documents,
            "failures": failures,
        }
        args.extracted.parent.mkdir(parents=True, exist_ok=True)
        args.extracted.write_text(
            json.dumps(extracted_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        log(f"[extract] 保存: {args.extracted}")
        if not documents:
            print(
                "Gemini で支出明細を1件も抽出できませんでした。"
                "その14/15ページが取れているか、GEMINI_API_KEY を確認してください。",
                file=sys.stderr,
            )
            for message in failures[:5]:
                print(f"  - {message}", file=sys.stderr)
            return 1
        records, skipped = records_from_extracted(extracted_payload)
        source_label = "tokyo-senkan + gemini"

    if skipped:
        log(f"警告: 必須項目不足でスキップした行が {skipped} 件あります。")
    if not records:
        print("抽出できた支出明細が 0 件です。", file=sys.stderr)
        return 1

    aggregates = aggregate_payees(records)
    geocode_aggregates_free(
        aggregates,
        args.cache,
        args.user_agent,
        include_geocoding_jp=args.include_geocoding_jp,
        include_nominatim=not args.skip_nominatim,
        log=log,
    )
    geojson = to_geojson(aggregates, source_label=source_label)
    geojson["metadata"]["disclaimer"] = (
        "東京都選挙管理委員会が公表した収支報告書 PDF を AI で抽出した集計です。"
        "読み取り誤りがあり得ます。原資料で確認してください。"
    )

    for dest in [args.output] + ([] if args.no_web else [args.web_output]):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(geojson, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log(f"[geojson] {dest}")

    if not args.quiet:
        if len(aggregates) > 40:
            located = sum(1 for item in aggregates if item.lat is not None and item.lng is not None)
            log(
                f"件数: {len(aggregates)} 店舗 / 位置あり: {located} / "
                f"総支出: {sum(item.total_amount for item in aggregates):,} 円"
            )
        else:
            print_summary(aggregates)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
