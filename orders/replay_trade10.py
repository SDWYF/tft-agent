"""Replay closed normal10 decisions with the ordinary selector and a disconnected device."""

from collections import Counter
from pathlib import Path
from unittest.mock import Mock
import cv2
from .recordings import open_recording
from .verify_trade10 import verify_frame
import json
from .standard_port import StandardPort, clock
from .market_lane import snapshot
from .route_guide import guide
from .session_paths import session_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/第九局协同修复"
D = session_path("normal10")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def replay():
    game = read(D / "game.json")
    assert game["closed"] and read(D / "one_game.json")["closed"]
    start = game["start"]
    device = Mock()
    p = StandardPort(device)
    p.enabled = {"buy", "want", "roll", "sell"}
    p.stable = 3
    # Use only directives already issued by each observation time.
    with (D / "director.jsonl").open(encoding="utf-8") as stream:
        commands = [json.loads(line) for line in stream if line.strip()]
    commands.sort(key=lambda c: c["at"])
    wanted, floor = [], 0
    cv2.setNumThreads(1)
    cap = open_recording(
        D / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2]
    )
    entries = []
    cases = {}
    counters = Counter()
    prev = None
    try:
        with (D / "events.jsonl").open(encoding="utf-8") as f:
            for line in f:
                e = json.loads(line)
                o = e["obs"]
                t = round(int(e["token"]) / 1000 - start, 3)
                stage = o.get("stage")
                if prev:
                    prev["dt"] = round(min(0.5, max(0, t - prev["t"])), 3)
                    prev = None
                if t > 1774:
                    break
                if not stage or not (stage.startswith("4-") or stage in ("5-1", "5-6")):
                    continue
                tr = e.get("decision_trace") or {}
                m = (tr.get("parts") or {}).get("market") or {}
                b = m.get("book") or {}
                ec = b.get("economy") or {}
                shop = o.get("shop") or []
                ops = o.get("channels") or {}
                key = None
                if (
                    stage.startswith("4-")
                    and e["phase"] == "combat"
                    and ops.get("roll")
                    and ec.get("decision") == "roll"
                ):
                    key = "combat"
                elif (
                    stage == "4-3"
                    and e["phase"] == "prepare"
                    and ec.get("decision") == "roll"
                ):
                    key = "prepare"
                elif (
                    "崔斯特" in shop
                    and stage in ("5-1", "5-6")
                    and e["phase"] == "prepare"
                ):
                    key = "twisted"
                if not key:
                    continue
                while commands and commands[0]["at"] <= start + t:
                    c = commands.pop(0)
                    floor = c.get("floor", floor)
                    if "want" in c:
                        wanted = c["want"].split()
                p.wanted, p.floor, p.route_key = list(wanted), floor, tr.get("guide")
                g = guide("tftez:431022", o["lv"])
                # ops.roll implies at least one visually confirmed free slot in combat.
                # No slot identifier is inferred for a buy, sale or placement.
                s = dict(
                    mode="normal",
                    normal_coordination=True,
                    set=19,
                    stage=stage,
                    phase=e["phase"],
                    gold=o["g"],
                    health=o.get("health"),
                    level=o["lv"],
                    seconds_left=o.get("seconds_left"),
                    shop=shop,
                    roster=e["roster"],
                    roster_verified=False,
                    field_verified=False,
                    loc={},
                    pts=t,
                    own_board=True,
                    geometry_verified=True,
                    ops=ops,
                    items=o.get("gear") or [],
                    bench_clear_slots=o.get("bench_clear_slots"),
                    free_seats=["confirmed"] if ops.get("roll") else [],
                    route_id=tr.get("guide"),
                    guide_units=g["units"],
                    guide_keep=g["keep"],
                    guide_carries=g["carries"],
                    guide_chase=g["chase"],
                    lineup_focus=(o.get("lineup") or {}).get("focus", []),
                    macro_control=tr.get("macro"),
                    plan=dict(core=list(g["items"]), target_level=7),
                )
                view = dict(market_frame=snapshot(s, b), hold=o.get("hold"), queue=[])
                p.jobs.clear()
                if key == "twisted":
                    p.jobs.append("d")
                    p.expect = stage
                    p.expiry = clock() + 1
                pick, n = p.select(s, view)
                result = (pick or [{}])[0]
                row = dict(
                    t=t,
                    stage=stage,
                    key=key,
                    kind=result.get("kind"),
                    name=result.get("name"),
                    cause=p.market_decision.get("block"),
                    skips=p.market_decision.get("skips"),
                    old=tr.get("selected"),
                    budget=ec.get("roll_budget"),
                    floor=floor,
                    wanted=wanted,
                    gold=o["g"],
                    pending=o.get("input_pending"),
                    dt=0,
                )
                if result.get("kind") in ("roll", "buy") and not row["pending"]:
                    row["guard"] = verify_frame(
                        cap, t, p, s, view, key == "twisted", OUT
                    )
                counters[(key, row["kind"], row["name"], row["cause"])] += 1
                entries.append(row)
                prev = row
                if key == "twisted" and row["name"] == "崔斯特" and "TF" not in cases:
                    cases["TF"] = row
        assert all(x["kind"] != "roll" for x in entries if x["key"] == "twisted")
        OUT.mkdir(exist_ok=True, parents=True)
        (OUT / "逐帧商店复测.json").write_text(
            json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        for key in ("prepare", "combat", "twisted"):
            r = [x for x in entries if x["key"] == key]
            print(
                key,
                len(r),
                Counter((x["kind"], x["name"]) for x in r),
                Counter(x.get("guard") for x in r),
                round(sum(x["dt"] for x in r if x["kind"] == "roll"), 2),
            )
        print(counters.most_common(10), cases)
    finally:
        p.close()
        cap.release()


if __name__ == "__main__":
    replay()
