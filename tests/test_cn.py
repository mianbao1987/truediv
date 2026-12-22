"""Synthetic data only. The production endpoints are never contacted."""

from datetime import datetime
import json

from PIL import Image
import pytest

from synthetic_grids import CACHE, grid
from truediv import cn, cn_prices
from truediv.local_catalog import LocalCatalog


def row(name, a, b, unit="e"):
    return dict(
        engname=name,
        currency_unit=unit,
        error=False,
        latest_buy1=a,
        latest_sell1=b,
        latest_datetime="2026-05-01 08:00:00",
    )


def sample():
    return dict(
        source=cn_prices.SOURCE,
        season="test",
        version=2,
        as_of="2026-05-01T09:00:00+08:00",
        summary=[
            dict(
                items=[
                    row("Divine Orb", 210, 190),
                    row("Chaos Orb", 10, 12),
                    row("Breach Splinter", 0.01, 0.012, "d"),
                ]
            )
        ],
    )


IDS = {"Divine Orb": "divine", "Chaos Orb": "chaos", "Breach Splinter": "breach-splinter"}


@pytest.fixture
def inv(tmp_path):
    return cn.Inventories(tmp_path, LocalCatalog(CACHE), cn_prices.parse_prices(sample(), IDS))


@pytest.mark.parametrize(
    "bad",
    [
        {"error": True},
        {"latest_sell1": 0},
        {"latest_buy1": True},
        {"latest_buy1": float("inf")},
        {"latest_datetime": "2026-05-01 09:01:00"},
        {"latest_datetime": "2026-05-01 02:59:59"},
        {"latest_datetime": ""},
        {"currency_unit": "c"},
        {"latest_buy1": 80},
    ],
)
def test_suspect_quote_remains_unpriced(bad):
    data = sample()
    data["summary"][0]["items"][1].update(bad)
    prices = cn_prices.parse_prices(data, IDS)
    assert "chaos" not in prices.units
    assert prices.units["breach-splinter"] == pytest.approx(0.011)
    assert prices.units["exalted"] == 0.005


def test_duplicate_and_missing_rate():
    data = sample()
    rows = data["summary"][0]["items"]
    rows.append(rows[1])
    assert "chaos" not in cn_prices.parse_prices(data, IDS).units
    rows.append(rows[0])
    with pytest.raises(ValueError, match="汇率"):
        cn_prices.parse_prices(data, IDS)


def test_refresh_and_bad_response_preserves_previous_file(tmp_path, monkeypatch):
    monkeypatch.delenv("TRUEDIV_PRICE_FEED_URL", raising=False)
    path = tmp_path / "cn.json"
    data = sample()["summary"]
    for item in data[0]["items"]:
        item["latest_datetime"] = datetime.now(cn_prices.CST).strftime("%Y-%m-%d %H:%M:%S")
    monkeypatch.setattr(cn_prices.feed_http, "get_json", lambda *a: ({"poe2": ["test"]}, None))

    def summary(url, limit, **kwargs):
        assert url == "https://poecurrency.top/api/summary?version=2"
        return json.dumps(data).encode(), None

    monkeypatch.setattr(cn_prices.feed_http, "get_bytes", summary)
    assert cn_prices.refresh(path, IDS).rate == 200
    saved = path.read_bytes()
    data.clear()
    with pytest.raises(ValueError):
        cn_prices.refresh(path, IDS)
    assert path.read_bytes() == saved


def session():
    return {
        "season": "test",
        "seconds": 600,
        "costs": [
            {"kind": "manual", "label": "地图", "price": 4, "unit": "ex"},
            {"kind": "tablet", "label": "黄板", "price": 30, "unit": "ex", "quantity": 2, "uses": 5},
        ],
        "maps": [
            {
                "seconds": 240,
                "trips": [
                    {"before": {"exalted": 5}, "after": {"exalted": 7, "chaos": 2}},
                    {"before": {}, "after": {"chaos": 1, "unknown": 2}},
                ],
            },
            {
                "seconds": 240,
                "costs": [],
                "trips": [{"before": {"chaos": 2}, "after": {"breach-splinter": 10}}],
            },
        ],
    }


def test_session_accounts_for_reentry_cost_once_and_leaves_unknowns_visible(inv):
    data = cn.report(session(), inv)
    assert data["待估ID"] == ["unknown"]
    assert data["逐图"][0]["通货"][-1]["估值D"] is None
    assert data["逐图"][0]["通货"][1]["新增"] == 3
    assert data["已估D"] == pytest.approx(35 / 200 + 0.11)
    assert data["总成本D"] == 0.08
    assert data["整场已估净时薪D"] == 1.23
    assert data["图内已估净时薪D"] == 1.5375


@pytest.mark.parametrize(
    "change",
    [
        {"season": "other"},
        {"seconds": 400},
        {"seconds": True},
        {"maps": []},
        {"costs": None},
        {"costs": [{"kind": "manual", "label": "地图", "price": 1}]},
    ],
)
def test_invalid_session(inv, change):
    with pytest.raises(ValueError):
        cn.report(session() | change, inv)


def test_real_reader_on_synthetic_stacks_and_uncertain_count(inv, tmp_path):
    def write(n):
        img, _ = grid(545, {(0, 2): ("breach-splinter", n), (0, 3): ("breach-splinter", 3)})
        Image.fromarray(img[:, :, ::-1]).save(tmp_path / "背包.png")

    write(12)
    assert inv.read("背包.png")["breach-splinter"].quantity == 15
    write(16)
    with pytest.raises(ValueError, match="复核"):
        inv.read("背包.png")
    with pytest.raises(ValueError):
        inv.read("../outside.png")


def test_cli_report_is_offline(tmp_path, monkeypatch, capsys):
    def offline(*args, **kwargs):
        pytest.fail("report attempted network access")

    monkeypatch.setattr(cn_prices.feed_http, "urlopen", offline)
    for name, obj in [("prices", sample()), ("session", session())]:
        (tmp_path / name).write_text(json.dumps(obj), encoding="utf-8")
    cn.main(["report", str(tmp_path / "prices"), str(tmp_path / "session")])
    assert json.loads(capsys.readouterr().out)["总成本D"] == 0.08


def test_history_closed_session_replaces_international_prices_and_keeps_db_unchanged(tmp_path, inv):
    from contextlib import closing
    import sqlite3
    from truediv import db_schema

    path = tmp_path / "历史.db"
    with closing(sqlite3.connect(path)) as db:
        db_schema.migrate(db)
        db.execute(
            "INSERT INTO sessions (id, name, started_at, ended_at) VALUES (1, 'a', ?, ?)",
            ("2026-05-01T00:00:00+08:00", "2026-05-01T00:10:00+08:00"),
        )
        db.execute(
            """INSERT INTO runs
                   (started_at, ended_at, seed, area, entries, deaths, map_seconds, loot_divine, loot_json,
                    missing_segments, excluded_json, session_id, league)
                   VALUES ('start','end',1,'A',2,0,480,999,?,0,?,1,'Test')""",
            (json.dumps({"exalted": [20, 999], "divine": [50, 1]}), '["divine"]'),
        )
        db.commit()
    before = path.read_bytes()
    strategy = {"season": "test", "costs": session()["costs"]}
    data = cn.report(cn.load_session(path, None, strategy), inv)
    assert data["逐图"][0]["进入次数"] == 2
    assert data["整场已估净时薪D"] == pytest.approx((20 - 16) / 200 * 6)
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="场次"):
        cn.load_session(path, 9, strategy)
    with pytest.raises(ValueError, match="赛季"):
        cn.load_session(path, 1, strategy | {"season": "other"})
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE runs SET missing_segments=1")
        db.commit()
    with pytest.raises(ValueError, match="复核"):
        cn.load_session(path, 1, strategy)


def test_refresh_refuses_to_replace_session_file(tmp_path, monkeypatch):
    monkeypatch.delenv("TRUEDIV_PRICE_FEED_URL", raising=False)
    monkeypatch.setattr(cn_prices.feed_http, "urlopen", lambda *a, **kw: pytest.fail("unexpected network"))
    path = tmp_path / "session.json"
    path.write_text(json.dumps(session()), encoding="utf-8")
    with pytest.raises(ValueError, match="目标已存在"):
        cn_prices.refresh(path, IDS)
    assert json.loads(path.read_bytes()) == session()


def test_offline_mode_does_not_refresh(tmp_path, monkeypatch):
    monkeypatch.setattr(cn_prices.feed_http, "urlopen", lambda *a, **kw: pytest.fail("unexpected network"))
    monkeypatch.setenv("TRUEDIV_PRICE_FEED_URL", "off")
    with pytest.raises(ValueError, match="离线"):
        cn_prices.refresh(tmp_path / "test.json", IDS)
