"""Closed ordinary match review. No desktop, system input, queue or live recording."""

from collections import Counter
import json
from unittest.mock import Mock
import cv2
from .recordings import open_recording
from . import duel_review as review
from .session_paths import session_path
from .trace_game_input import attribute
from .match_rules import refresh, rules, opening, charges, release
from .anvil_lane import Anvils, visible, cards
from .tactic_jobs import gear, board
from .standard_port import StandardPort, valid
from .board_vision import detect, layout
from .gear_steward import HolderMonitor
from .route_guide import guide
from .avatar_lane import scan, AvatarLane
from .game_gear import inventory
from .engine import CELLS, BENCH

D = session_path("normal09")
OUT = review.BASE.parent / "outputs" / "普通匹配第八局"
WORK = review.BASE / "review09"


def run():
    info = review.read(D / "game.json")
    assert info["closed"] and review.read(D / "one_game.json")["closed"]
    OUT.mkdir(exist_ok=True, parents=True)
    WORK.mkdir(exist_ok=True, parents=True)
    review.OUT = OUT
    review.WORK = WORK
    audit = review.audit("normal09", 0)
    frames = review.read(WORK / "normal09_frames.json")
    inputs = attribute(D)
    stages = {k: f["first"] for k, f in audit["stages"].items()}
    for row in inputs["unassigned"]:
        row["stage"] = max((t, k) for k, t in stages.items() if t <= row["t"])[1]
        row["video"] = f"{int(row['t'] // 60):02d}:{row['t'] % 60:05.2f}"
    review.write(OUT / "人工候选操作.json", inputs)
    cap = open_recording(D / "game.mkv")

    def shot(t):
        cap.set(0, t * 1000)
        ok, f = cap.read()
        if not ok:
            raise ValueError(t)
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)

    plans = [json.loads(q) for q in (D / "strategy_plan.jsonl").open(encoding="utf8")]

    def state(stage):
        z = [
            r
            for r in plans
            if r["stage"] == stage and r["facts"]["level"] and r["facts"]["health"]
        ][-1]["facts"]
        roster = {
            k: dict(name=n, stars=u, gear=i) for k, (n, u, i) in z["holders"].items()
        }
        return dict(
            z,
            phase="prepare",
            stage=stage,
            roster=roster,
            loc={k: (1, 1) for k in roster},
            seconds_left=12,
        )

    def normal(s):
        g = guide("tftez:431014", s["level"])
        s.update(
            mode="normal",
            set=19,
            normal_coordination=True,
            own_board=True,
            geometry_verified=True,
            lineup_focus=list(g["items"]),
            guide_units=g["units"],
            guide_carries=g["carries"],
            guide_keep=g["keep"],
            guide_positions=g["positions"],
            item_goals=g["items"],
            roster_verified=True,
            field_verified=True,
            plan=dict(core=list(g["items"]), target_level=8),
            pts=1.0,
            shop=s.get("shop") or ["-"] * 5,
        )
        s["augment_rules"] = rules(s)
        return s

    result = {}
    early = []
    for t in (32.3, 38, 43, 49, 55, 60.5, 62, 68, 74, 79, 86, 92, 99):
        f = shot(t)
        loc = detect(layout(f))[0]
        lv = 2 if t < 66 else 3
        stage = "1-3" if lv == 2 else "1-4"
        show = opening(f, stage, lv, loc)
        view = scan(
            f, dict(mode="normal", phase="unknown", loc=loc, off=[], choice=False), 100
        )
        early.append(
            dict(
                t=t,
                stage=stage,
                capacity=show,
                avatar=view["avatar"],
                orbs=view["drops"],
            )
        )
    lane = AvatarLane()
    route = []
    for t in (60.5, 60.7, 60.9):
        f = shot(t)
        loc = detect(layout(f))[0]
        view = scan(
            f, dict(mode="normal", phase="unknown", loc=loc, off=[], choice=False), 100
        )
        lane_s = dict(
            view,
            stage="1-3",
            phase="unknown",
            own_board=True,
            geometry_verified=True,
            health=100,
            mode="normal",
            normal_coordination=True,
            drops_verified=True,
            loc=loc,
        )
        j = lane.observe(lane_s, t)
        if j:
            route.append(j)
            lane.issued(lane_s, j["point"], t)
    result["early"] = early
    result["early_route"] = route
    source = normal(state("2-7"))
    before = release(source, [])
    formation = board(source)["position"]
    result["2-7"] = dict(
        bench={k: v["name"] for k, v in source["roster"].items() if k in BENCH},
        gold=source["gold"],
        first=formation,
        sale_before=before,
    )
    if formation.get("promote"):
        for step in (formation, formation["promote"]):
            source["roster"][step["dst"]] = source["roster"].pop(step["src"])
        source["loc"] = {k: (1, 1) for k in source["roster"]}
        result["2-7"]["sale_after"] = release(source, [])
        result["2-7"]["position_after"] = board(source).get("position")
    source = normal(state("5-2"))
    sale = release(source, [])
    result["withdraw"] = dict(offer=sale, valid=bool(sale and valid(sale, source)))
    roll = []
    for r in audit["steps"]:
        if r["k"] == "roll":
            t = r["first"]
            price = [refresh(shot(t - d)) for d in (0.26, 0.13)]
            roll.append(
                dict(
                    id=r["ticket"], stage=r["stage"], t=t, old=r["reason"], price=price
                )
            )
    result["roll"] = roll
    report = []
    for stage, t, u in (
        ("4-1", 1031, 1059.12),
        ("4-1", 1057.1, 1064.2),
        ("5-1", 1496.6, 1502.56),
        ("6-1", 1879.6, 1882.75),
    ):
        f = shot(t)
        slots = visible(f)
        s = normal(state(stage))
        s.update(stage=stage, anvil_slots=slots)
        a = Anvils()
        a.sent(s, dict(open_anvil=True), u - 0.5)
        for dt in (0, 0.1):
            a.observe(s, shot(u + dt), u + dt)
        offer = a.offer(s)
        report.append(
            dict(
                stage=stage,
                slots=slots,
                t=t,
                card_time=u,
                choices=cards(shot(u)),
                proposal=offer,
            )
        )
    result["anvil"] = report
    rows = []
    for t in (1484, 1793):
        q = min(frames, key=lambda x: abs(x["t"] - t))
        s = normal(
            dict(
                q,
                seconds_left=q["seconds"],
                active_augments=["战时补给：反曲之弓", "物尽其用+", "投资++"],
            )
        )
        h = HolderMonitor()
        for dt in (-0.34, 0):
            f = shot(t + dt)
            loc = detect(layout(f))[0]
            s.update(
                pts=t + dt,
                loc=loc,
                roster_verified=set(loc) == set(s["roster"]),
                items=inventory(f),
                field_verified=set(s["roster"]) <= set(loc),
                board_complete=set(loc) & set(CELLS) == set(s["roster"]) & set(CELLS),
            )
            s["conflicts"] = h.observe(s, f, loc, (t + dt) * 1000, True)
        s["remover_charges"] = charges(f, s["items"])
        p = StandardPort(Mock())
        p.stable = 3
        p.enabled = {"equip"}
        try:
            view = gear(s)
            act = p.select(s, view)[0]
            rows.append(
                dict(
                    t=t,
                    phase=s["phase"],
                    tray=s["items"],
                    extra_or_missing=sorted(set(loc) ^ set(s["roster"])),
                    equipment_patch=s.get("holder_updates"),
                    conflicts=s["conflicts"],
                    donors=s.get("verified_donors"),
                    candidates=[r["name"] for r in view["allocations"]],
                    decision=act[0] if act else None,
                )
            )
        finally:
            p.close()
    result["gear"] = rows
    cap.release()
    review.write(OUT / "关键回合重算.json", result)
    print(
        "replay",
        len(route),
        [(r["stage"], r["slots"], (r["proposal"] or {}).get("item")) for r in report],
        rows,
    )
    print(result["2-7"], result["withdraw"])
    print(Counter(tuple(r["price"]) for r in roll))


if __name__ == "__main__":
    cv2.setNumThreads(2)
    run()
