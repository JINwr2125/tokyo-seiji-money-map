"""PDF 単位の抽出キャッシュと JSON 正規化。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any


class ExtractError(RuntimeError):
    pass


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """同一ボリューム上で replace し、中断しても不完全 JSON が残らない。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    data = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class ExtractCache:
    """PDF 単位の抽出キャッシュ。tmp/parsed/{sha256}.json を正本にし、中断後も再開できる。"""

    def __init__(self, path: Path, parsed_dir: Path | None = None):
        self.path = path
        self.parsed_dir = parsed_dir
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data.update(
                        {key: value for key, value in loaded.items() if isinstance(value, dict)}
                    )
            except json.JSONDecodeError:
                pass
        if self.parsed_dir and self.parsed_dir.is_dir():
            for file in self.parsed_dir.glob("*.json"):
                if ".tmp" in file.name:
                    continue
                try:
                    value = json.loads(file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(value, dict):
                    continue
                digest = str(value.get("sha256") or file.stem)
                self._data[digest] = value
        if self.parsed_dir:
            self.parsed_dir.mkdir(parents=True, exist_ok=True)
            for digest, value in self._data.items():
                dest = self.parsed_dir / f"{digest}.json"
                if not dest.exists() and isinstance(value, dict):
                    atomic_write_json(dest, value)

    def get(self, digest: str) -> dict[str, Any] | None:
        with self._lock:
            value = self._data.get(digest)
            if isinstance(value, dict):
                return value
        if self.parsed_dir:
            file = self.parsed_dir / f"{digest}.json"
            if file.is_file():
                try:
                    value = json.loads(file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    return None
                if isinstance(value, dict):
                    with self._lock:
                        self._data[digest] = value
                    return value
        return None

    def set(self, digest: str, value: dict[str, Any]) -> None:
        with self._lock:
            self._data[digest] = value
            self._write_parsed_unlocked(digest, value)

    def values(self) -> list[dict[str, Any]]:
        with self._lock:
            return [value for value in self._data.values() if isinstance(value, dict)]

    def ingest_documents(self, documents: list[dict[str, Any]]) -> int:
        added = 0
        with self._lock:
            for document in documents:
                digest = str(document.get("sha256") or "")
                if not digest or digest in self._data:
                    continue
                self._data[digest] = document
                self._write_parsed_unlocked(digest, document)
                added += 1
        return added

    def save(self) -> None:
        if self.parsed_dir:
            return
        with self._lock:
            atomic_write_json(self.path, self._data)

    def _write_parsed_unlocked(self, digest: str, value: dict[str, Any]) -> None:
        if not self.parsed_dir:
            atomic_write_json(self.path, self._data)
            return
        atomic_write_json(self.parsed_dir / f"{digest}.json", value)
        source = str(value.get("source_pdf") or "")
        if source:
            atomic_write_json(self.parsed_dir / "by_name" / (Path(source).stem + ".json"), value)

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)


_SUMMARY_RE = re.compile(r"^(小計|合計|総計|累計|計)$")
_ERA_OFFSET = {
    "R": 2018,
    "令和": 2018,
    "令": 2018,
    "H": 1988,
    "平成": 1988,
    "平": 1988,
    "S": 1925,
    "昭和": 1925,
    "昭": 1925,
    "T": 1911,
    "大正": 1911,
    "大": 1911,
    "M": 1867,
    "明治": 1867,
    "明": 1867,
}


_FENCE_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_JSON_VALUE_RE = re.compile(r"(\[.*\]|\{.*\})", re.DOTALL)


def clean_model_json_text(text: str) -> str:
    """コードブロックと前後の説明文を除き、JSON 本体だけ残す。"""
    cleaned = unicodedata.normalize("NFKC", text or "").strip().lstrip("\ufeff")
    if not cleaned:
        return cleaned
    block = _FENCE_BLOCK_RE.search(cleaned)
    if block:
        cleaned = block.group(1).strip()
    else:
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```\s*$", "", cleaned)
    cleaned = re.sub(r"/\*.*?\*/", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"(?m)^\s*//.*?$", "", cleaned)
    match = _JSON_VALUE_RE.search(cleaned)
    if match:
        cleaned = match.group(1)
    return cleaned.strip()


def parse_model_json(text: str) -> dict[str, Any]:
    cleaned = clean_model_json_text(text)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        try:
            import json_repair
        except ImportError as exc:
            raise ExtractError(
                "モデル出力が途中で切れた JSON です。json-repair を入れてください: py -m pip install json-repair"
            ) from exc
        payload = json_repair.loads(cleaned)
    if isinstance(payload, list):
        return {"expenditures": payload}
    if isinstance(payload, dict):
        if "expenditures" in payload:
            return payload
        if any(
            key in payload
            for key in ("purpose", "amount", "payee_name", "支出の目的", "金額", "p", "a", "n", "addr")
        ):
            return {"expenditures": [payload]}
        return payload
    raise ExtractError("モデル出力が JSON 配列またはオブジェクトではありません")


def _first_text(item: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = item.get(key)
        if value is None or value == "":
            continue
        text = unicodedata.normalize("NFKC", str(value)).strip()
        if text:
            return text
    return ""


def normalize_report_date(value: Any) -> str:
    """和暦 (R6/10/21) や西暦を YYYY-MM-DD にする。"""
    if value is None:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if not text:
        return ""
    text = text.replace("年", "/").replace("月", "/").replace("日", "")
    text = text.replace(".", "/").replace("-", "/").replace(" ", "")
    match = re.fullmatch(
        r"(令和|平成|昭和|大正|明治|令|平|昭|大|明|[RHSTM])(元|\d{1,2})/(\d{1,2})/(\d{1,2})",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        era, year_token, month_s, day_s = match.groups()
        era_key = era.upper() if era.upper() in _ERA_OFFSET else era
        offset = _ERA_OFFSET[era_key]
        year = offset + (1 if year_token == "元" else int(year_token))
        try:
            return date(year, int(month_s), int(day_s)).isoformat()
        except ValueError:
            return unicodedata.normalize("NFKC", str(value)).strip()
    match = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
        except ValueError:
            return unicodedata.normalize("NFKC", str(value)).strip()
    return unicodedata.normalize("NFKC", str(value)).strip()


def _is_summary_row(purpose: str, payee_name: str) -> bool:
    compact_purpose = re.sub(r"\s+", "", purpose)
    compact_payee = re.sub(r"\s+", "", payee_name)
    return bool(_SUMMARY_RE.fullmatch(compact_purpose) or _SUMMARY_RE.fullmatch(compact_payee))


def _coerce_amount(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = unicodedata.normalize("NFKC", str(value))
    text = text.replace(",", "").replace("円", "").replace("¥", "").replace("￥", "").strip()
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        digits = re.sub(r"[^\d.-]", "", text)
        if not digits or digits in {".", "-", "-."}:
            return None
        try:
            return int(float(digits))
        except ValueError:
            return None


def normalize_extracted(payload: dict[str, Any], source_pdf: str) -> dict[str, Any]:
    name = str(payload.get("politician_name") or "").strip()
    rows = payload.get("expenditures") or []
    if not isinstance(rows, list):
        rows = []
    cleaned: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        amount = None
        for key in ("amount", "a", "金額"):
            amount = _coerce_amount(item.get(key))
            if amount is not None:
                break
        purpose = _first_text(item, "purpose", "p", "支出の目的", "目的", "摘要", "category", "支出項目")
        payee_name = _first_text(
            item,
            "payee_name",
            "n",
            "支出を受けた者の氏名",
            "氏名",
            "団体名",
            "相手先名称",
            "支出を受けた者",
        )
        payee_address = _first_text(
            item,
            "payee_address",
            "addr",
            "支出を受けた者の住所",
            "所在地",
            "住所",
            "相手先住所",
        )
        if amount is None:
            continue
        if _is_summary_row(purpose, payee_name):
            continue
        if not payee_name and not payee_address:
            continue
        cleaned.append(
            {
                "category": _first_text(item, "category", "支出項目"),
                "purpose": purpose,
                "amount": amount,
                "date": normalize_report_date(
                    item.get("date")
                    or item.get("d")
                    or item.get("年月日")
                    or item.get("支出年月日")
                    or ""
                ),
                "payee_name": payee_name,
                "payee_address": payee_address,
            }
        )
    return {
        "politician_name": name,
        "source_pdf": source_pdf,
        "expenditures": cleaned,
    }


def merge_cached_documents(
    cache: ExtractCache,
    documents: list[dict[str, Any]],
    extras: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    by_hash: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for document in list(extras or []) + cache.values() + documents:
        digest = str(document.get("sha256") or "")
        name = str(document.get("source_pdf") or "")
        if digest:
            by_hash[digest] = document
        elif name:
            by_name[name] = document
    hashed_names = {str(item.get("source_pdf") or "") for item in by_hash.values()}
    for name, document in by_name.items():
        if name and name not in hashed_names:
            by_hash[f"name:{name}"] = document
    return list(by_hash.values())


def flatten_expenditures(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for document in documents:
        politician = str(document.get("politician_name") or "").strip()
        source = str(document.get("source_pdf") or "")
        for index, item in enumerate(document.get("expenditures") or []):
            if not isinstance(item, dict):
                continue
            row = {
                "politician_name": politician or str(item.get("politician_name") or ""),
                "category": item.get("category") or "",
                "purpose": item.get("purpose") or "",
                "amount": item.get("amount"),
                "date": item.get("date") or "",
                "payee_name": item.get("payee_name") or "",
                "payee_address": item.get("payee_address") or "",
                "source_id": f"{source}:{index + 1}",
            }
            rows.append(row)
    return rows
