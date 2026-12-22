"""Chinese per-map reports from local inventory pairs. No game automation or desktop configuration changes."""

import argparse
from datetime import datetime
from functools import cached_property
import json
import math
from pathlib import Path
import sqlite3
import sys

import numpy as np
from PIL import Image

from . import feed_http
from .cn_history import load_session
from .cn_prices import CST, MAX_AGE, ChinaPrices, parse_prices, refresh
from .contracts import GridRect
from .costs import price_profile, validate_profile
from .coverage import per_hour
from .local_catalog import LocalCatalog
from .loot_diff import gained, merge, value_of
from .quotes import Stack
from .vision import InventoryReader

ROOT = Path(__file__).resolve().parents[1]


def _seconds(value):
    if type(value) not in (int, float) or not 0 < value <= 31 * 86400 or not math.isfinite(value):
        raise ValueError("时长须为正数，单位为秒，最长 31 天")
    return value


class Inventories:
    def __init__(self, base: Path, catalog: LocalCatalog, prices: ChinaPrices):
        self.base, self.catalog, self.prices = base, catalog, prices

    @cached_property
    def reader(self):
        return InventoryReader(self.catalog)

    def _image(self, name: str) -> dict[str, int]:
        if Path(name).anchor or ":" in name:
            raise ValueError("背包截图必须使用相对路径")
        path = (self.base / name).resolve()
        if not path.is_relative_to(self.base.resolve()) or path.suffix.lower() != ".png":
            raise ValueError("只读取本次记录目录内的 PNG 背包格截图")
        with Image.open(path, formats=["PNG"]) as image:
            w, h = image.size
            if not (200 <= h <= 800 and abs(w / h - 12 / 5) < 0.04):
                raise ValueError("请裁剪至完整的 12×5 背包格")
            rgb = image.convert("RGB")
        snap = self.reader.read(np.asarray(rgb)[:, :, ::-1], GridRect(0, 0, w, h))
        counts = {}
        for item in snap.items:
            # A single item usually has no printed stack count. Review suspicious white strokes.
            x, y = round(item.col * w / 12), round(item.row * h / 5)
            corner = rgb.crop((x, y, x + round(w * 38 / 630), y + round(h * 20 / 262))).resize((38, 20))
            ink = sum(n for n, color in corner.getcolors(760) if min(color) >= 240)
            if not item.item_id or not item.quantity or (item.quantity == 1 and ink >= 24):
                raise ValueError(
                    f"{name} 第 {item.row + 1} 行第 {item.col + 1} 列需人工复核，请改用核实后的数量表"
                )
            counts[item.item_id] = counts.get(item.item_id, 0) + item.quantity
        return counts

    def read(self, obj) -> dict[str, Stack]:
        counts = self._image(obj) if isinstance(obj, str) else obj
        if not isinstance(counts, dict):
            raise ValueError("背包应为物品数量表或相对 PNG 路径")
        inventory = {}
        for key, n in counts.items():
            if not key or not key.isprintable() or type(n) is not int or not 0 <= n <= 1_000_000:
                raise ValueError("背包数量须为非负整数，物品 ID 不能为空")
            inventory[key] = Stack(n, self.prices.units.get(key, 0.0))
        return inventory


def report(session: dict, inv: Inventories) -> dict:
    prices = inv.prices
    if not isinstance(session, dict) or session.get("season") != prices.season:
        raise ValueError("记录与国服行情赛季不同")
    elapsed = _seconds(session["seconds"])
    maps = session["maps"]
    if not isinstance(maps, list) or not maps:
        raise ValueError("至少需要一张地图")
    rows = []
    map_time = gross = costs = 0.0
    missing = set()
    for index, run in enumerate(maps, 1):
        parts = run.get("costs", session.get("costs"))
        if not isinstance(parts, list) or any(
            c.get("kind") not in ("manual", "tablet") or "price" not in c or c.get("unit") not in ("ex", "div")
            for c in parts
        ):
            raise ValueError("请提供引路石和石板成本，明确零成本时填 []")
        if len(parts) > 40:
            raise ValueError("每图最多 40 项成本")
        profile = validate_profile({"name": "国服", "components": parts}, None)
        cost = price_profile(profile, prices).total
        trips = run["trips"]
        if not isinstance(trips, list) or not trips:
            raise ValueError(f"第 {index} 张图缺少背包记录")
        loot = {}
        for trip in trips:
            loot = merge(loot, gained(inv.read(trip["before"]), inv.read(trip["after"])))
        seconds = _seconds(run["seconds"])
        map_time += seconds
        value = value_of(loot)
        gross += value
        costs += cost
        missing.update(k for k in loot if k not in prices.units)
        items = [
            {
                "id": k,
                "名称": prices.labels.get(k, k),
                "新增": s.quantity,
                "估值D": round(s.value, 6) if k in prices.units else None,
            }
            for k, s in loot.items()
        ]
        rows.append(
            {
                "地图": run.get("name", index),
                "进入次数": run.get("entries", len(trips)),
                "图内秒数": seconds,
                "通货": items,
                "已估D": round(value, 6),
                "成本D": round(cost, 6),
                "已估净额D": round(value - cost, 6),
            }
        )
    if map_time > elapsed:
        raise ValueError("整场时长不能短于图内时长总和")

    def rate(seconds):
        value = per_hour(gross - costs, seconds)
        return round(value, 4) if value is not None else None

    return {
        "赛季": prices.season,
        "快照时间": prices.as_of.isoformat(),
        "每D崇高石": prices.rate,
        "逐图": rows,
        "待估ID": sorted(missing),
        "整场秒数": elapsed,
        "图内秒数": map_time,
        "已估D": round(gross, 6),
        "总成本D": round(costs, 6),
        "已估净额D": round(gross - costs, 6),
        "图内已估净时薪D": rate(map_time),
        "整场已估净时薪D": rate(elapsed),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="TrueDiv 国服结算 · 默认仅使用本地数据")
    sub = parser.add_subparsers(dest="command", required=True)
    update = sub.add_parser("refresh", help="从 poecurrency.top 下载当前赛季行情")
    update.add_argument("prices", type=Path)
    analyze = sub.add_parser("report", help="按保存的行情离线计算净时薪")
    analyze.add_argument("prices", type=Path)
    analyze.add_argument("session", type=Path)
    history = sub.add_parser("history", help="只读导入已结束的 TrueDiv 场次，按国服成本和价格重算")
    history.add_argument("prices", type=Path)
    history.add_argument("database", type=Path)
    history.add_argument("strategy", type=Path)
    history.add_argument("--session-id", type=int, help="默认使用最近结束的场次")
    args = parser.parse_args(argv)
    try:
        catalog = LocalCatalog(ROOT / "data" / "cache")
        ids = {i.name: i.id for i in catalog.items()}
        if args.command == "refresh":
            prices = refresh(args.prices, ids)
            print(f"{prices.season} · {len(prices.units)} 项可估值 · 1 D ≈ {prices.rate:g} 崇高石")
            return
        prices = parse_prices(json.loads(args.prices.read_bytes()), ids)
        if datetime.now(CST) - prices.as_of > MAX_AGE:
            print("提示：正在用历史快照结算，当前价格可能不同。", file=sys.stderr)
        if args.command == "history":
            session = load_session(args.database, args.session_id, json.loads(args.strategy.read_bytes()))
            data = report(session, Inventories(args.database.parent, catalog, prices))
            data["历史场次ID"] = session["session_id"]
        else:
            session = json.loads(args.session.read_bytes())
            data = report(session, Inventories(args.session.parent, catalog, prices))
        print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    except (
        *feed_http.ERRORS,
        sqlite3.Error,
        AttributeError,
        RecursionError,
        Image.DecompressionBombError,
    ) as error:
        parser.error(f"国服结算失败，检查文件和字段。{error}")


if __name__ == "__main__":
    main()
