"""無料の住所ジオコーダ（国土地理院 → HeartRails → Geocoding.jp → Nominatim）。"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from aggregate_expenditures import GeocodeCache, PayeeAggregate, geocode_nominatim, nfkc

GSI_URL = "https://msearch.gsi.go.jp/address-search/AddressSearch"
HEARTRAILS_URL = "https://geoapi.heartrails.com/api/json"
GEOCODING_JP_URL = "https://www.geocoding.jp/api/"

JP_ADDRESS_RE = re.compile(
    r"北海道|東京都|京都府|大阪府|.+?[都道府県]|[市区町村郡]|丁目|番地|号|〒\s*\d{3}"
)
FOREIGN_ADDRESS_RE = re.compile(
    r"\b(?:USA|U\.S\.A\.?|United States|Ireland|Germany|Deutschland|Switzerland|"
    r"France|UK|United Kingdom|Canada|Australia|Malaysia|Singapore|China|"
    r"Korea|Italy|Spain|Netherlands|Belgium|Austria|Sweden|Norway|Denmark|"
    r"Dublin|Zurich|Z[uü]rich|Cologne|K[oö]ln|San Jose|New York|London|Paris|"
    r"California|Selangor|KLIA|Almaden|Hatch Street|Fenian Street|"
    r"Riverwalk|Citywest|Maarweg)\b|"
    r"\b(?:LLC|GmbH|S\.?A\.?)\b|"
    r",\s*(?:CA|NY|TX|WA|FL)\b",
    re.IGNORECASE,
)


def should_skip_geocode(address: str, name: str = "") -> bool:
    """海外住所や団体名だけの行は地図化しない。"""
    addr = nfkc(address or "").strip()
    org = nfkc(name or "").strip()
    blob = addr or org
    if not blob:
        return True
    if FOREIGN_ADDRESS_RE.search(blob):
        return True
    if not addr or addr == org:
        return True
    if not JP_ADDRESS_RE.search(addr):
        return True
    return False


def _get_json(url: str, user_agent: str, timeout: int = 20) -> Any:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def geocode_gsi(query: str, user_agent: str) -> tuple[float, float] | None:
    url = f"{GSI_URL}?{urllib.parse.urlencode({'q': query})}"
    try:
        payload = _get_json(url, user_agent=user_agent)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    if not payload:
        return None
    try:
        lng, lat = payload[0]["geometry"]["coordinates"][:2]
        return float(lat), float(lng)
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def geocode_heartrails(query: str, user_agent: str) -> tuple[float, float] | None:
    params = urllib.parse.urlencode(
        {"method": "suggest", "matching": "like", "keyword": query}
    )
    url = f"{HEARTRAILS_URL}?{params}"
    try:
        payload = _get_json(url, user_agent=user_agent)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    locations = (payload or {}).get("response", {}).get("location") or []
    if isinstance(locations, dict):
        locations = [locations]
    if not locations:
        return None
    try:
        first = locations[0]
        return float(first["y"]), float(first["x"])
    except (KeyError, TypeError, ValueError):
        return None


def geocode_jp(query: str, user_agent: str) -> tuple[float, float] | None:
    url = f"{GEOCODING_JP_URL}?{urllib.parse.urlencode({'q': query})}"
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/xml"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            xml_text = response.read().decode("utf-8", errors="replace")
        root = ET.fromstring(xml_text)
        lat = root.findtext("coordinate/lat")
        lng = root.findtext("coordinate/lng")
        if lat is None or lng is None:
            return None
        return float(lat), float(lng)
    except (urllib.error.URLError, TimeoutError, ET.ParseError, TypeError, ValueError):
        return None


def _sleep_since(last_at: float, interval: float) -> float:
    if last_at:
        elapsed = time.monotonic() - last_at
        if elapsed < interval:
            time.sleep(interval - elapsed)
    return time.monotonic()


def geocode_aggregates_free(
    aggregates: list[PayeeAggregate],
    cache_path,
    user_agent: str,
    *,
    include_geocoding_jp: bool = False,
    include_nominatim: bool = True,
    log=print,
) -> None:
    cache = GeocodeCache(cache_path)
    last_gsi = last_heart = last_jp = last_nom = 0.0
    lookups = 0

    for item in aggregates:
        query = nfkc(item.payee_address) or nfkc(item.payee_name)
        item.geocode_query = query
        if should_skip_geocode(item.payee_address, item.payee_name):
            item.geocode_status = "skipped"
            continue

        cached = cache.get(query)
        if cached and cached.get("lat") is not None:
            item.lat = float(cached["lat"])
            item.lng = float(cached["lng"])
            item.geocode_status = cached.get("status", "cache")
            continue

        coords: tuple[float, float] | None = None
        status = "failed"

        last_gsi = _sleep_since(last_gsi, 0.35)
        coords = geocode_gsi(query, user_agent)
        last_gsi = time.monotonic()
        if coords:
            status = "gsi"

        if coords is None:
            last_heart = _sleep_since(last_heart, 0.35)
            coords = geocode_heartrails(query, user_agent)
            last_heart = time.monotonic()
            if coords:
                status = "heartrails"

        if coords is None and include_geocoding_jp:
            last_jp = _sleep_since(last_jp, 10.0)
            coords = geocode_jp(query, user_agent)
            last_jp = time.monotonic()
            if coords:
                status = "geocoding_jp"

        if coords is None and include_nominatim:
            last_nom = _sleep_since(last_nom, 1.1)
            coords = geocode_nominatim(query, user_agent=user_agent)
            last_nom = time.monotonic()
            if coords:
                status = "nominatim"

        if coords:
            item.lat, item.lng = coords
            item.geocode_status = status
            cache.set(query, {"lat": item.lat, "lng": item.lng, "status": status})
            log(f"[geocode] {status}: {item.payee_name} / {query}")
        else:
            item.geocode_status = "failed"
            cache.set(query, {"lat": None, "lng": None, "status": "failed"})
            log(f"[geocode] 失敗: {item.payee_name} / {query}")

        lookups += 1
        if lookups % 50 == 0:
            cache.save()

    cache.save()
