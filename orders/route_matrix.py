"""Controlled counterfactuals on the cached top-20. Never assumes unseen rivals are absent."""

from collections import Counter
from .route_guide import guide, hot, VERSION
from .level_book import REQUIRES
from .duplex import DuplexSession
from .engine import UNITS
from .round_coach import purchase_table
from .standard_port import wants_copy
from .tactic_jobs import gear, market, board
from .test_postgame07 import snapshot, piece
from .scene_audit import save


def scenarios():
    runs = []
    for rid in hot():
        if not rid.startswith("tftez:"):
            continue
        g = guide(rid, 8)
        lv = g["profile"]
        n = g["carries"][0]
        tags = Counter(t for u in g["units"] for t in UNITS[u]["traits"])
        active = {t: 3 for t in UNITS[n]["traits"] if tags[t] >= 3}
        enemy = dict(id="p1", health=60, age_ms=220, traits=active)
        second = dict(enemy, id="p2")
        cases = {
            "unknown": [],
            "one": [enemy],
            "overlap": [enemy, second],
            "duplicate": [enemy, enemy],
            "expired": [enemy, dict(second, age_ms=90001)],
            "out": [enemy, dict(second, health=0)],
            "minor": [enemy, dict(second, traits={t: 2 for t in active})],
        }
        roster = {
            f"r{1 + i // 7}c{1 + i % 7}": piece(unit, 2 if n == unit else 1)
            for i, unit in enumerate([n] + [x for x in g["units"] if x != n][: lv - 1])
        }
        base = dict(
            snapshot(),
            mode="normal",
            confirmed_route=rid,
            augments=[REQUIRES[rid]] if rid in REQUIRES else [],
            patch=VERSION,
            set=19,
            stage="3-3" if lv <= 7 else "5-1",
            roster=roster,
            loc={k: (1, 1) for k in roster},
            level=lv,
            shop=[n, "-", "-", "-", "-"],
            gold=56,
        )
        with DuplexSession() as d:
            for case, rivals in cases.items():
                s = dict(base, rivals=rivals)
                v = d.intent(s)
                m = v["macro"]
                row = purchase_table(s, [n])[n]
                expect = (
                    0 if not active or not rivals else 2 if case == "overlap" else 1
                )
                assert m["overlap"] == expect, (case, rid, m["overlap"], expect)
                if m["control"]["stop_chase"]:
                    assert row["priority"] == 0 and not wants_copy(s, n), (
                        case,
                        rid,
                        row,
                    )
                if case in ("unknown", "overlap"):
                    gear(s)
                    market(s)
                    board(s)
                runs.append(
                    dict(
                        id=rid,
                        route=g["name"],
                        name=n,
                        level=lv,
                        case=case,
                        overlap=m["overlap"],
                        stopped=m["control"]["stop_chase"],
                        goal=row["goal"],
                        buy=wants_copy(s, n),
                    )
                )
    return runs


if __name__ == "__main__":
    rows = scenarios()
    save("二十套阵容对照.json", rows)
    print(len(rows), Counter((r["case"], r["goal"]) for r in rows))
