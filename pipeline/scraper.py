"""東京都選管サイトから政治資金収支報告書 PDF のリンクを収集して保存する。"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse

from pipeline.progress import ProgressBar, track

DEFAULT_INDEX_URL = (
    "https://www.senkyo.metro.tokyo.lg.jp/organization/shuushihoukoku-syokan_this_is_branch"
)
# 令和6年分定期公表（令和7年11月20日）。資金管理団体・政党支部が多い。
DEFAULT_PERIODIC_URL = (
    "https://www.senkyo.metro.tokyo.lg.jp/organization/shuushihoukoku-syokan/shikin20251120"
)
DEFAULT_USER_AGENT = "seiji-map-ingest/1.0 (educational; political-funds visualization)"
HOST = "www.senkyo.metro.tokyo.lg.jp"

_SKIP_PREFIXES = (
    "/o/",
    "/combo",
    "/documents/d/global/",
    "/documents/158990/",
)
_SKIP_LISTING_PARTS = (
    "shuushihoukoku-kouhou",
    "gaiyo",
    "seijidantai-meibo",
    "kokkai",  # 国会議員関係の再掲（政党支部・資金管理と重複）
)
_OVERVIEW_HINTS = (
    "概要",
    "gaiyo",
    "kouhou",
    "掲載基準",
    "名簿の見方",
    "meibonomikata",
    "keisaikijun",
)
_LISTING_HINTS = ("/organization/shuushihoukoku-syokan",)
_ADDITIONAL_HINTS = ("tsuika", "tuika", "kaisan")


@dataclass(frozen=True)
class PdfLink:
    url: str
    title: str


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if href:
            self._href = href
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "a" or self._href is None:
            return
        self.links.append((self._href, "".join(self._text).strip()))
        self._href = None
        self._text = []


def fetch_bytes(url: str, user_agent: str, timeout: int = 60) -> tuple[bytes, str, str]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/pdf,text/html;q=0.9,*/*;q=0.8",
        },
    )
    last_error: Exception | None = None
    for attempt in range(1, 6):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                content_type = response.headers.get("Content-Type", "")
                disposition = response.headers.get("Content-Disposition", "")
                return response.read(), content_type, disposition
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in {429, 503, 502}:
                raise
            time.sleep(min(60, 2 ** attempt))
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt >= 5:
                raise
            time.sleep(min(30, 2 * attempt))
    raise last_error or RuntimeError(f"取得失敗: {url}")


def fetch_text(url: str, user_agent: str, timeout: int = 60) -> str:
    body, _, _ = fetch_bytes(url, user_agent=user_agent, timeout=timeout)
    return body.decode("utf-8", errors="replace")


def parse_anchors(html: str, base_url: str) -> list[tuple[str, str]]:
    parser = _AnchorParser()
    parser.feed(html)
    out: list[tuple[str, str]] = []
    for href, text in parser.links:
        if not href or href.startswith("#") or href.lower().startswith("javascript:"):
            continue
        out.append((urljoin(base_url, href), re.sub(r"\s+", " ", text)))
    return out


def _same_host(url: str) -> bool:
    host = urlparse(url).netloc
    return host in {"", HOST}


def is_overview_pdf(url: str, text: str) -> bool:
    blob = f"{url} {text}"
    return any(hint in blob for hint in _OVERVIEW_HINTS)


def is_pdf_link(url: str, text: str, content_hint: str = "") -> bool:
    if is_overview_pdf(url, text):
        return False
    path = urlparse(url).path.lower()
    blob = f"{url} {text} {content_hint}".lower()
    if path.endswith(".pdf") or "application/pdf" in content_hint.lower():
        return True
    if "/documents/" in path and "pdf" in blob:
        return True
    return False


def is_additional_publication(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(hint in path for hint in _ADDITIONAL_HINTS)


def publication_slug(url: str) -> str | None:
    """定期公表・追加公表などのルート識別子（例: shikin20251120）。"""
    for part in urlparse(url).path.split("/"):
        if not part:
            continue
        lowered = part.lower()
        if lowered.startswith("shikin") or lowered.startswith("seijishikin"):
            return part
    return None


def path_has_slug(path: str, slug: str) -> bool:
    padded = path if path.endswith("/") else path + "/"
    return f"/{slug}/" in padded


def is_in_publication_scope(url: str, slugs: set[str]) -> bool:
    if not slugs:
        return True
    path = urlparse(url).path
    return any(path_has_slug(path, slug) for slug in slugs)


def is_listing_link(url: str) -> bool:
    if not _same_host(url):
        return False
    path = urlparse(url).path
    if any(path.startswith(prefix) for prefix in _SKIP_PREFIXES):
        return False
    if any(part in path.lower() for part in _SKIP_LISTING_PARTS):
        return False
    if path.endswith((".css", ".js", ".png", ".jpg", ".svg", ".ico", ".woff2")):
        return False
    return any(hint in path for hint in _LISTING_HINTS)


def collect_pdf_and_listing_links(
    html: str,
    base_url: str,
    *,
    slugs: set[str] | None = None,
    include_additional: bool = False,
) -> tuple[list[PdfLink], list[str]]:
    pdfs: list[PdfLink] = []
    pages: list[str] = []
    seen_pdf: set[str] = set()
    seen_page: set[str] = set()
    allowed = slugs or set()
    for url, text in parse_anchors(html, base_url):
        if is_pdf_link(url, text):
            if url not in seen_pdf:
                seen_pdf.add(url)
                pdfs.append(PdfLink(url=url, title=text or url))
            continue
        if not is_listing_link(url) or url in seen_page:
            continue
        if not include_additional and is_additional_publication(url):
            continue
        if allowed and not is_in_publication_scope(url, allowed):
            continue
        seen_page.add(url)
        pages.append(url)
    return pdfs, pages


def _unlimited(limit: int | None) -> bool:
    return limit is None or limit <= 0


def crawl_pdf_links(
    start_urls: Iterable[str],
    *,
    user_agent: str = DEFAULT_USER_AGENT,
    max_pdfs: int | None = None,
    max_pages: int | None = None,
    delay_sec: float = 0.4,
    include_additional: bool = False,
    log=print,
    progress: bool = True,
) -> list[PdfLink]:
    queue = list(dict.fromkeys(start_urls))
    visited: set[str] = set()
    found: list[PdfLink] = []
    seen_pdf: set[str] = set()
    slugs = {slug for url in queue if (slug := publication_slug(url))}

    bar = ProgressBar(desc="一覧巡回", unit="page", disable=not progress)
    try:
        while queue:
            if not _unlimited(max_pdfs) and len(found) >= max_pdfs:
                break
            if not _unlimited(max_pages) and len(visited) >= max_pages:
                break
            url = queue.pop(0)
            if url in visited:
                continue
            visited.add(url)
            log(f"[scrape] ページ取得 ({len(visited)}): {url}")
            try:
                html = fetch_text(url, user_agent=user_agent)
            except (urllib.error.URLError, TimeoutError, UnicodeError, OSError) as exc:
                log(f"[scrape] 取得失敗: {url} ({exc})")
                bar.update(1)
                continue
            pdfs, pages = collect_pdf_and_listing_links(
                html,
                url,
                slugs=slugs,
                include_additional=include_additional,
            )
            for item in pdfs:
                if item.url in seen_pdf:
                    continue
                seen_pdf.add(item.url)
                found.append(item)
                if not _unlimited(max_pdfs) and len(found) >= max_pdfs:
                    break
            for page in pages:
                if page not in visited and page not in queue:
                    queue.append(page)
            bar.update(1)
            bar.set_postfix(pdfs=len(found), queue=len(queue))
            if queue and delay_sec > 0:
                time.sleep(delay_sec)
    finally:
        bar.close()

    log(f"[scrape] 完了: {len(visited)} ページ / PDF {len(found)} 件")
    if not _unlimited(max_pdfs):
        return found[:max_pdfs]
    return found


def safe_filename(name: str, index: int) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" ._")
    if not cleaned:
        cleaned = f"report_{index:03d}"
    if not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned[:120]


def filename_from_url(url: str, index: int) -> str:
    slug = Path(urlparse(url).path.rstrip("/")).name
    return safe_filename(slug or f"report_{index:03d}", index)


def download_pdfs(
    links: list[PdfLink],
    dest_dir: Path,
    *,
    user_agent: str = DEFAULT_USER_AGENT,
    delay_sec: float = 0.4,
    log=print,
    progress: bool = True,
) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    skipped = 0
    failed = 0
    iterator = track(
        list(enumerate(links, start=1)),
        desc="PDF取得",
        total=len(links),
        unit="件",
        disable=not progress,
    )
    for index, link in iterator:
        dest = dest_dir / filename_from_url(link.url, index)
        if dest.exists() and dest.stat().st_size > 0:
            skipped += 1
            saved.append(dest)
            continue
        try:
            body, content_type, _disposition = fetch_bytes(link.url, user_agent=user_agent)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failed += 1
            log(f"[download] 失敗: {link.url} ({exc})")
            continue
        if "pdf" not in content_type.lower() and not body[:8].startswith(b"%PDF"):
            failed += 1
            log(f"[download] PDF ではありません (Content-Type={content_type}): {link.url}")
            continue
        dest.write_bytes(body)
        saved.append(dest)
        if delay_sec > 0 and index < len(links):
            time.sleep(delay_sec)
    log(f"[download] 完了: 保存 {len(saved) - skipped} / 既存 {skipped} / 失敗 {failed}")
    return saved
