"""Offline regression coverage of the Windows client's accounting and capture decisions."""

from datetime import datetime
from queue import SimpleQueue
from types import SimpleNamespace

import numpy as np
import pytest
from synthetic_grids import CACHE, grid

from cnclient.__main__ import Service, validate
from cnclient.input import Hotkeys, Tail, calibrated, read_grid, visible
from cnclient.ledger import Ledger
from truediv.cn_prices import CST, ChinaPrices
from truediv.local_catalog import LocalCatalog
from truediv.vision import InventoryReader

COST = {"waystone": 4, "tablets": [[12, 6], [8, 4], [10, 5]]}
MAP = "MapIceCave"
HOME = "HideoutRemidusMonastery_"
LINE = b'2026/12/01 19:05:06 12345 abcd [INFO Client 7] Generating level 80 area "MapIceCave" with seed 123\r\n'


def test_incremental_log(tmp_path):
    path = tmp_path / "Client.txt"
    path.write_bytes(LINE)
    tail = Tail(path)
    assert not tail.read()
    with path.open("ab") as f:
        f.write(b"[INFO Client 7] @user: " + LINE + LINE[:-3])
    assert not tail.read()
    with path.open("ab") as f:
        f.write(LINE[-3:])
    assert tail.read() == [(MAP, 123)]
    assert not tail.read()
    path.write_bytes(LINE)
    assert tail.read() == [(MAP, 123)]
    path.rename(tmp_path / "Client.old")
    path.write_bytes(LINE)
    assert tail.read() == [(MAP, 123)]


def test_reentry_price_freeze_edit_and_archive(tmp_path):
    now = [100]
    book = Ledger(tmp_path / "current.json", lambda: now[0])
    book.start()
    book.snapshot({"chaos": 3}, [])
    book.area(MAP, 1, COST)
    book.area(MAP, 1, COST)
    book.area("Abyss_Depths", 2, COST)
    now[0] += 120
    book.area(HOME, 3, COST)
    book.snapshot({"chaos": 5, "divine": 1}, [])
    book.snapshot({}, [])
    now[0] += 30
    book.area(MAP, 1, COST)
    now[0] += 40
    book.area(HOME, 3, COST)
    book.snapshot({"chaos": 1}, [])
    assert book.current["entries"] == 2
    assert book.current["counts"] == {"chaos": 3, "divine": 1}
    assert book.view()["runs"][0]["net"] is None
    book.prices = ChinaPrices("S", datetime.now(CST), 100, {"chaos": 0.05, "divine": 1}, {})
    book.price(book.current)
    book.prices = ChinaPrices("S", datetime.now(CST), 200, {"chaos": 0.02}, {})
    book.price(book.current)
    (row,) = book.view()["runs"]
    assert row["cost"] == 10 and row["seconds"] == 160
    assert row["net"] == pytest.approx(1.05)
    book.stop()
    assert book.view()["elapsed"] == 190
    book.correct(0, {"divine": 1}, 5)
    assert Ledger(book.path).view()["runs"][0]["net"] == pytest.approx(0.95)
    book.new_session()
    assert len(list(tmp_path.glob("session-*.json"))) == 1
    assert not book.view()["runs"]


def test_missing_baseline_return_and_crash(tmp_path):
    book = Ledger(tmp_path / "current.json", lambda: 10)
    book.start()
    book.area(MAP, 1, COST)
    book.area(HOME, 2, COST)
    book.snapshot({"divine": 2}, [])
    assert not book.current["counts"] and book.current["warnings"]
    book.area(MAP, 3, COST)
    book.area(HOME, 2, COST)
    book.area(MAP, 4, COST)
    assert "未读取回城背包" in book.data["runs"][1]["warnings"]
    recovered = Ledger(book.path, lambda: 500)
    assert recovered.stage == "idle" and recovered.view()["elapsed"] == 0
    assert recovered.view()["runs"][-1]["warnings"]


def test_hotkeys():
    keys = Hotkeys()
    assert keys.update(2, True, False, False) == (False, False)
    assert not keys.update(2.1, True, False, False)[0]
    keys.update(2.2, False, False, False)
    assert keys.update(2.3, True, False, False)[0]
    assert keys.update(2.4, False, True, True) == (True, True)
    assert keys.update(2.5, False, True, True) == (False, False)
    keys.update(3, True, False, False, True)
    assert keys.update(4.3, True, False, False, True) == (False, True)
    assert keys.update(4.4, True, False, False, True) == (False, False)


def test_calibration_and_validation():
    assert calibrated(1920, 1080, [0.6, 0.5, 0.32, 0.24]).width == 614
    with pytest.raises(ValueError):
        calibrated(1920, 1080, [0.9, 0.3, 0.32, 0.24])
    with pytest.raises(ValueError):
        validate({**COST, "tablets": [[10, 0]] * 3})


def test_dim_grid_and_sparse_number(tmp_path):
    image, _ = grid(1, {(0, 0): ("divine", 16), (1, 2): ("exalted", 3)})
    assert visible(image, True)
    assert not visible(np.zeros_like(image), True)
    assert not visible(np.random.default_rng(4).integers(0, 255, image.shape, dtype=np.uint8), True)
    counts, warnings = read_grid(InventoryReader(LocalCatalog(CACHE)), image, manual=True)
    assert counts["exalted"] == 3
    assert counts.get("divine") == 16 or ("divine" not in counts and warnings)


def test_service_log_to_automatic_settlement(tmp_path, monkeypatch):
    monkeypatch.setattr("cnclient.__main__.Windows", lambda: None)
    path = tmp_path / "Client.txt"
    path.touch()
    service = Service(tmp_path, SimpleQueue())
    service.command("save", service.settings | COST | {"log": str(path)})
    service.command("calibrated", [0.6, 0.5, 0.32, 0.24])
    frame = grid(1, {(1, 2): ("exalted", 3)})[0]
    service.win = SimpleNamespace(
        pad=True, game=lambda: 1, poll_keys=lambda enabled: (False, False), sample=lambda hwnd, box: frame
    )
    service.command("start", None)

    def stable():
        for _ in range(2):
            service.next_read = 0
            service.tick()

    stable()
    assert service.book.stage == "ready"
    path.write_bytes(LINE)
    service.tick()
    assert service.book.stage == "map"
    frame = grid(1, {(1, 2): ("exalted", 5), (0, 0): ("divine", 1)})[0]
    with path.open("ab") as f:
        f.write(LINE.replace(MAP.encode(), HOME.encode()))
    stable()
    assert service.book.stage == "ready"
    assert service.book.current["counts"] == {"exalted": 2, "divine": 1}
    stable()
    assert service.book.current["counts"] == {"exalted": 2, "divine": 1}
    service.command("stop", None)
    service.command("prices", ChinaPrices("S", datetime.now(CST), 100, {"divine": 1, "exalted": 0.01}, {}))
    assert service.book.view()["runs"][0]["net"] == pytest.approx(0.92)


def test_manual_pad_start_return_and_fresh_baseline(tmp_path, monkeypatch):
    monkeypatch.setattr("cnclient.__main__.Windows", lambda: None)
    service = Service(tmp_path, SimpleQueue())
    service.command("calibrated", [0.6, 0.5, 0.32, 0.24])
    service.command("start", None)
    frame = grid(1, {(1, 2): ("exalted", 2)})[0]
    service.win = SimpleNamespace(pad=True, sample=lambda hwnd, box: frame)
    service.capture(1, False)
    assert service.book.stage == "base"
    for n in (3, 5):
        service.capture(1, True)
        assert service.book.stage == "map"
        frame = grid(1, {(1, 2): ("exalted", n)})[0]
        service.capture(1, True)
        assert service.book.stage == "ready"
    assert [row["counts"] for row in service.book.view()["runs"]] == [{"exalted": 1}, {"exalted": 2}]
