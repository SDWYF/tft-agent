"""Closed video checks. Location coverage is not collection success."""

from collections import Counter
from unittest.mock import patch
import cv2
import numpy as np
from .recordings import open_recording
from .duel_review import OUT, WORK, read, write, session_path
from .avatar_lane import player
from .match_hud import read_round
from .hud_2400 import _level
from .local_relay import rotation
from .round_coach import purchase_table, trade_plan
from .route_guide import guide, hot, book
from .standard_port import lifted
from .board_vision import layout, detect
from .engine import UNITS


def sample(v, t, cut):
    v.set(0, (t + cut) * 1000)
    ok, f = v.read()
    if not ok:
        raise ValueError(t)
    return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)


def compare(run, cut):
    v = open_recording(session_path(run) / "game.mkv")
    data = read(OUT / (run + "_对照.json"))
    rows = read(WORK / (run + "_pickup.json"))
    stats = Counter()
    native = cv2.inRange

    def old(hsv, lo, hi):
        return (
            native(hsv, lo, hi) if lo[0] == 137 else np.zeros(hsv.shape[:2], np.uint8)
        )

    for r in rows[::4]:
        if not r["hp"]:
            continue
        f = sample(v, r["t"], cut)
        with patch.object(cv2, "inRange", old):
            before = player(f, r["hp"])
        after = player(f, r["hp"])
        stats["frames"] += 1
        stats["purple"] += int(before is not None)
        stats["combined"] += int(after is not None)
        stats["changed_anchor"] += int(before is not None and after != before)
    if run == "normal08":
        for row in data["steps"]:
            if row["reason"] != "选取待核":
                continue
            t = row["first"]
            src = row["job"]["src"]
            before = sample(v, t - 0.12, cut)
            after = [sample(v, t + dt, cut) for dt in (0.25, 0.33)]
            loc = detect(layout(before))[0]
            for k, xy in loc.items():
                success = all(lifted(before, f, k, xy) for f in after)
                stats["targets" if k == src else "controls"] += 1
                stats["lifted" if k == src else "wrong"] += int(success)
        for i, dt in zip(range(2, 6), [26.33, 20.33, 20.33, 9.33]):
            k = str(i) + "-4"
            stats["draft_stage_confirmed"] += int(
                read_round(sample(v, data["stages"][k]["first"] + dt, cut)) == k
            )
        for t in (1900, 1910, 1930, 1940, 1950):
            stats["lv10"] += int(_level(sample(v, t, cut)) == 10)
    v.release()
    return stats


def replay(run):
    frames = read(WORK / (run + "_frames.json"))
    count = Counter()
    probes = []
    for f in frames:
        s = dict(
            f,
            mode="normal",
            normal_coordination=True,
            lineup_focus=f.get("focus", []),
            set="S19",
            own_board=True,
            geometry_verified=True,
            seconds_left=f["seconds"],
        )
        if not all(
            p.get("name") in UNITS and p.get("stars") in (1, 2, 3)
            for p in s["roster"].values()
        ):
            continue
        if s["phase"] == "combat" and s["ops"].get("buy"):
            count["shop_visible"] += 1
            if (
                s["seconds"]
                and s["seconds"] > 4
                and len(s["shop"]) == 5
                and all(n in UNITS or n == "-" for n in s["shop"])
            ):
                count["shop_known"] += 1
                # Upper bound: free slot, reserve and third stable read cannot be recovered from compact logs.
                s.update(
                    free_seats=["simulated"],
                    ops=dict(s["ops"], roll=True),
                    macro_control=dict(paid=True),
                )
                j = trade_plan(s, purchase_table(s, []), 0, {"buy", "roll"})
                if j:
                    count["conditional_" + j["kind"]] += 1
        if s["phase"] != "prepare" or not s["health"]:
            continue
        r = rotation(s)
        if r and (not probes or probes[-1]["stage"] != s["stage"]):
            probes.append(dict(t=s["t"], stage=s["stage"], steps=r["steps"]))
    return dict(combat=count, first_transfer_suggestions=probes)


def guide_check():
    from .duplex import DuplexSession
    from .meta_rank import shortlist
    from .round_coach import publish
    from .standard_port import StandardPort
    from unittest.mock import Mock

    class Port:
        wanted = []
        floor = 0

    frames = read(WORK / "normal08_frames.json")
    rows = []
    with DuplexSession() as d:
        for tag in ("4-1", "4-5", "4-7", "5-1", "5-6"):
            possible = [
                r
                for r in frames
                if r["stage"] == tag
                and r["phase"] == "prepare"
                and r["health"]
                and r["gold"]
                and r["level"]
            ]
            a = possible[len(possible) // 3]
            s = dict(
                a,
                mode="normal",
                normal_coordination=True,
                set=19,
                own_board=True,
                roster_verified=True,
                geometry_verified=True,
                seconds_left=a["seconds"],
                field_verified=True,
                tray_visible=True,
            )
            rows.append(dict(stage=tag, t=a["t"], top=shortlist(s).get("popular", [])))
            if tag == "5-6":
                # Final two from the recording. Explicit guide and stable roster are controlled assumptions.
                s.update(
                    confirmed_route="tftez:431007",
                    alive_count=2,
                    pts=0.0,
                    loc={k: (0, 0) for k in s["roster"]},
                )
                v = d.intent(s)
                publish(
                    Port(),
                    s,
                    v,
                    OUT,
                    lambda path, p: write(OUT / ("模拟锁阵_" + path.name), p),
                )
                p = StandardPort(Mock())
                try:
                    p.stable = 3
                    p.enabled = {"buy", "sell", "roll"}
                    proposal = p.select(s, {})[0]
                finally:
                    p.close()
                rows[-1]["assumptions"] = [
                    "主控锁定迅击鼓手凯尔",
                    "决赛两家",
                    "名单与格位稳定",
                    "无额外金币保底",
                ]
                rows[-1]["control"] = s.get("macro_control")
                rows[-1]["job"] = proposal[0] if proposal else None
    write(OUT / "候选与决赛模拟.json", rows)


def report():
    cv2.setNumThreads(2)
    for name, cut in (("normal07", 154), ("normal08", 90)):
        result = dict(vision=compare(name, cut), planning=replay(name))
        write(OUT / (name + "_复测.json"), result)
        print(name, result["vision"], result["planning"]["combat"])
    guide_check()
    rows = book()[0]
    guides = [guide(k, 8) for k in hot() if k.startswith("tftez:")]
    write(OUT / "热门二十套与攻略.json", guides)
    write(OUT / "凯尔锁阵下发样例.json", guide("tftez:431007", 8))
    print(len(rows), len(guides))


if __name__ == "__main__":
    report()
