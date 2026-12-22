"""Foreground-only Windows input sampling. No injected input, hooks or screen files."""

import ctypes
from pathlib import Path
import re
import time

import cv2
import numpy as np

from truediv.contracts import GridRect
from truediv.layout import _visible_dividers, grid_rect_for, inventory_is_open
from truediv.windows_capture import WindowsInventory

AREA = re.compile(
    rb'^(?:[\d/: \w]+ )?\[\w+ Client \d+\] (?:\[SCENE\] )?Generating level \d+ area "([A-Za-z0-9_./-]{1,150})" with seed (\d{1,20})\s*$'
)


class Tail:
    def __init__(self, path):
        self.path = Path(path)
        self.pos = self.path.stat().st_size
        self.inode = self.path.stat().st_ino
        self.buf = b""

    def read(self):
        st = self.path.stat()
        if self.pos > st.st_size or self.inode != st.st_ino:
            self.inode, self.pos, self.buf = st.st_ino, 0, b""
        if self.pos == st.st_size:
            return []
        with self.path.open("rb") as f:
            f.seek(self.pos)
            data = self.buf + f.read(512 * 1024)
            self.pos = f.tell()
        *lines, last = data.split(b"\n")
        self.buf = last[-1024:]
        out = []
        for line in lines:
            if b"] Generating level " in line or b"] [SCENE] Generating level " in line:
                match = AREA.search(line)
                if match:
                    out.append((match[1].decode(), int(match[2])))
        return out


def calibrated(width, height, box):
    if not box:
        return grid_rect_for(width, height)
    x, y, w, h = [round(v * size) for v, size in zip(box, [width, height, width, height], strict=True)]
    if min(x, y) < 0 or x + w > width + 1 or y + h > height + 1 or h < 125 or not 2.12 <= w / h <= 2.7:
        raise ValueError("区域比例不符，请重新框选完整 12×5 格背包")
    return GridRect(x, y, min(width - x, w), min(height - y, h))


class Hotkeys:
    def __init__(self):
        self.last = 0.0
        self.down = False
        self.f8 = self.f9 = False
        self.chord = None
        self.fired = False

    def update(self, now, r3, f8, f9, both=False):
        if not both:
            self.chord, self.fired = None, False
        elif self.chord is None:
            self.chord = now
        hold = both and not self.fired and now - self.chord >= 1.2
        if hold:
            self.fired = True
        double = False
        if r3 and not self.down and not both:
            double = 0.06 < now - self.last < 0.52 and self.last > 0
            self.last = 0.0 if double else now
        result = (double or (f8 and not self.f8), hold or (f9 and not self.f9))
        self.down, self.f8, self.f9 = r3, f8, f9
        return result


class Windows(WindowsInventory):
    def __init__(self):
        super().__init__()
        self.keys = Hotkeys()
        self.pad = False
        self.xinput = None
        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                self.xinput = ctypes.WinDLL(name).XInputGetState
                break
            except OSError:
                pass

    def poll_keys(self, enabled):
        self.pad = r3 = both = False
        if self.xinput and enabled:
            for n in range(4):
                buf = ctypes.create_string_buffer(16)
                if self.xinput(n, buf) == 0:
                    self.pad = True
                    r3 |= bool(buf.raw[4] & 128)
                    both |= (buf.raw[4] & 192) == 192
        return self.keys.update(
            time.monotonic(),
            r3,
            bool(self.api.GetAsyncKeyState(119) & 32768),
            bool(self.api.GetAsyncKeyState(120) & 32768),
            both,
        )

    def game(self):
        hwnd = self.api.GetForegroundWindow()
        if not hwnd:
            return None
        title = ctypes.create_unicode_buffer(256)
        self.api.GetWindowTextW(hwnd, title, 256)
        text = title.value.strip().lower()
        if not text.startswith(("path of exile 2", "流放之路", "流亡黯道")):
            return None
        if any(s in text for s in ("chrome", "edge", "firefox", "浏览器")):
            return None
        exe = self.foreground_exe()
        if exe and not exe.lower().startswith(("pathofexile", "poe2", "path of exile", "流放之路")):
            return None
        return hwnd

    def sample(self, hwnd, box):
        w, h, x, y = self._client(hwnd)
        rect = calibrated(w, h, box)
        if self.api.GetForegroundWindow() != hwnd:
            return None
        raw = self.screen.grab(dict(top=y + rect.top, left=x + rect.left, width=rect.width, height=rect.height))
        return np.ascontiguousarray(np.asarray(raw)[:, :, :3])


def visible(frame, custom):
    if inventory_is_open(frame):
        return True
    if not custom:
        return False
    # On a precisely calibrated crop require nearly every divider in both axes
    # for the dim hand-held layout. A single highlighted row is insufficient.
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.int16)
    return _visible_dividers(gray, 12, 2, 3, 5, 0.60) >= 10 and _visible_dividers(gray.T, 5, 2, 3, 5, 0.60) == 4


def read_grid(reader, frame, manual=False):
    if not manual and not inventory_is_open(frame):
        return None
    h, w = frame.shape[:2]
    if not 2.36 <= w / h <= 2.44:
        frame = cv2.resize(frame, (630, 262), interpolation=cv2.INTER_AREA)
        h, w = frame.shape[:2]
    snap = reader.read(frame, GridRect(0, 0, w, h))
    counts, uncertain = {}, []
    for it in snap.items:
        x, y = round(it.col * w / 12), round(it.row * h / 5)
        ink = frame[y : y + round(h * 20 / 262), x : x + round(w * 38 / 630)]
        suspect = it.quantity == 1 and (ink.min(axis=2) >= 240).mean() >= 24 / 760
        if not it.item_id or not it.quantity or suspect:
            uncertain.append(f"{it.row + 1}行{it.col + 1}列")
        else:
            counts[it.item_id] = counts.get(it.item_id, 0) + it.quantity
    if len(uncertain) > 40 and not counts:
        return None
    flags = [f"{len(uncertain)} 格未计入（{'、'.join(uncertain[:3])}）"] if uncertain else []
    return counts, flags
