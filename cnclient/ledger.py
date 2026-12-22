"""Closed-loop accounting for an inventory baseline, a map instance and each return."""

from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import time

from truediv.atomic_file import write_atomic
from truediv.cn_prices import CST, ChinaPrices
from truediv.log_watcher import is_hideout, is_map, is_subarea
from truediv.loot_diff import gained
from truediv.quotes import Stack


def fresh():
    return {
        "start": None,
        "elapsed": 0,
        "runs": [],
        "stage": "idle",
        "base": None,
        "current": None,
        "entered": None,
        "session": 1,
        "baseWarnings": [],
    }


def cost_ex(settings):
    return settings["waystone"] + sum(p / n for p, n in settings["tablets"])


class Ledger:
    def __init__(self, path: Path, clock=time.time):
        self.path = path
        self.now = clock
        self.data = json.loads(path.read_bytes()) if path.exists() else fresh()
        self.prices: ChinaPrices | None = None
        self.note = "在藏身处打开背包，读取进图前数量"
        if self.data["start"] is not None:
            self.now = lambda: self.data.get("savedAt", self.data["start"])
            self.stop("上次未正常结束，请核对记录")
            self.now = clock

    @property
    def running(self):
        return self.data["start"] is not None

    @property
    def stage(self):
        return self.data["stage"]

    @property
    def current(self):
        return self.data["runs"][self.data["current"]]

    def save(self):
        self.data["savedAt"] = self.now()
        write_atomic(self.path, json.dumps(self.data, ensure_ascii=False, allow_nan=False).encode())

    def start(self):
        if self.running:
            return
        self.data.update(start=self.now(), stage="base", base=None, current=None, baseWarnings=[])
        self.note = "请在藏身处打开背包，等待读取初始数量"
        self.save()

    def _flag(self, msg):
        if msg not in self.current["warnings"]:
            self.current["warnings"].append(msg)

    def _leave(self):
        self.current["seconds"] += max(0, self.now() - self.data["entered"])
        self.data.update(stage="return", entered=None)
        self.note = "回城后先打开背包，结算后再存仓"

    def stop(self, reason="暂停时未结算"):
        if not self.running:
            return
        if self.stage == "map":
            self._leave()
        if self.stage == "return":
            self._flag(reason)
        d = self.data
        d.update(
            start=None,
            stage="idle",
            elapsed=d["elapsed"] + max(0, self.now() - d["start"]),
            base=None,
            current=None,
        )
        self.note = "已停止，记录保存在本机"
        self.save()

    def new_session(self):
        self.stop()
        if self.data["runs"]:
            file = self.path.with_name(f"session-{self.data['session']}-{time.time_ns()}.json")
            write_atomic(file, self.path.read_bytes())
        self.data = dict(fresh(), session=self.data["session"] + 1)
        self.note = "新场次已就绪"
        self.save()

    def area(self, area, seed, settings):
        if not self.running or is_subarea(area):
            return
        if is_hideout(area):
            if self.stage == "map":
                self._leave()
                self.save()
            return
        if not is_map(area):
            if self.stage in ("map", "return"):
                self._flag("途经其他区域，请核对")
                if self.stage == "map":
                    self._leave()
            self.data.update(stage="base", base=None)
            self.note = "途经其他区域，回藏身处后请重新读包"
            self.save()
            return
        self.enter(area, seed, settings)

    def enter(self, area, seed, settings):
        key = [area, seed]
        d = self.data
        if not self.running:
            return
        if self.stage == "map":
            if self.current["key"] == key:
                return
            self._leave()
        if self.stage == "return":
            if self.current["key"] == key:
                d.update(stage="map", entered=self.now())
                self.current["entries"] += 1
                self.note = "已重进原图，回城后合并结算"
                self.save()
                return
            self._flag("未读取回城背包")
            d["base"] = None
        if d["current"] is None or self.current["key"] != key:
            d["runs"].append(
                {
                    "key": key,
                    "time": datetime.fromtimestamp(self.now()).strftime("%H:%M:%S"),
                    "seconds": 0,
                    "entries": 0,
                    "counts": {},
                    "warnings": [],
                    "cost": cost_ex(settings),
                    "rate": None,
                    "units": {},
                    "season": None,
                }
            )
            d["current"] = len(d["runs"]) - 1
        self.current["entries"] += 1
        d.update(stage="map", entered=self.now())
        if d["base"] is None:
            self._flag("缺少进图前背包，未自动计入")
        for flag in d["baseWarnings"]:
            self._flag("进图前" + flag)
        self.note = "图内计时中，等待返回藏身处"
        self.save()

    def snapshot(self, counts, warnings):
        if self.stage not in ("base", "ready", "return"):
            return
        returned = self.stage == "return"
        if returned:
            before = self.data["base"]
            if before is not None:

                def stacks(values):
                    return {k: Stack(v, 0.0) for k, v in values.items()}

                delta = gained(stacks(before), stacks(counts))
                merged = Counter(self.current["counts"])
                merged.update({k: v.quantity for k, v in delta.items()})
                self.current["counts"] = dict(merged)
            for flag in warnings:
                self._flag("回城时" + flag)
            self.price(self.current)
            self.note = "已结算，可以存仓。清包后请让背包保持可见一秒"
        else:
            self.note = "背包数量已更新，可以进图"
        self.data.update(base=counts, baseWarnings=warnings, stage="ready")
        self.save()

    def price(self, run):
        p = self.prices
        if not p or run["season"] not in (None, p.season):
            return
        if not run["rate"]:
            run.update(rate=p.rate, season=p.season, quoted=p.as_of.isoformat())
        for k in run["counts"]:
            if k in p.units:
                run["units"].setdefault(k, p.units[k])

    def correct(self, idx, counts, cost):
        if idx == self.data["current"] and self.stage in ("map", "return"):
            raise ValueError("请等本图结算后再修改")
        if not 0 <= idx < len(self.data["runs"]):
            raise ValueError("找不到该地图")
        run = self.data["runs"][idx]
        run.update(counts=counts, cost=cost, warnings=[], edited=True)
        self.price(run)
        self.save()

    def view(self):
        d = self.data
        rows = []
        for i, run in enumerate(d["runs"]):
            seconds = run["seconds"]
            if d["current"] == i and self.stage == "map":
                seconds += max(0, self.now() - d["entered"])
            rate = run["rate"]
            gross = sum(n * run["units"].get(k, 0) for k, n in run["counts"].items())
            rows.append(
                {
                    **run,
                    "seconds": round(seconds),
                    "gross": gross,
                    "net": gross - run["cost"] / rate if rate else None,
                    "pending": [k for k in run["counts"] if k not in run["units"]],
                }
            )
        elapsed = d["elapsed"] + (max(0, self.now() - d["start"]) if self.running else 0)
        return {
            "runs": rows,
            "session": d["session"],
            "stage": self.stage,
            "elapsed": int(elapsed),
            "active": d["current"],
            "base": d["base"],
            "note": self.note,
            "baseWarnings": d["baseWarnings"],
            "market": self.prices.as_of.astimezone(CST).strftime("%m-%d %H:%M") if self.prices else None,
        }
