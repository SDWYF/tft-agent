"""Different video timestamps from calibration. Same match, not a blind benchmark."""

import cv2
from .calibrate_fifth import XP, CARDS, HOLDERS
from .audit_fifth import OUT, video, take, save, read_json
from .shop_fallback import classify
from .board_vision import detect, layout
from .hud_2400 import read
from .game_gear import inventory
from .standard_port import match_receipt, compile_order


def run():
    cap = video()
    cv2.setNumThreads(2)
    xp_rows = []
    for t, lv, xp, den in XP:
        g = take(cap, t + 1.5)
        q = read(g)
        actual = [q["level"], q["xp"], q["xp_needed"]]
        xp_rows.append(
            dict(
                t=t + 1.5,
                expected=[lv, xp, den],
                read=actual,
                ok=actual == [lv, xp, den],
            )
        )
    cards = []
    for t, n in CARDS:
        f = take(cap, t + 1.25)
        guess = [classify(f, i) for i in range(1, 6)]
        cards.append(
            dict(
                t=t + 1.25,
                expected=n,
                recovered=guess,
                ok=guess[4] == n and n not in guess[:4],
            )
        )
    items = []
    equipment = read_json(OUT / "装备逐次复核.json")
    cases = {
        9: ("阿木木", ["巨人腰带"]),
        11: ("瑟提", ["巨人腰带"]),
        24: ("永恩", ["鬼索的狂暴之刃", "女神之泪"]),
        26: ("厄斐琉斯", ["无尽之刃", "鬼索的狂暴之刃", "负极斗篷"]),
        28: ("拉露恩", []),
    }
    for num, expected in HOLDERS.items():
        entry = equipment[num - 1]
        job = entry["job"]
        pos = job["pos"]
        owner, before = cases[num]
        a = dict(
            stage="5-1",
            items=entry["before"],
            roster={pos: dict(name=owner, stars=1, gear=before)},
        )
        j = compile_order("e " + job["item"] + " " + pos, a)
        checks = []
        for off in (1.05, 1.28):
            f = take(cap, entry["time"] + off)
            b = dict(stage=a["stage"], items=inventory(f), loc=detect(layout(f))[0])
            r = match_receipt(a, b, j, f)
            checks.append(bool(r and expected in r[1][pos]["gear"]))
        items.append(dict(number=num, name=expected, positive=checks, ok=all(checks)))
    from .fifth_features import anvils

    checks = []
    for t, expected in [
        (115, ["b2", "b3"]),
        (923, ["b2", "b3"]),
        (1608, ["b2", "b3", "b6"]),
        (1682, ["b6"]),
        (1737, []),
        (1860, []),
    ]:
        found = anvils(take(cap, t))
        checks.append(dict(t=t, expected=expected, read=found, ok=found == expected))
    cap.release()
    save(
        "赛后同局验证.json",
        dict(experience=xp_rows, unlocks=cards, holders=items, anvils=checks),
    )
    for k, v in (
        ("经验", xp_rows),
        ("商店", cards),
        ("装备", items),
        ("锻造器", checks),
    ):
        print(k, sum(r["ok"] for r in v), len(v), [r for r in v if not r["ok"]])


if __name__ == "__main__":
    run()
