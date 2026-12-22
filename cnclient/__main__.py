"""Local UTF-8 JSON-lines service for the CN desktop. All game access stays on this thread."""

import ctypes
from datetime import datetime
import json
import math
from pathlib import Path
from queue import SimpleQueue, Empty
import sys
from threading import Thread
import time

import cv2
from mss.exception import ScreenShotError
from truediv.atomic_file import write_atomic
from truediv.cn import ROOT
from truediv.cn_prices import CST, MAX_AGE, parse_prices, refresh
from truediv.local_catalog import LocalCatalog
from truediv.vision import InventoryReader

from .input import Tail, Windows, calibrated, read_grid, visible
from .ledger import Ledger

DEFAULTS = {
    "log": "",
    "pad": True,
    "shortcut": True,
    "padBox": None,
    "mouseBox": None,
    "waystone": 0,
    "tablets": [[0, 1], [0, 1], [0, 1]],
    "online": False,
}
COMMON = {
    "chance-shard": "机会石碎片",
    "etcher": "蚀刻师的棱镜",
    "artificers": "工匠石",
    "fracturing-orb": "破裂石",
    "greater-essence-of-enhancement": "强效强化精华",
    "greater-vision-rune": "高级视野符文",
    "perfect-vision-rune": "完美视野符文",
    "lesser-vision-rune": "低级视野符文",
    "lesser-iron-rune": "低级钢铁符文",
    "lesser-stone-rune": "低级磐石符文",
    "lesser-storm-rune": "低级风暴符文",
    "lesser-desert-rune": "低级沙漠符文",
    "lesser-essence-of-haste": "低阶迅捷精华",
    "lesser-essence-of-insulation": "低阶绝缘精华",
    "lesser-essence-of-seeking": "低阶寻觅精华",
    "lesser-essence-of-sorcery": "低阶魔法精华",
    "lesser-essence-of-thawing": "低阶熔解精华",
    "lesser-essence-of-the-infinite": "低阶永恒精华",
    "liquid-verisium": "液态维里西姆",
    "omen-of-chaotic-effectiveness": "混沌效能预兆",
    "omen-of-chaotic-monsters": "混沌怪物预兆",
    "omen-of-chaotic-quantity": "混沌数量预兆",
    "omen-of-chaotic-rarity": "混沌稀有度预兆",
    "rune-of-acrobatics": "杂技符文",
    "kamasas-orb-of-sacrifice": "卡玛萨的献祭宝珠",
    "kopecs-orb-of-sacrifice": "科佩克的献祭宝珠",
    "yaomacs-orb-of-sacrifice": "尧马克的献祭宝珠",
    "yuguls-orb-of-sacrifice": "尤格尔的献祭宝珠",
    **{f"thaumaturgic-flux-{n}": f"秘术溶剂（等级{n}）" for n in range(12, 21)},
    "chaos": "混沌石",
    "divine": "神圣石",
    "exalted": "崇高石",
    "vaal": "瓦尔宝珠",
    "chance": "机会石",
    "breach-splinter": "裂隙碎片",
    "regal": "富豪石",
    "alch": "点金石",
    "annul": "剥离石",
    "aug": "增幅石",
    "transmute": "蜕变石",
    "wisdom": "鉴定卷轴",
    "gcp": "宝石匠的棱镜",
}


def send(kind, **data):
    print(json.dumps({"type": kind, **data}, ensure_ascii=False, allow_nan=False), flush=True)


def number(n, maximum=10000000):
    if type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= maximum:
        raise ValueError("数量和成本必须是有效的非负数字")
    return n


def validate(settings):
    number(settings["waystone"])
    if len(settings["tablets"]) != 3:
        raise ValueError("需要三块石板的配置")
    for price, uses in settings["tablets"]:
        number(price)
        if type(uses) is not int or not 1 <= uses <= 1000:
            raise ValueError("石板次数应为 1 至 1000 的整数")
    for key in ("online", "pad", "shortcut"):
        if type(settings[key]) is not bool:
            raise ValueError("设置开关无效")
    if settings["log"] and (
        Path(settings["log"]).suffix.lower() != ".txt" or not Path(settings["log"]).is_file()
    ):
        raise ValueError("请选择有效的 Client.txt")


class Service:
    def __init__(self, home, queue):
        self.home, self.queue = home, queue
        self.book = Ledger(home / "current.json")
        self.settings = DEFAULTS.copy()
        self.config = home / "settings.json"
        if self.config.exists():
            self.settings.update(json.loads(self.config.read_bytes()))
        self.catalog = LocalCatalog(ROOT / "data/cache")
        self.ids = {i.name: i.id for i in self.catalog.items()}
        self.reader = InventoryReader(self.catalog)
        self.win = Windows() if sys.platform == "win32" else None
        self.cache = home / "prices.json"
        self.loading = False
        self.next_refresh = self.next_read = self.next_send = 0
        self.tail = self.candidate = self.last = None
        self.found = False
        self.status = "尚未开始"
        self.market_error = ""
        self.area = ""
        self.calibrating = False
        self.manual_id = 0
        if self.cache.exists():
            try:
                self.book.prices = parse_prices(json.loads(self.cache.read_bytes()), self.ids)
                self.next_refresh = time.time() + max(
                    0, 3600 - (datetime.now(CST) - self.book.prices.as_of).total_seconds()
                )
            except (ValueError, TypeError, KeyError):
                self.market_error = "本地行情无效，请重新刷新"
        self.catalog_event()
        self.view()

    def catalog_event(self):
        p = self.book.prices
        labels = {i.id: COMMON.get(i.id, i.name) for i in self.catalog.items()}
        if p:
            labels.update({k: v for k, v in p.labels.items() if k not in COMMON or not v.isascii()})
        send("catalog", labels=labels, units=p.units if p else {}, settings=self.settings)

    def view(self):
        p = self.book.prices
        send(
            "state",
            **self.book.view(),
            found=self.found,
            status=self.status,
            area=self.area,
            controller=bool(self.win and self.win.pad),
            loading=self.loading,
            marketError=self.market_error,
            rate=p.rate if p else None,
            season=p.season if p else None,
            stale=bool(p and datetime.now(CST) - p.as_of > MAX_AGE),
        )
        self.next_send = time.monotonic() + 1

    def fetch(self):
        if self.loading:
            return
        self.loading = True
        self.next_refresh = time.time() + 3600

        def run():
            try:
                self.queue.put(("prices", refresh(self.cache, self.ids)))
            except Exception as e:
                self.queue.put(("marketError", f"行情刷新失败，保留原价和数量。{e}"))

        Thread(target=run, daemon=True).start()

    def setting(self, changes):
        settings = self.settings | changes
        validate(settings)
        if self.book.running and any(settings[k] != self.settings[k] for k in ("pad", "log")):
            raise ValueError("切换日志或布局之前请先停止记账")
        write_atomic(self.config, json.dumps(settings, ensure_ascii=False).encode())
        self.settings = settings
        self.catalog_event()

    def command(self, cmd, obj):
        b = self.book
        if cmd == "start" and not b.running:
            self.tail = Tail(self.settings["log"]) if self.settings["log"] else None
            self.candidate = self.last = None
            self.area = ""
            b.start()
        elif cmd == "stop":
            b.stop()
            self.tail = None
            self.status = "已停止"
        elif cmd == "new":
            b.new_session()
            self.tail = None
            self.status = "尚未开始"
        elif cmd == "save":
            self.setting({k: obj[k] for k in ("log", "pad", "waystone", "tablets", "online", "shortcut")})
            send("saved")
        elif cmd == "calibrated":
            self.calibrating = False
            if obj is not None:
                if obj:
                    calibrated(1920, 1080, obj)
                self.setting({"padBox" if self.settings["pad"] else "mouseBox": obj or None})
                self.last = self.candidate = None
                b.note = "校准框已保存" if obj else "已恢复默认背包区域"
        elif cmd == "correct":
            counts = {k: number(v, 1000000) for k, v in obj["counts"].items() if type(v) is int and v > 0}
            if not set(counts) <= set(self.ids.values()):
                raise ValueError("物品 ID 不在识别目录内")
            b.correct(obj["index"], counts, number(obj["cost"]))
            send("saved")
        elif cmd == "refresh":
            self.fetch()
        elif cmd == "prices":
            self.loading = False
            self.market_error = ""
            b.prices = obj
            for run in b.data["runs"]:
                if run is not (
                    b.current if b.data["current"] is not None and b.stage in ("map", "return") else None
                ):
                    b.price(run)
            b.save()
            self.catalog_event()
        elif cmd == "marketError":
            self.loading = False
            self.market_error = obj
        self.view()

    def capture(self, hwnd, trigger):
        b = self.book
        if self.tail and b.stage == "map":
            self.status = "地图内 · 自动计时"
            return
        if not self.tail and not trigger:
            self.status = (
                "双击 R3 或按 F8 读包" if self.settings["pad"] and self.settings["shortcut"] else "按 F8 读包"
            )
            return
        now = time.monotonic()
        if not trigger and now < self.next_read:
            return
        self.next_read = now + 0.20
        box = self.settings["padBox" if self.settings["pad"] else "mouseBox"]
        frame = self.win.sample(hwnd, box)
        if frame is None or not visible(frame, bool(box)):
            self.candidate = None
            self.status = "未检测到背包 · F9 校准"
            if not trigger or frame is None or not box:
                if trigger:
                    self.alert("请打开完整背包，按 F9 校准后重试")
                return
            # A calibrated explicit capture can recover low-contrast dividers.
            if frame.std() < 5:
                self.alert("画面无效，请使用无边框窗口")
                return
        sig = cv2.resize(frame, (96, 40), interpolation=cv2.INTER_AREA)
        if not trigger:
            if self.candidate is None or (cv2.absdiff(sig, self.candidate) > 8).mean() > 0.004:
                self.candidate = sig
                self.status = "等待背包稳定"
                return
            if b.stage != "return" and self.last is not None and cv2.absdiff(sig, self.last).max() <= 3:
                self.status = "背包已读取"
                return
        result = read_grid(self.reader, frame, manual=True)
        if result is None:
            self.status = "无法读取，请校准"
            return
        counts, warnings = result
        if not self.tail:
            if b.stage == "map":
                b._leave()
            else:
                b.snapshot(counts, warnings)
                self.manual_id += 1
                b.enter("手动记录", self.manual_id, self.settings)
                self.status = "已开始本图，回城后再次读包"
                self.alert(self.status)
                self.view()
                return
        first = b.stage == "base"
        returned = b.stage == "return"
        if returned or counts != b.data["base"] or warnings != b.data["baseWarnings"]:
            b.snapshot(counts, warnings)
        self.last = sig
        self.status = "背包已读取"
        if first or returned or trigger:
            review = b.current["warnings"] if returned else warnings
            self.alert(
                ("已结算，可以存仓" if returned else "已读包，可以进图") + (" · 需复核" if review else "")
            )
        self.view()

    def alert(self, text):
        send("notice", text=text)

    def tick(self):
        if self.settings["online"] and time.time() >= self.next_refresh:
            self.fetch()
        if self.tail:
            for area, seed in self.tail.read():
                self.area = area
                self.last = self.candidate = None
                self.book.area(area, seed, self.settings)
                self.view()
        if not self.win or self.calibrating:
            return
        hwnd = self.win.game()
        self.found = bool(hwnd)
        trigger, calibrate = self.win.poll_keys(self.settings["pad"] and self.settings["shortcut"])
        if not hwnd:
            if self.book.running:
                self.status = "等待游戏窗口置前"
            self.candidate = None
            return
        if calibrate:
            w, h, x, y = self.win._client(hwnd)
            self.calibrating = True
            send("calibrate", bounds=dict(width=w, height=h, x=x, y=y))
        elif self.book.running:
            self.capture(hwnd, trigger)


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    home = Path(sys.argv[1])
    home.mkdir(exist_ok=True, parents=True)
    q = SimpleQueue()

    def listen():
        for line in sys.stdin:
            obj = json.loads(line)
            q.put((obj["command"], obj.get("value")))
        q.put(("quit", None))

    service = Service(home, q)
    Thread(target=listen, daemon=True).start()
    while True:
        try:
            cmd, obj = q.get(timeout=0.04)
            if cmd == "quit":
                service.book.stop()
                return
            service.command(cmd, obj)
        except Empty:
            pass
        except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
            send("error", text=str(e))
        try:
            service.tick()
        except (ScreenShotError, OSError, ValueError, cv2.error) as e:
            service.status = f"读取失败 · {e}"
            time.sleep(0.3)
        if time.monotonic() >= service.next_send:
            if service.book.running and time.time() - service.book.data["savedAt"] >= 30:
                try:
                    service.book.save()
                except OSError as e:
                    send("error", text=f"保存失败 {e}")
            service.view()


if __name__ == "__main__":
    main()
