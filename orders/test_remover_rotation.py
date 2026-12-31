"""Offline regression. python -m orders.test_remover_rotation also replays closed recordings."""

import json
from pathlib import Path
from unittest import TestCase
import numpy as np
import cv2
from .recordings import open_recording
from .gear_rotation import _rank, _value, _candidates, GOLD, SINGLE
from .local_relay import rotation
from .match_rules import charges, _charge_digits
from .route_guide import guide
from .tactic_jobs import gear

TRAIN = [
    ("E", 300),
    ("C", 380),
    ("normal09", 960),
    ("normal09", 1140),
    ("normal09", 240),
    ("normal09", 660),
    ("normal06", 1260),
    ("normal10", 1200),
    ("normal10", 1500),
    ("normal10", 1860),
]
CHECK = [
    ("E", 260, 360),
    ("C", 300, 360),
    ("normal09", 940, 1020),
    ("normal09", 1080, 1320),
    ("normal07", 420, 540),
    ("normal10", 190, 370),
    ("normal07", 1740, 1860),
    ("normal10", 1130, 1380),
    ("normal10", 1587, 1800),
    ("normal10", 1890, 1910),
]


def unit(name, stars, *items):
    return dict(name=name, stars=stars, gear=list(items))


def state():
    g = guide("tftez:431022", 8)
    return dict(
        stage="5-3",
        round="5-3",
        mode="normal",
        normal_coordination=True,
        phase="prepare",
        level=8,
        own_board=True,
        set=19,
        roster_verified=True,
        field_verified=True,
        geometry_verified=True,
        tray_visible=True,
        seconds_left=15,
        items=[SINGLE],
        remover_charges=9,
        item_goals=g["items"],
        guide_carries=g["carries"],
        lineup_focus=list(g["items"]),
        roster=dict(
            r4c4=unit("卡莎", 1, "海妖之怒", "鬼索的狂暴之刃"), r4c2=unit("薇恩", 2)
        ),
    )


def transfer(s, p):
    s["roster"][p["steps"][0]["pos"]]["gear"] = []
    for step in p["steps"][1:]:
        s["roster"][step["pos"]]["gear"].append(step["item"])


class CountAndGear(TestCase):
    def test_empty_gold_and_unclear(self):
        f = np.zeros((1152, 2048, 3), np.uint8)
        self.assertEqual(charges(f, [SINGLE]), -1)
        self.assertEqual(charges(f, [GOLD]), None)
        self.assertEqual(charges(f, []), 0)
        self.assertEqual(charges(f[:550], [SINGLE]), -1)
        self.assertEqual(charges(f, ["拳套", SINGLE]), -1)
        for digit, d in enumerate(_charge_digits(), 1):
            f[283:297, 15:34] = d
            self.assertEqual(charges(f, [SINGLE]), digit)
            f[341:355, 15:34] = d
            self.assertEqual(charges(f, ["拳套", SINGLE]), digit)

    def test_carry_pair_and_no_reverse(self):
        s = state()
        s["roster"]["b3"] = unit("卡莎", 1)
        p = rotation(s)
        self.assertEqual([x["name"] for x in p["steps"]], ["卡莎", "薇恩", "薇恩"])
        transfer(s, p)
        self.assertFalse(rotation(s))
        s["roster"]["r4c4"]["stars"] = 2
        del s["roster"]["b3"]
        self.assertFalse(rotation(s))

    def test_caution(self):
        for n in (-1, 0, 1):
            self.assertFalse(rotation(dict(state(), remover_charges=n)))
        s = state()
        s["roster"]["r4c2"]["stars"] = 1
        self.assertFalse(rotation(s))
        for flag in ("temporary", "protected", "gear_locked"):
            s = state()
            s["roster"]["r4c4"][flag] = True
            self.assertFalse(rotation(s))
        s = state()
        s["roster"]["r4c2"]["gear"] = ["无尽之刃", "巨人杀手", "最后的轻语"]
        self.assertFalse(rotation(s))

    def test_other_composition(self):
        s = state()
        s.update(
            item_goals={},
            guide_carries=[],
            lineup_focus=[],
            roster=dict(
                b4=unit("纳尔", 1, "无尽之刃", "鬼索的狂暴之刃"), r4c3=unit("金克丝", 2)
            ),
        )
        for count in (-1, 1, 7):
            self.assertEqual(
                rotation(dict(s, remover_charges=count))["steps"][1]["name"], "金克丝"
            )
        transfer(s, rotation(s))
        self.assertFalse(rotation(s))


def replay():
    from .session_paths import session_path
    from vision.frames import get

    out = Path(__file__).resolve().parents[1] / "outputs" / "第九局协同修复" / "装备"
    out.mkdir(exist_ok=True, parents=True)

    def sample(tag, t):
        if tag in ("E", "C"):
            _, _, f = next(get(tag, [t]))
        else:
            d = session_path(tag)
            assert json.loads((d / "game.json").read_text(encoding="utf-8"))["closed"]
            cap = open_recording(d / "game.mkv")
            cap.set(0, t * 1000)
            ok, f = cap.read()
            assert ok and abs(cap.get(0) / 1000 - t) < 0.08
            cap.release()
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)

    samples = []
    sheet = []
    for label, (tag, *times) in enumerate(CHECK, 1):
        row = []
        for t in times:
            f = sample(tag, t)
            read = charges(f, [SINGLE])
            samples.append(dict(run=tag, t=t, label=label, read=read))
            tile = cv2.resize(
                f[276:321, 7:58], (102, 90), interpolation=cv2.INTER_NEAREST
            )
            tile = cv2.copyMakeBorder(tile, 21, 0, 0, 0, cv2.BORDER_CONSTANT)
            cv2.putText(
                tile,
                f"{tag.replace('normal','N')} {t}={read}",
                (2, 15),
                0,
                0.42,
                (255, 255, 255),
            )
            row.append(tile)
        sheet.append(np.hstack(row))
    cv2.imencode(".png", np.vstack([np.hstack(sheet[:5]), np.hstack(sheet[5:])]))[
        1
    ].tofile(str(out / "留出帧.png"))
    d = session_path("normal10")
    st = json.loads((d / "game.json").read_text(encoding="utf-8"))["start"]
    with (d / "events.jsonl").open("rb") as handle:
        for line in handle:
            if str(int(st + 1587)).encode() not in line:
                continue
            e = json.loads(line.decode("utf-8"))
            t = int(e["token"]) / 1000 - st
            if abs(t - 1587) < 0.07:
                break
    assert abs(t - 1587) < 0.07
    o = e["obs"]
    s = dict(
        state(),
        roster=e["roster"],
        items=o["gear"],
        lineup_focus=o["lineup"]["focus"],
        seconds_left=o["seconds_left"],
        health=o["health"],
        phase=e["phase"],
    )
    s["remover_charges"] = charges(sample("normal10", 1587), s["items"])
    from .round_coach import carry_bonus

    snap = dict(
        pieces=s["roster"],
        items=s["items"],
        normal_extra=("黎明圣盾", "纳沃利烁刃", "虚空之杖", "三相之力", "中娅悖论"),
        goal=dict(carries=s["lineup_focus"], gear=s["item_goals"]),
    )
    rows = _rank(snap)
    for k, v in carry_bonus(s, s["roster"]).items():
        rows[k]["strength"] += v
    ranking = {
        k: dict(
            name=rows[k]["name"],
            score=[_value(snap, rows, k, g) for g in s["roster"]["r4c4"]["gear"]],
        )
        for k in ("r4c4", "r4c2")
    }
    plans = sorted(_candidates(snap, rows), key=lambda c: c[0], reverse=True)
    p = gear(s)["allocations"][0]
    assert [x["name"] for x in p["steps"]] == ["卡莎", "薇恩", "薇恩"]
    assert s["remover_charges"] == 9 and not rotation(dict(s, remover_charges=1))
    transfer(s, p)
    s["remover_charges"] -= 1
    assert not rotation(s)
    result = dict(
        templates=TRAIN,
        samples=samples,
        log_time=round(t, 3),
        ranking=ranking,
        moves=plans,
        chosen=p,
        repeat=False,
    )
    (out / "回放.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(len(samples), [x for x in samples if x["label"] != x["read"]])
    print(t, ranking, plans, p["steps"])
    assert all(x["label"] == x["read"] for x in samples)


if __name__ == "__main__":
    replay()
