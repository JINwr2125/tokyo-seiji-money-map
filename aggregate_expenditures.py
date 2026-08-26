#!/usr/bin/env python3
"""政治資金収支報告書の支出データを、店舗・支出先ごとに集計して GeoJSON を出力する。

入力: JSON または CSV（議員名 / 費目 / 金額 / 日付 / 支出先名 / 住所）
出力: MapLibre / Leaflet がそのまま読める GeoJSON FeatureCollection

使い方:
  python aggregate_expenditures.py --mock
  python aggregate_expenditures.py --input data/sample_expenditures.json
  python aggregate_expenditures.py --input data.csv --geocoder nominatim
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Literal


# ---------------------------------------------------------------------------
# データモデル
# ---------------------------------------------------------------------------

GroupBy = Literal["name_and_address", "address", "name"]
GeocoderName = Literal["mock", "nominatim", "auto"]


@dataclass
class Expenditure:
    politician_name: str
    amount: int
    date: str
    payee_name: str
    payee_address: str
    category: str = ""
    purpose: str = ""
    source_id: str = ""

    @property
    def purpose_or_category(self) -> str:
        return self.purpose or self.category


@dataclass
class PoliticianBreakdown:
    name: str
    visit_count: int
    total_amount: int
    categories: list[str]
    last_date: str
    items: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PayeeAggregate:
    payee_name: str
    payee_address: str
    total_amount: int
    visit_count: int
    unique_politicians_count: int
    politicians: list[PoliticianBreakdown]
    category_totals: dict[str, int]
    first_date: str
    last_date: str
    lat: float | None = None
    lng: float | None = None
    geocode_status: str = "pending"
    geocode_query: str = ""
    group_key: str = ""


# ---------------------------------------------------------------------------
# サンプルデータ（実在の議員・実際の支出とは無関係のモック）
# ---------------------------------------------------------------------------

# 支出先住所 → (lat, lng)。Nominatim を使わずに地図へ載せられるよう、
# 都内の実在施設のおおよその座標を持たせる。
MOCK_COORDINATES: dict[str, tuple[float, float]] = {
    "東京都中央区銀座8-7-6": (35.66935, 139.76190),  # 銀座 久兵衛 本店
    "東京都港区赤坂6-13-8": (35.67185, 139.73605),  # 赤坂 菊乃井
    "東京都千代田区内幸町1-1-1": (35.67218, 139.75855),  # 帝国ホテル東京
    "東京都千代田区紀尾井町4-1": (35.68045, 139.73410),  # ホテルニューオータニ
    "東京都港区六本木6-10-3": (35.65955, 139.72825),  # グランドハイアット東京 / なだ万 山茶花
    "東京都文京区関口2-10-8": (35.71205, 139.72685),  # ホテル椿山荘東京
    "東京都港区高輪3-19-15": (35.63280, 139.73540),  # 日本交通 本社付近
    "東京都港区西新橋1-6-15": (35.66775, 139.75455),  # 国際自動車 本社付近
    "東京都新宿区西新宿2-8-1": (35.68963, 139.69175),  # 東京都庁
    "東京都新宿区西新宿6-6-2": (35.69340, 139.69090),  # ヒルトン東京
    "東京都港区赤坂9-7-1": (35.66545, 139.73070),  # ザ・リッツ・カールトン東京
    "東京都千代田区神田駿河台1-1": (35.69935, 139.76750),  # 山の上ホテル
    "東京都千代田区丸の内3-2-1": (35.67805, 139.76150),  # 東京會舘
    "東京都港区北青山2-14-4": (35.67120, 139.71280),  # 吉兆 青山
    "東京都渋谷区恵比寿4-20-3": (35.64270, 139.71390),  # ウェスティンホテル東京
}

SAMPLE_EXPENDITURES: list[dict[str, Any]] = [
    {
        "politician_name": "青木 蓮",
        "category": "会食代",
        "purpose": "政策勉強会後の懇談",
        "amount": 48000,
        "date": "2024-04-12",
        "payee_name": "銀座 久兵衛 本店",
        "payee_address": "東京都中央区銀座8-7-6",
    },
    {
        "politician_name": "佐藤 美咲",
        "category": "会食代",
        "purpose": "関係者との意見交換",
        "amount": 62000,
        "date": "2024-05-20",
        "payee_name": "銀座 久兵衛 本店",
        "payee_address": "東京都中央区銀座8-7-6",
    },
    {
        "politician_name": "青木 蓮",
        "category": "会食代",
        "purpose": "会派内打ち合わせ",
        "amount": 35000,
        "date": "2024-06-03",
        "payee_name": "赤坂 菊乃井",
        "payee_address": "東京都港区赤坂6-13-8",
    },
    {
        "politician_name": "高橋 健",
        "category": "宿泊費",
        "purpose": "都内会合に伴う宿泊",
        "amount": 88000,
        "date": "2024-03-15",
        "payee_name": "帝国ホテル東京",
        "payee_address": "東京都千代田区内幸町1-1-1",
    },
    {
        "politician_name": "伊藤 陽子",
        "category": "会場費",
        "purpose": "後援会会合会場借上",
        "amount": 120000,
        "date": "2024-02-10",
        "payee_name": "ホテルニューオータニ",
        "payee_address": "東京都千代田区紀尾井町4-1",
    },
    {
        "politician_name": "渡辺 翔",
        "category": "会食代",
        "purpose": "業界団体との懇談",
        "amount": 54000,
        "date": "2024-07-08",
        "payee_name": "なだ万 山茶花",
        "payee_address": "東京都港区六本木6-10-3",
    },
    {
        "politician_name": "佐藤 美咲",
        "category": "会食代",
        "purpose": "政策協議",
        "amount": 41000,
        "date": "2024-07-22",
        "payee_name": "なだ万 山茶花",
        "payee_address": "東京都港区六本木6-10-3",
    },
    {
        "politician_name": "高橋 健",
        "category": "会食代",
        "purpose": "来賓との懇親",
        "amount": 73000,
        "date": "2024-08-01",
        "payee_name": "ホテル椿山荘東京",
        "payee_address": "東京都文京区関口2-10-8",
    },
    {
        "politician_name": "青木 蓮",
        "category": "交通費",
        "purpose": "会合往復タクシー代",
        "amount": 6800,
        "date": "2024-04-12",
        "payee_name": "日本交通",
        "payee_address": "東京都港区高輪3-19-15",
    },
    {
        "politician_name": "伊藤 陽子",
        "category": "交通費",
        "purpose": "会場までのタクシー代",
        "amount": 4200,
        "date": "2024-02-10",
        "payee_name": "日本交通",
        "payee_address": "東京都港区高輪3-19-15",
    },
    {
        "politician_name": "渡辺 翔",
        "category": "交通費",
        "purpose": "夜間の移動",
        "amount": 5100,
        "date": "2024-07-08",
        "payee_name": "国際自動車",
        "payee_address": "東京都港区西新橋1-6-15",
    },
    {
        "politician_name": "佐藤 美咲",
        "category": "消耗品費",
        "purpose": "資料コピー・文具",
        "amount": 3200,
        "date": "2024-05-21",
        "payee_name": "ファミリーマート都庁店",
        "payee_address": "東京都新宿区西新宿2-8-1",
    },
    {
        "politician_name": "高橋 健",
        "category": "事務所費",
        "purpose": "打ち合わせ時の飲料",
        "amount": 1800,
        "date": "2024-03-16",
        "payee_name": "スターバックス コーヒー 都庁第一本庁舎店",
        "payee_address": "東京都新宿区西新宿2-8-1",
    },
    {
        "politician_name": "伊藤 陽子",
        "category": "会場費",
        "purpose": "政策勉強会会場",
        "amount": 95000,
        "date": "2024-09-05",
        "payee_name": "ヒルトン東京",
        "payee_address": "東京都新宿区西新宿6-6-2",
    },
    {
        "politician_name": "渡辺 翔",
        "category": "宿泊費",
        "purpose": "都内会合に伴う宿泊",
        "amount": 67000,
        "date": "2024-09-18",
        "payee_name": "ザ・リッツ・カールトン東京",
        "payee_address": "東京都港区赤坂9-7-1",
    },
    {
        "politician_name": "青木 蓮",
        "category": "会食代",
        "purpose": "有識者ヒアリング",
        "amount": 28000,
        "date": "2024-10-02",
        "payee_name": "山の上ホテル",
        "payee_address": "東京都千代田区神田駿河台1-1",
    },
    {
        "politician_name": "佐藤 美咲",
        "category": "会食代",
        "purpose": "来客応対",
        "amount": 51000,
        "date": "2024-10-15",
        "payee_name": "東京會舘",
        "payee_address": "東京都千代田区丸の内3-2-1",
    },
    {
        "politician_name": "高橋 健",
        "category": "会食代",
        "purpose": "会派懇談",
        "amount": 44000,
        "date": "2024-11-08",
        "payee_name": "吉兆 青山",
        "payee_address": "東京都港区北青山2-14-4",
    },
]


# ---------------------------------------------------------------------------
# 正規化
# ---------------------------------------------------------------------------

_KANJI_DIGITS = {
    "〇": 0,
    "零": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

CSV_ALIASES: dict[str, tuple[str, ...]] = {
    "politician_name": ("politician_name", "議員名", "政治家名", "氏名"),
    "category": ("category", "支出項目", "費目", "科目"),
    "purpose": ("purpose", "目的", "支出の目的", "摘要"),
    "amount": ("amount", "金額", "支出額", "支出金額"),
    "date": ("date", "支出年月日", "年月日", "日付"),
    "payee_name": ("payee_name", "支出先名称", "支出先", "店舗名", "支払先"),
    "payee_address": ("payee_address", "支出先住所", "住所", "所在地"),
}


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip()


def normalize_payee_name(name: str) -> str:
    s = nfkc(name).lower()
    s = re.sub(r"[\s　]+", "", s)
    s = re.sub(r"^(株式会社|有限会社|合同会社|合資会社)", "", s)
    s = re.sub(r"(株式会社|有限会社|合同会社|合資会社)$", "", s)
    s = re.sub(r"(本店|支店|店)$", "", s)
    return s


def _kanji_numeral_to_arabic(token: str) -> str:
    """丁目・番地向けに、一〜九十九程度の漢数字を算用数字へ変換する。"""
    if token.isdigit():
        return token
    if token == "十":
        return "10"
    if token.startswith("十"):
        ones = _KANJI_DIGITS.get(token[1:])
        return str(10 + ones) if ones is not None else token
    if token.endswith("十") and len(token) == 2:
        tens = _KANJI_DIGITS.get(token[0])
        return str(tens * 10) if tens is not None else token
    if "十" in token:
        tens_s, ones_s = token.split("十", 1)
        tens = _KANJI_DIGITS.get(tens_s)
        ones = _KANJI_DIGITS.get(ones_s, 0) if ones_s else 0
        if tens is None:
            return token
        return str(tens * 10 + ones)
    if token in _KANJI_DIGITS:
        return str(_KANJI_DIGITS[token])
    return token


def normalize_address(address: str) -> str:
    s = nfkc(address)
    s = s.replace("ヶ", "ケ").replace("ヵ", "カ")
    s = re.sub(r"^〒?\s*\d{3}-?\d{4}\s*", "", s)
    s = re.sub(r"[\s　]+", "", s)
    s = re.sub(r"[一二三四五六七八九十〇零]+", lambda m: _kanji_numeral_to_arabic(m.group(0)), s)
    s = s.replace("丁目", "-").replace("番", "-").replace("号", "")
    s = re.sub(r"-{2,}", "-", s)
    s = s.rstrip("-")
    return s


def parse_amount(value: Any) -> int:
    if value is None or value == "":
        raise ValueError("金額が空です")
    if isinstance(value, bool):
        raise ValueError(f"金額として解釈できません: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    text = nfkc(str(value))
    text = text.replace("円", "").replace("¥", "").replace("￥", "").replace(",", "")
    text = text.replace(" ", "")
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError(f"金額として解釈できません: {value!r}")
    return int(text)


def parse_date(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return ""
    text = nfkc(str(value))
    text = text.replace("年", "-").replace("月", "-").replace("日", "")
    text = text.replace("/", "-").replace(".", "-")
    text = re.sub(r"\s+", "", text)
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y%m%d"):
        try:
            return datetime.strptime(text[:19] if "T" in text else text, fmt).strftime(
                "%Y-%m-%d"
            )
        except ValueError:
            continue
    from pipeline.extract_cache import normalize_report_date

    converted = normalize_report_date(value)
    if converted:
        return converted
    return text


def group_key_for(record: Expenditure, strategy: GroupBy) -> str:
    name = normalize_payee_name(record.payee_name)
    address = normalize_address(record.payee_address)
    if strategy == "address":
        return f"addr:{address}" if address else f"name:{name}"
    if strategy == "name":
        return f"name:{name}" if name else f"addr:{address}"
    # 同一建物の別店舗（都庁のファミマとスタバ等）を混ぜないよう、名前+住所を基本にする。
    # 住所が空なら店舗名のみでまとめる。
    if address:
        return f"name+addr:{name}|{address}"
    return f"name:{name}"


# ---------------------------------------------------------------------------
# 入出力
# ---------------------------------------------------------------------------

def _map_csv_header(header: str) -> str | None:
    key = nfkc(header)
    for field_name, aliases in CSV_ALIASES.items():
        if key in aliases:
            return field_name
    return None


def _row_to_expenditure(row: dict[str, Any], index: int) -> Expenditure:
    missing = [f for f in ("politician_name", "payee_name", "amount") if not row.get(f)]
    if missing:
        raise ValueError(f"{index + 1}件目: 必須項目が不足しています: {', '.join(missing)}")
    return Expenditure(
        politician_name=nfkc(str(row.get("politician_name", ""))),
        category=nfkc(str(row.get("category", "") or "")),
        purpose=nfkc(str(row.get("purpose", "") or "")),
        amount=parse_amount(row.get("amount")),
        date=parse_date(row.get("date", "")),
        payee_name=nfkc(str(row.get("payee_name", ""))),
        payee_address=nfkc(str(row.get("payee_address", "") or "")),
        source_id=str(row.get("id") or row.get("source_id") or f"row-{index + 1}"),
    )


def load_json_records(path: Path) -> list[Expenditure]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        rows = payload.get("expenditures") or payload.get("items") or payload.get("data")
        if rows is None:
            raise ValueError("JSON は配列か、expenditures / items / data キーを持つオブジェクトにしてください")
    elif isinstance(payload, list):
        rows = payload
    else:
        raise ValueError("JSON のルートは配列またはオブジェクトである必要があります")
    return [_row_to_expenditure(row, i) for i, row in enumerate(rows)]


def load_csv_records(path: Path) -> list[Expenditure]:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "cp932", "utf-8"):
        try:
            with path.open(newline="", encoding=encoding) as fh:
                reader = csv.DictReader(fh)
                if not reader.fieldnames:
                    raise ValueError("CSV にヘッダー行がありません")
                mapped_fields = {src: _map_csv_header(src) for src in reader.fieldnames}
                rows: list[Expenditure] = []
                for i, raw in enumerate(reader):
                    row = {
                        mapped_fields[k]: v
                        for k, v in raw.items()
                        if mapped_fields.get(k)
                    }
                    rows.append(_row_to_expenditure(row, i))
                return rows
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
    raise ValueError(f"CSV の文字コードを判定できませんでした: {last_error}")


def load_records(path: Path) -> list[Expenditure]:
    suffix = path.suffix.lower()
    if suffix in {".json", ".geojson"}:
        return load_json_records(path)
    if suffix == ".csv":
        return load_csv_records(path)
    raise ValueError(f"未対応の入力形式です: {suffix} （.json / .csv）")


def expenditures_from_sample() -> list[Expenditure]:
    return [_row_to_expenditure(row, i) for i, row in enumerate(SAMPLE_EXPENDITURES)]


def write_sample_inputs(data_dir: Path) -> tuple[Path, Path]:
    data_dir.mkdir(parents=True, exist_ok=True)
    json_path = data_dir / "sample_expenditures.json"
    csv_path = data_dir / "sample_expenditures.csv"
    payload = {
        "disclaimer": "サンプルデータです。実在の議員・実際の政治資金支出とは無関係です。",
        "expenditures": SAMPLE_EXPENDITURES,
    }
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    fieldnames = [
        "politician_name",
        "category",
        "purpose",
        "amount",
        "date",
        "payee_name",
        "payee_address",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(SAMPLE_EXPENDITURES)
    return json_path, csv_path


# ---------------------------------------------------------------------------
# 集計
# ---------------------------------------------------------------------------

def _most_common(values: Iterable[str]) -> str:
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        if value:
            counts[value] += 1
    if not counts:
        return ""
    return sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))[0][0]


def aggregate_payees(
    records: list[Expenditure],
    group_by: GroupBy = "name_and_address",
) -> list[PayeeAggregate]:
    buckets: dict[str, list[Expenditure]] = defaultdict(list)
    for record in records:
        buckets[group_key_for(record, group_by)].append(record)

    aggregates: list[PayeeAggregate] = []
    for key, items in buckets.items():
        politician_map: dict[str, list[Expenditure]] = defaultdict(list)
        category_totals: dict[str, int] = defaultdict(int)
        dates = [item.date for item in items if item.date]
        for item in items:
            politician_map[item.politician_name].append(item)
            label = item.category or item.purpose or "未分類"
            category_totals[label] += item.amount

        politicians: list[PoliticianBreakdown] = []
        for name, person_items in politician_map.items():
            cats = sorted({i.category or i.purpose or "未分類" for i in person_items})
            person_dates = [i.date for i in person_items if i.date]
            politicians.append(
                PoliticianBreakdown(
                    name=name,
                    visit_count=len(person_items),
                    total_amount=sum(i.amount for i in person_items),
                    categories=cats,
                    last_date=max(person_dates) if person_dates else "",
                    items=[
                        {
                            "date": i.date,
                            "amount": i.amount,
                            "category": i.category,
                            "purpose": i.purpose,
                        }
                        for i in sorted(person_items, key=lambda x: x.date)
                    ],
                )
            )
        politicians.sort(key=lambda p: (-p.total_amount, p.name))

        aggregates.append(
            PayeeAggregate(
                payee_name=_most_common(i.payee_name for i in items),
                payee_address=_most_common(i.payee_address for i in items),
                total_amount=sum(i.amount for i in items),
                visit_count=len(items),
                unique_politicians_count=len(politician_map),
                politicians=politicians,
                category_totals=dict(sorted(category_totals.items(), key=lambda kv: -kv[1])),
                first_date=min(dates) if dates else "",
                last_date=max(dates) if dates else "",
                group_key=key,
            )
        )

    aggregates.sort(key=lambda a: (-a.total_amount, a.payee_name))
    return aggregates


# ---------------------------------------------------------------------------
# ジオコーディング
# ---------------------------------------------------------------------------

class GeocodeCache:
    def __init__(self, path: Path):
        self.path = path
        self._data: dict[str, Any] = {}
        if path.exists():
            try:
                self._data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._data = {}

    def get(self, query: str) -> dict[str, Any] | None:
        return self._data.get(query)

    def set(self, query: str, value: dict[str, Any]) -> None:
        self._data[query] = value

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


_MOCK_NAME_HINTS: dict[str, tuple[float, float]] = {
    "銀座久兵衛": (35.66935, 139.76190),
    "赤坂菊乃井": (35.67185, 139.73605),
    "帝国ホテル東京": (35.67218, 139.75855),
    "ホテルニューオータニ": (35.68045, 139.73410),
    "なだ万山茶花": (35.65955, 139.72825),
    "ホテル椿山荘東京": (35.71205, 139.72685),
    "日本交通": (35.63280, 139.73540),
    "国際自動車": (35.66775, 139.75455),
    "ファミリーマート都庁": (35.68963, 139.69175),
    "スターバックスコーヒー都庁第一本庁舎": (35.68955, 139.69210),
    "ヒルトン東京": (35.69340, 139.69090),
    "ザ・リッツ・カールトン東京": (35.66545, 139.73070),
    "山の上ホテル": (35.69935, 139.76750),
    "東京會舘": (35.67805, 139.76150),
    "吉兆青山": (35.67120, 139.71280),
}


def _lookup_mock(address: str, name: str) -> tuple[float, float] | None:
    # 同一住所の別店舗（都庁のファミマとスタバ等）を重ねないよう、店名を優先する。
    name_key = normalize_payee_name(name)
    for hint, coords in _MOCK_NAME_HINTS.items():
        hint_key = normalize_payee_name(hint)
        if hint_key and (hint_key == name_key or hint_key in name_key or name_key in hint_key):
            return coords

    normalized = normalize_address(address)
    for raw, coords in MOCK_COORDINATES.items():
        if normalize_address(raw) == normalized:
            return coords
    for raw, coords in MOCK_COORDINATES.items():
        key = normalize_address(raw)
        if normalized and (normalized.startswith(key) or key.startswith(normalized)):
            return coords
    return None


def geocode_nominatim(query: str, user_agent: str, timeout: int = 20) -> tuple[float, float] | None:
    params = urllib.parse.urlencode(
        {
            "q": query,
            "format": "jsonv2",
            "limit": 1,
            "countrycodes": "jp",
            "addressdetails": 0,
        }
    )
    url = f"https://nominatim.openstreetmap.org/search?{params}"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/json",
            "Accept-Language": "ja",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    if not payload:
        return None
    try:
        return float(payload[0]["lat"]), float(payload[0]["lon"])
    except (KeyError, TypeError, ValueError):
        return None


def geocode_aggregates(
    aggregates: list[PayeeAggregate],
    geocoder: GeocoderName,
    cache_path: Path,
    user_agent: str,
    nominatim_interval: float = 1.1,
) -> None:
    cache = GeocodeCache(cache_path)
    last_nominatim_at = 0.0

    for item in aggregates:
        query = item.payee_address or item.payee_name
        item.geocode_query = query
        cached = cache.get(query)
        if cached and cached.get("lat") is not None:
            item.lat = float(cached["lat"])
            item.lng = float(cached["lng"])
            item.geocode_status = cached.get("status", "cache")
            continue

        coords: tuple[float, float] | None = None
        status = "failed"

        if geocoder in {"mock", "auto"}:
            coords = _lookup_mock(item.payee_address, item.payee_name)
            if coords:
                status = "mock"

        if coords is None and geocoder in {"nominatim", "auto"}:
            elapsed = time.monotonic() - last_nominatim_at
            if last_nominatim_at and elapsed < nominatim_interval:
                time.sleep(nominatim_interval - elapsed)
            coords = geocode_nominatim(query, user_agent=user_agent)
            last_nominatim_at = time.monotonic()
            if coords:
                status = "nominatim"

        if coords is None and geocoder == "nominatim":
            coords = _lookup_mock(item.payee_address, item.payee_name)
            if coords:
                status = "mock_fallback"

        if coords:
            item.lat, item.lng = coords
            item.geocode_status = status
            cache.set(query, {"lat": item.lat, "lng": item.lng, "status": status})
        else:
            item.geocode_status = "failed"
            cache.set(query, {"lat": None, "lng": None, "status": "failed"})

    cache.save()


# ---------------------------------------------------------------------------
# GeoJSON 出力
# ---------------------------------------------------------------------------

def politician_label(politicians: list[PoliticianBreakdown]) -> str:
    parts = [
        f"{p.name}（{p.visit_count}回 / {p.total_amount:,}円）" for p in politicians
    ]
    return "、".join(parts)


def to_geojson(
    aggregates: list[PayeeAggregate],
    source_label: str,
) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    for item in aggregates:
        geometry = None
        if item.lat is not None and item.lng is not None:
            geometry = {
                "type": "Point",
                "coordinates": [item.lng, item.lat],  # GeoJSON は [経度, 緯度]
            }
        features.append(
            {
                "type": "Feature",
                "geometry": geometry,
                "properties": {
                    "payee_name": item.payee_name,
                    "payee_address": item.payee_address,
                    "lat": item.lat,
                    "lng": item.lng,
                    "total_amount": item.total_amount,
                    "visit_count": item.visit_count,
                    "unique_politicians_count": item.unique_politicians_count,
                    "politicians": [asdict(p) for p in item.politicians],
                    "politicians_label": politician_label(item.politicians),
                    "category_totals": item.category_totals,
                    "first_date": item.first_date,
                    "last_date": item.last_date,
                    "geocode_status": item.geocode_status,
                    "geocode_query": item.geocode_query,
                    "group_key": item.group_key,
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "name": "tokyo_assembly_payees",
        "metadata": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "source": source_label,
            "feature_count": len(features),
            "located_count": sum(1 for f in features if f["geometry"] is not None),
            "disclaimer": "サンプルまたは入力データに基づく集計です。実在の支出との一致を保証しません。",
        },
        "features": features,
    }


def print_summary(aggregates: list[PayeeAggregate]) -> None:
    width = 88
    print("=" * width)
    print("支出先集計サマリー")
    print("=" * width)
    header = f"{'支出先':<22} {'回数':>4} {'議員':>4} {'総額':>12} {'位置':<16}"
    print(header)
    print("-" * width)
    for item in aggregates:
        loc = (
            f"{item.lat:.5f},{item.lng:.5f}"
            if item.lat is not None and item.lng is not None
            else f"未取得({item.geocode_status})"
        )
        name = item.payee_name[:22]
        print(
            f"{name:<22} {item.visit_count:>4} {item.unique_politicians_count:>4} "
            f"{item.total_amount:>12,} {loc:<16}"
        )
        print(f"  {politician_label(item.politicians)}")
    print("-" * width)
    print(
        f"件数: {len(aggregates)} 店舗 / "
        f"総支出: {sum(a.total_amount for a in aggregates):,} 円 / "
        f"利用回数合計: {sum(a.visit_count for a in aggregates)}"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="政治資金収支報告書の支出データを店舗・支出先ごとに集計し、GeoJSON を出力します。",
    )
    parser.add_argument(
        "--input",
        "-i",
        type=Path,
        help="入力 JSON または CSV。未指定かつ --mock のときサンプルデータを使います。",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("output/payees.geojson"),
        help="出力 GeoJSON パス（既定: output/payees.geojson）",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="都内の飲食・ホテル・タクシー等を含むサンプル支出（18件 / 15店舗）で実行します。",
    )
    parser.add_argument(
        "--write-sample",
        action="store_true",
        help="サンプル入力を data/sample_expenditures.json と .csv に書き出します。",
    )
    parser.add_argument(
        "--geocoder",
        choices=("mock", "nominatim", "auto"),
        default="mock",
        help="緯度経度の付与方法。mock=内蔵座標、nominatim=OSM無料API、auto=mock優先で不足分をAPI。",
    )
    parser.add_argument(
        "--group-by",
        choices=("name_and_address", "address", "name"),
        default="name_and_address",
        help="グルーピングキー。既定は店舗名+住所（同一建物の別店舗を分離）。",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(".geocode_cache.json"),
        help="ジオコーディング結果のキャッシュファイル。",
    )
    parser.add_argument(
        "--user-agent",
        default="seiji-expenditures-map/1.0 (educational; local-dev)",
        help="Nominatim 利用時の User-Agent（利用規約上、識別可能な値が必要です）。",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="標準出力のサマリーを抑制します。",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="サンプルデータで集計・ジオコーディングの健全性チェックだけ実行します。",
    )
    return parser


def run_self_check() -> None:
    records = expenditures_from_sample()
    if len(records) != len(SAMPLE_EXPENDITURES):
        raise AssertionError(f"サンプル件数の不一致: {len(records)}")

    aggregates = aggregate_payees(records)
    if len(aggregates) != 15:
        raise AssertionError(f"支出先は15店舗になる想定です: {len(aggregates)}")

    kyubey = next(a for a in aggregates if "久兵衛" in a.payee_name)
    if (kyubey.total_amount, kyubey.visit_count, kyubey.unique_politicians_count) != (
        110000,
        2,
        2,
    ):
        raise AssertionError(f"久兵衛の集計が想定と違います: {kyubey}")

    taxi = next(a for a in aggregates if a.payee_name == "日本交通")
    if taxi.total_amount != 11000 or taxi.visit_count != 2:
        raise AssertionError(f"日本交通の集計が想定と違います: {taxi}")

    city_hall = [a for a in aggregates if "西新宿2-8-1" in a.payee_address]
    if len(city_hall) != 2:
        raise AssertionError("都庁住所のファミマとスタバは別支出先として残す想定です")

    geocode_aggregates(
        aggregates,
        geocoder="mock",
        cache_path=Path(tempfile.gettempdir()) / "seiji-geocode-self-check.json",
        user_agent="seiji-expenditures-map/self-check",
    )
    missing = [a.payee_name for a in aggregates if a.lat is None or a.lng is None]
    if missing:
        raise AssertionError(f"モック座標を付与できませんでした: {missing}")

    famima = next(a for a in aggregates if "ファミリーマート" in a.payee_name)
    starbucks = next(a for a in aggregates if "スターバックス" in a.payee_name)
    if (famima.lat, famima.lng) == (starbucks.lat, starbucks.lng):
        raise AssertionError("同一建物の別店舗は地図上で座標をずらす想定です")

    geojson = to_geojson(aggregates, source_label="self-check")
    if geojson["metadata"]["located_count"] != 15:
        raise AssertionError("全店舗に geometry が付いている想定です")
    print("self-check: OK (18件 → 15店舗、全件に緯度経度を付与)")


def main(argv: list[str] | None = None) -> int:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except AttributeError:
            pass

    args = build_parser().parse_args(argv)

    if args.self_check:
        run_self_check()
        return 0

    if args.write_sample or args.mock:
        json_path, csv_path = write_sample_inputs(Path("data"))
        if not args.quiet:
            print(f"サンプル入力を書き出しました: {json_path} / {csv_path}")

    if args.input:
        records = load_records(args.input)
        source_label = str(args.input)
    elif args.mock:
        records = expenditures_from_sample()
        source_label = "mock"
    else:
        build_parser().error("--input を指定するか、--mock でサンプルデータを使ってください")

    if not records:
        print("入力レコードが 0 件です。", file=sys.stderr)
        return 1

    aggregates = aggregate_payees(records, group_by=args.group_by)
    geocode_aggregates(
        aggregates,
        geocoder=args.geocoder,
        cache_path=args.cache,
        user_agent=args.user_agent,
    )
    geojson = to_geojson(aggregates, source_label=source_label)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(geojson, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    sidecar = args.output.with_suffix(".json")
    if sidecar != args.output:
        sidecar.write_text(
            json.dumps(
                {
                    "metadata": geojson["metadata"],
                    "payees": [feature["properties"] for feature in geojson["features"]],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    if not args.quiet:
        print_summary(aggregates)
        print(f"\nGeoJSON: {args.output}")
        print(f"JSON:    {sidecar}")
        failed = [a for a in aggregates if a.geocode_status == "failed"]
        if failed:
            print(f"警告: 座標を付与できなかった支出先が {len(failed)} 件あります。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
