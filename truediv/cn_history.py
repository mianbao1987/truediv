"""Read closed sessions from a local TrueDiv database without migrating it or using its prices."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3


def _slug(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


def load_session(path: Path, session_id: int | None, strategy: dict) -> dict:
    """Reprice a complete session with one CN strategy. Each runs row already combines reentries."""
    if "maps" in strategy or "seconds" in strategy:
        raise ValueError("历史结算只需要 season 和 costs，地图与时长从数据库读取")
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        session = db.execute(
            """SELECT id, started_at, ended_at FROM sessions WHERE ended_at IS NOT NULL
               AND (? IS NULL OR id = ?) ORDER BY id DESC LIMIT 1""",
            (session_id, session_id),
        ).fetchone()
        if session is None:
            raise ValueError("没有找到已结束的场次")
        duration = datetime.fromisoformat(session["ended_at"]) - datetime.fromisoformat(session["started_at"])
        runs = db.execute(
            """SELECT area, entries, map_seconds, loot_json, excluded_json, league, ended_at,
                      missing_segments, stale_entries_json, tooltip_partial_segments, estimated_counts
               FROM runs WHERE session_id = ? ORDER BY started_at""",
            (session["id"],),
        )
        maps = []
        for r in runs:
            if not r["league"] or _slug(r["league"]) != _slug(strategy["season"]):
                raise ValueError("历史地图的赛季未记录或与所选赛季不同")
            if (
                not r["ended_at"]
                or r["missing_segments"]
                or json.loads(r["stale_entries_json"]) != []
                or r["tooltip_partial_segments"]
                or r["estimated_counts"]
            ):
                raise ValueError(f"{r['area']} 缺少可靠背包记录，请先在 TrueDiv 中复核")
            excluded = json.loads(r["excluded_json"])
            loot = json.loads(r["loot_json"])
            if not isinstance(excluded, list) or not isinstance(loot, dict):
                raise ValueError("无法解析历史掉落")
            counts = {key: quantity for key, (quantity, _) in loot.items() if key not in excluded}
            maps.append(
                {
                    "name": r["area"],
                    "seconds": r["map_seconds"],
                    "entries": r["entries"],
                    "trips": [{"before": {}, "after": counts}],
                }
            )
    return {**strategy, "session_id": session["id"], "seconds": duration.total_seconds(), "maps": maps}
