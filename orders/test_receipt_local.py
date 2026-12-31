"""No game client, device, or controller. Re-run the closed match with -m orders.test_receipt_local."""

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from .recordings import open_recording
from .receipt_lane import MergeWatch


def piece(name="德莱文", stars=1, *gear):
    return dict(name=name, stars=stars, gear=list(gear))


def state():
    people = dict(b7=piece(), r4c6=piece("德莱文", 1, "死亡之刃"), b5=piece("雷克顿"))
    return dict(
        stage="5-1",
        phase="prepare",
        geometry_verified=True,
        own_board=True,
        normal_coordination=True,
        roster=people,
        loc={k: (1, 2) for k in people},
        roster_verified=False,
        free_seats=["b8", "b9"],
    )


def start(base, name="德莱文"):
    w = MergeWatch()
    w.arm(base, dict(kind="buy", name=name, slot=3), 1, ticket=204)
    return w


@patch("orders.receipt_lane.clear_seats", return_value=["b7"])
class LocalEvidence(TestCase):
    def test_transition_pair_only(self, _):
        for phase in ("unknown", "combat"):
            a = dict(state(), phase=phase, roster_verified=True)
            self.assertFalse(start(a, "崔斯特").pending)
            self.assertFalse(start(dict(a, roster_verified=False)).pending)
            w = start(a)
            b = dict(a, loc={"r4c6": (1, 2)})
            self.assertFalse(w.apply(b, 1, 1.1))
            self.assertFalse(w.apply(b, 1, 1.2))
            b["phase"] = "prepare"
            self.assertFalse(w.apply(b, 1, 1.3))
            self.assertEqual(w.apply(b, 1, 1.4)["removed"], "b7")

    def test_two_paid_pairs(self, clear):
        clear.return_value = ["b7", "b6"]
        a = state()
        a["roster"].update(b6=piece("卡莎"), r4c4=piece("卡莎"))
        a["loc"].update(b6=(1, 2), r4c4=(1, 2))
        w = start(a)
        w.arm(a, dict(kind="buy", name="卡莎"), 1.2, ticket=205)
        b = dict(a, loc={"r4c6": (1, 2), "r4c4": (1, 2)})
        self.assertFalse(w.apply(b, 1, 1.3))
        self.assertEqual(w.apply(b, 1, 1.4)["ticket"], 204)
        self.assertEqual(w.apply(b, 1, 1.4)["ticket"], 205)
        self.assertFalse(w.pending)
        self.assertEqual(b["absent_bench"], ["b5"])

    def test_local_merge(self, _):
        a = state()
        a["loc"].pop("b5")
        a.update(conflicts=["b5"], uncertain=["b5"])
        w = start(a)
        b = dict(a, loc={"r4c6": (1, 2)})
        w.intervene(dict(kind="roll"))
        self.assertIsNone(w.apply(b, 1, 1.1))
        self.assertEqual(
            w.apply(b, 1, 1.2),
            dict(name="德莱文", pos="r4c6", removed="b7", stars=2, ticket=204),
        )
        self.assertEqual(b["absent_bench"], ["b5"])
        self.assertEqual(b["roster"]["r4c6"], piece("德莱文", 2, "死亡之刃"))
        self.assertEqual(a["roster"]["r4c6"]["stars"], 1)
        self.assertFalse(w.apply(b, 1, 1.3))

    def test_no_proof(self, clear):
        for flags in (
            dict(stale=True),
            dict(conflicts=["r4c6"]),
            dict(uncertain=["b7"]),
            dict(phase="combat"),
            dict(anvil_slots=["b7"]),
            dict(geometry_verified=False),
            dict(selected=True),
            dict(own_board=False),
            dict(scout_rank=2),
            dict(user_takeover=True),
        ):
            a = state()
            w = start(a)
            b = dict(a, loc={"r4c6": (1, 2)}, **flags)
            self.assertFalse(any(w.apply(b, 1, t) for t in (1.1, 1.2, 1.3)), flags)
        clear.return_value = []
        a = state()
        w = start(a)
        b = dict(a, loc={"r4c6": (1, 2)})
        self.assertFalse(any(w.apply(b, 1, t) for t in (1.1, 1.2, 1.3)))

    def test_merge_guards(self, _):
        for mode in (
            "chain",
            "gear",
            "missing",
            "unknown",
            "uncertain",
            "source",
            "star",
        ):
            a = state()
            if mode == "chain":
                a["roster"].update(b1=piece("德莱文", 2), b2=piece("德莱文", 2))
            if mode == "gear":
                a["roster"]["b7"]["gear"] = ["死亡之刃"]
            if mode == "missing":
                a["loc"].pop("b7")
            if mode == "unknown":
                a["roster"]["b7"]["confirmed"] = False
            if mode == "uncertain":
                a["roster"]["r4c6"]["uncertain"] = True
            w = start(a)
            if mode == "source":
                a["roster"]["b7"] = piece("卡莎")
            if mode == "star":
                a["roster"]["r4c6"]["stars"] = 2
            self.assertFalse(
                any(w.apply(dict(a, loc={"r4c6": (1, 2)}), 1, t) for t in (1.1, 1.2)),
                mode,
            )

    def test_ambiguous_arrival(self, _):
        a = state()
        w = start(a, "崔斯特")
        for t, loc in [
            (1.1, {"b8": (1, 2), "b9": (1, 2)}),
            (1.2, {"b8": (1, 2)}),
            (1.3, {"b8": (1, 2)}),
        ]:
            self.assertFalse(w.apply(dict(a, loc=loc), 1, t))
        for seats in (["b8", "b9"], ["b2"], [], ["b7"]):
            a = state()
            w = start(a, "崔斯特")
            b = dict(a, loc={k: (1, 2) for k in seats})
            self.assertFalse(any(w.apply(b, 1, t) for t in (1.1, 1.2)))
        for flags in (
            dict(anvil_slots=["b8"]),
            dict(drops=[1]),
            dict(conflicts=["b8"]),
            dict(uncertain=["b8"]),
        ):
            a = state()
            w = start(a, "崔斯特")
            b = dict(a, loc={"b8": (1, 2)}, **flags)
            self.assertFalse(any(w.apply(b, 1, t) for t in (1.1, 1.2)))

    def test_interrupted(self, _):
        for name, job in (
            ("德莱文", dict(kind="move", src="b7")),
            ("德莱文", dict(kind="buy", name="德莱文")),
            ("崔斯特", dict(kind="buy", name="卡莎")),
            ("崔斯特", dict(kind="loot")),
        ):
            w = start(state(), name)
            self.assertTrue(w.pending)
            w.intervene(job)
            self.assertFalse(w.pending)

    def test_arrival_not_global(self, _):
        a = state()
        w = start(a, "崔斯特")
        b = dict(a, loc={"b7": (1, 2), "r4c6": (1, 2), "b8": (1, 2)})
        self.assertFalse(w.apply(b, 1, 1.1))
        self.assertFalse(w.apply(b, 1, 1.1))
        self.assertEqual(w.apply(b, 1, 1.21)["cell"], "b8")
        self.assertEqual(b["roster"]["b8"], piece("崔斯特"))
        self.assertEqual(b["absent_bench"], ["b5"])

    def test_two_bench_and_time(self, _):
        a = state()
        a["roster"]["b1"] = piece()
        del a["roster"]["r4c6"]
        a["loc"] = {k: (1, 2) for k in a["roster"]}
        b = dict(a, loc={"b1": (1, 2)})
        w = start(a)
        self.assertFalse(w.apply(b, 1, 1.1))
        self.assertFalse(w.apply(b, 1, 1.9))
        self.assertEqual(w.apply(b, 1, 2.1)["pos"], "b1")
        for t in (0.9, 7.2):
            w = start(a)
            self.assertFalse(w.apply(a, 1, t))
            self.assertFalse(w.pending)


def replay(run="normal10"):
    import re
    import cv2
    from .session_paths import session_path
    from .board_vision import detect, layout
    from .combat_window import clear_seats
    from .engine import UNITS

    d = session_path(run)

    def read(p):
        return json.loads(p.read_text(encoding="utf-8"))

    game = read(d / "game.json")
    assert game["closed"] and read(d / "one_game.json")["closed"]
    accepted, paid = {}, []
    with (d / "device.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            n = entry.get("ticket")
            if run == "normal09" and n != 266:
                continue
            if entry["event"] == "accepted":
                accepted[n] = entry
            if entry["event"] == "confirmed" and entry.get("why") == "paid_only":
                src = accepted[n]
                paid.append(
                    dict(
                        id=n,
                        t=src["at"] - game["start"],
                        job=src["job"],
                        verified=src.get("verified"),
                        elapsed=entry["at"] - src["at"],
                    )
                )
    windows = {a["id"]: [] for a in paid}
    with (d / "events.jsonl").open("rb") as handle:
        for line in handle:
            t = round(
                int(re.search(rb'"token":\s*"?(\d+)', line)[1]) / 1000 - game["start"],
                3,
            )
            for act in paid:
                if act["t"] - 0.5 < t < act["t"] + 4:
                    windows[act["id"]].append((t, json.loads(line.decode("utf-8"))))
    cap = open_recording(d / "game.mkv")

    def shot(t):
        target = round(t * game["fps"])
        if target < cap.get(1) or target - cap.get(1) > 90:
            cap.set(1, target)
        while cap.get(1) < target:
            assert cap.grab()
        ok, f = cap.read()
        assert ok and abs(cap.get(0) / 1000 - t) < 0.05
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)

    report = []
    for a in paid:
        n = a["id"]
        rows = windows[n]
        at = a["t"] + a["elapsed"]
        t, e = max((t, e) for t, e in rows if t <= a["t"])
        row = dict(
            ticket=n,
            name=a["job"]["name"],
            base=t,
            phase=e["phase"],
            paid_at=round(at, 3),
            samples=[],
        )
        report.append(row)
        f = shot(t)
        loc = detect(layout(f))[0]
        base = dict(
            phase=e["phase"],
            stage=e["obs"]["stage"],
            normal_coordination=True,
            geometry_verified=True,
            own_board=True,
            roster=e["roster"],
            roster_verified=a["verified"],
            loc=loc,
            free_seats=clear_seats(f),
        )
        w = MergeWatch()
        w.arm(base, a["job"], at, ticket=n)
        row["result"] = "证据不足，未记账" if not w.pending else "未等到稳定落点"
        for tt, ee in rows:
            if not w.pending or tt < at:
                continue
            o = ee["obs"]
            if o.get("input_pending"):
                row["result"] = "下一动作已开始，结束本段回放"
                break
            if n in (204, 266):
                slot = a["job"]["slot"] - 1
                row["gold"] = [e["obs"]["g"], o["g"]]
                row["shop"] = [e["obs"]["shop"][slot], o["shop"][slot]]
                assert (
                    e["obs"]["shop"][slot] == a["job"]["name"]
                    and o["shop"][slot] == "-"
                )
                assert e["obs"]["g"] - o["g"] == UNITS[a["job"]["name"]]["cost"]
            f = shot(tt)
            live = detect(layout(f))[0]
            s = dict(
                base, phase=ee["phase"], stage=o["stage"], loc=live, roster=ee["roster"]
            )
            done = w.apply(s, f, tt)
            row["samples"].append(
                dict(
                    t=tt,
                    phase=ee["phase"],
                    missing=sorted(set(e["roster"]) - set(live)),
                    extra=sorted(set(live) - set(e["roster"])),
                    clear=clear_seats(f),
                )
            )
            if done:
                row.update(result=done, remaining=s["absent_bench"])
                break
    cap.release()
    case = next(r for r in report if r["ticket"] in (204, 266))
    if run == "normal09":
        assert case["result"]["removed"] == "b2" and case["result"]["pos"] == "r1c3"
    else:
        assert (
            case["result"]["removed"] == "b7"
            and case["result"]["pos"] == "r4c6"
            and case["remaining"] == ["b5"]
        )
    out = Path(__file__).resolve().parents[1] / "outputs" / "第九局协同修复" / "落位"
    out.mkdir(exist_ok=True, parents=True)
    (
        out / ("原录像回放.json" if run == "normal10" else "第八局过渡期回放.json")
    ).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for row in report:
        print(row["ticket"], row["result"], len(row["samples"]))
    print(case)


if __name__ == "__main__":
    replay()
    replay("normal09")
