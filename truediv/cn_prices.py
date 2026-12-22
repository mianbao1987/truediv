"""Opt-in PoE2 China quotes, isolated from the desktop client's international cache."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path

from . import feed_http
from .atomic_file import write_atomic
from .contracts import PriceSnapshot

SOURCE = "https://poecurrency.top"
CST = timezone(timedelta(hours=8))
MAX_AGE = timedelta(hours=6)
MAX_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class ChinaPrices:
    season: str
    as_of: datetime
    rate: float
    units: dict[str, float]
    labels: dict[str, str]

    def snapshot(self) -> PriceSnapshot:
        return PriceSnapshot(self.season, self.as_of.isoformat(), self.rate, SOURCE)


def _mid(row: dict, now: datetime) -> float | None:
    if row.get("error") is not False or row.get("currency_unit") not in ("e", "d"):
        return None
    sides = row.get("latest_buy1"), row.get("latest_sell1")
    if not all(type(x) in (float, int) and 1e-12 <= x <= 1e9 and math.isfinite(x) for x in sides):
        return None
    if max(sides) > 1.5 * min(sides):
        return None
    try:
        at = datetime.strptime(row["latest_datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST)
    except (KeyError, TypeError, ValueError):
        return None
    if timedelta() <= now - at <= MAX_AGE:
        return sum(sides) / 2
    return None


def parse_prices(data: dict, ids: dict[str, str]) -> ChinaPrices:
    """Freeze at import time so a saved session can be replayed with the original prices."""
    if not isinstance(data, dict) or data.get("source") != SOURCE or data.get("version") != 2:
        raise ValueError("需要 POE2 国服行情文件")
    season = data.get("season")
    if not isinstance(season, str) or not season.strip() or not season.isprintable():
        raise ValueError("国服行情缺少赛季")
    now = datetime.fromisoformat(data["as_of"])
    if now.utcoffset() is None:
        raise ValueError("快照时间缺少时区")
    rows = []
    for group in data["summary"]:
        if not isinstance(group, dict) or not isinstance(group.get("items"), list):
            raise ValueError("国服行情分组格式错误")
        rows.extend(r for r in group["items"] if isinstance(r, dict) and isinstance(r.get("engname"), str))
    counts = Counter(r["engname"] for r in rows)
    unique = {r["engname"]: r for r in rows if counts[r["engname"]] == 1}
    divine = unique.get("Divine Orb", {})
    rate = _mid(divine, now)
    if not rate or rate < 1e-6 or divine["currency_unit"] != "e":
        raise ValueError("神圣石兑崇高石汇率缺失、过期或异常，无法结算")
    units = {"divine": 1.0, "exalted": 1.0 / rate}
    labels = {}
    for name, item_id in ids.items():
        row = unique.get(name, {})
        label = row.get("item_name")
        labels[item_id] = label if isinstance(label, str) and label.isprintable() and label.strip() else name
        value = _mid(row, now)
        if value and item_id not in units:
            units[item_id] = value if row["currency_unit"] == "d" else value / rate
    return ChinaPrices(season, now, rate, units, labels)


def refresh(path: Path, ids: dict[str, str]) -> ChinaPrices:
    """Only this explicit operation goes online. Never replace a valid file with an invalid response."""
    if os.getenv("TRUEDIV_PRICE_FEED_URL") == "off":
        raise ValueError("离线模式下无法刷新行情")
    if path.exists():
        existing = json.loads(path.read_bytes())
        if not isinstance(existing, dict) or existing.get("source") != SOURCE or existing.get("version") != 2:
            raise ValueError("目标已存在且并非国服行情快照")
    index, _ = feed_http.get_json(f"{SOURCE}/api/season_list", 64 * 1024)
    seasons = (index or {}).get("poe2")
    if not isinstance(seasons, list) or not seasons:
        raise ValueError("无法确认当前 POE2 国服赛季")
    raw, _ = feed_http.get_bytes(f"{SOURCE}/api/summary?version=2", MAX_BYTES, accept="application/json")
    data = {
        "source": SOURCE,
        "version": 2,
        "season": seasons[0],
        "as_of": datetime.now(CST).isoformat(),
        "summary": json.loads(raw or b""),
    }
    prices = parse_prices(data, ids)
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, encoded)
    return prices
