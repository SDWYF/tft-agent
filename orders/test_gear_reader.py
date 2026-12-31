"""Focused offline checks. No training from the evaluation input."""

import json
import unittest
from importlib.util import find_spec

HAS_VISION = bool(find_spec("cv2") and find_spec("numpy"))
if HAS_VISION:
    from collections import Counter

    import cv2
    import numpy as np

    from vision.frames import DIR, ROOT, SOURCES, get, img, save

    from .board_vision import detect
    from .gear_reader import BADGES, WORN, GearReader, score


@unittest.skipUnless(HAS_VISION, "requires OpenCV and NumPy")
class GearTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all((DIR / "sources" / (SOURCES[c] + ".mp4")).is_file() for c in "ABCE"):
            raise unittest.SkipTest("local VOD files not installed")
        cls.reader = GearReader()

    def read(self, c, t):
        f = next(get(c, [t]))[2]
        r = self.reader.read(f)
        self.assertEqual(json.loads(json.dumps(r, ensure_ascii=False))["pieces"], r["pieces"])
        return r

    def test_no_blank_auto_inventory(self):
        f = np.zeros((480, 852, 3), np.uint8)
        a = self.reader.read(f)
        self.assertIsNone(a["items"])
        self.assertFalse(a["pieces"])
        with self.assertRaises(ValueError):
            self.reader.read(f[::2])

    def test_tray_progress(self):
        for t, expected in [
            (2133.4, []),
            (2137, ["锁子甲"]),
            (2141, ["锁子甲", "装备拆卸器"]),
            (2182.7, ["锁子甲", "装备拆卸器", "拳套"]),
            (2329.6, ["锁子甲", "装备拆卸器", "拳套", "暴风大剑"]),
        ]:
            with self.subTest(t=t):
                self.assertEqual(self.read("B", t)["items"], expected)

    def test_silver_badge_follows_piece(self):
        for t, k in [(2308.5, "r4c6"), (2329.6, "r4c7"), (2331, "r4c1")]:
            p = self.read("B", t)["pieces"][k]
            self.assertEqual((p["stars"], p["gear"]), (2, []))

    def test_gold_promotion(self):
        self.assertEqual(self.read("A", 3085)["pieces"]["r4c2"]["stars"], 3)
        self.assertEqual(self.read("A", 3186)["pieces"]["r4c2"]["stars"], 3)
        self.assertEqual(self.read("A", 1881)["pieces"]["r4c1"]["stars"], 2)

    def test_held_and_unheld(self):
        a = self.read("E", 1600)
        self.assertEqual(a["pieces"]["r2c7"]["gear"], ["金币收集者"])
        self.assertEqual(a["items"], ["装备拆卸器", "负极斗篷", "暴风大剑", "反曲之弓", "锁子甲"])
        b = self.read("B", 2571)
        self.assertEqual(b["pieces"]["r3c2"]["gear"], ["无尽之刃"])
        self.assertEqual(b["pieces"]["r1c4"]["gear_status"], "occupied")
        self.assertIsNone(b["pieces"]["r1c4"]["gear"])

    def test_unarmed_stable(self):
        for c, t in [("E", 1114.65), ("B", 2141), ("B", 2182.7), ("C", 878)]:
            p = self.read(c, t)["pieces"]
            self.assertTrue(p and all((r["stars"], r["gear"]) == (1, []) for r in p.values()))

    def test_worn_occlusion_is_not_empty(self):
        f = next(get("E", [1600]))[2]
        x, y = detect(f)[0]["r2c7"]
        f[y + 4 : y + 18, x - 20 : x + 16] = 0
        p = self.reader.read(f)["pieces"].get("r2c7", {})
        self.assertIsNone(p.get("gear"))

    def test_star_occlusion_is_not_one(self):
        f = next(get("A", [3186]))[2]
        x, y = detect(f)[0]["r4c2"]
        f[y - 8 : y + 9, x - 28 : x - 13] = 0
        p = self.reader.read(f)["pieces"].get("r4c2", {})
        self.assertIsNone(p.get("stars"))

    def test_masked_tray_remains_unknown(self):
        f = next(get("B", [2140]))[2]
        f[118:134, 6:22] = 0
        self.assertIsNone(self.reader.read(f)["items"])

    def test_remove_part_c_templates(self):
        probe = restricted(GearReader())
        self.assertEqual(len(probe.badges), len(BADGES) - 2)
        f = next(get("C", [1776]))[2]
        a = probe.read(f)["pieces"]
        self.assertEqual(a["r4c7"]["stars"], 2)
        self.assertNotEqual(a["r4c7"]["gear"], [])


# 1/2 = visually empty; A/B = equipped one/two stars. Selection avoids occluded icons.
PROBES = {
    14: ("12 13 14 15 41 43 46 47", "21BB12BB"),
    110: ("12 13 14 15 31 41 43 46", "21BB112B"),
    316: ("12 13 14 15 41 43 45 47", "22BB12BB"),
    1776: ("12 13 15 16 46 47", "11A1BB"),
    1984: ("12 13 14 15 42 43 44 46", "112A1111"),
    2415: ("12 13 14 15 35 41 45 47", "11BBA1BB"),
}


def restricted(g):
    g.badges = [a for a, (q, *_) in zip(g.badges, BADGES) if q != "p3474"]
    g.worn = [a for i, a in enumerate(g.worn) if i >= len(WORN) or WORN[i][0] != "p3474"]
    return g


def variations(f):
    yield "native", f
    yield "jpeg75", cv2.imdecode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 75])[1], 1)
    yield "shift", cv2.warpAffine(f, np.float32([[1, 0, 1], [0, 1, -1]]), (852, 480))
    yield "dark", cv2.convertScaleAbs(f, alpha=0.88)


def stress_test():
    g = restricted(GearReader())
    results = []
    details = []
    counts = {}
    for t, _, f in get("C", list(PROBES)):
        ks, marks = PROBES[t]
        for mode, v in variations(f):
            a = g.read(v)["pieces"]
            c = counts.setdefault(mode, Counter())
            for cell, mark in zip(ks.split(), marks, strict=True):
                k = "r" + cell[0] + "c" + cell[1]
                truth = 1 if mark in "1A" else 2
                has = mark in "AB"
                obs = a.get(k, {})
                s = obs.get("stars")
                ge = obs.get("gear")
                status = obs.get("gear_status", "unknown")
                c["all"] += 1
                c["star_ok" if s == truth else "star_unknown" if s is None else "star_error"] += 1
                if has:
                    c["equipped"] += 1
                    c[
                        "occupied"
                        if status == "occupied"
                        else "false_empty"
                        if ge == []
                        else "held_unknown"
                    ] += 1
                else:
                    c["empty"] += 1
                    c[
                        "clear"
                        if ge == []
                        else "false_occupied"
                        if status == "occupied"
                        else "empty_unknown"
                    ] += 1
                if (
                    s != truth
                    and s is not None
                    or (has and ge == [])
                    or (not has and status == "occupied")
                    or ge
                ):
                    results.append((t, mode, k, mark, s, ge, status))
                details.append(
                    dict(
                        time=t,
                        mode=mode,
                        cell=k,
                        expected_stars=truth,
                        expected_equipped=has,
                        pred=obs,
                    )
                )
    assert not results, results
    return dict(counts=counts, records=details)


def verify_masks():
    reader = restricted(GearReader())
    trials = []
    for t, _, f in get("C", list(PROBES)):
        loc, _ = detect(f)
        for part in ("star", "gear"):
            v = f.copy()
            cells = []
            for coord in PROBES[t][0].split():
                k = "r" + coord[0] + "c" + coord[1]
                x, y = loc[k]
                cells.append(k)
                if part == "star":
                    v[y - 6 : y + 8, x - 28 : x - 13] = 0
                else:
                    v[y + 5 : y + 15, x - 19 : x - 7] = 0
            prediction = reader.read(v)["pieces"]
            field = "stars" if part == "star" else "gear"
            wrong = [k for k in cells if prediction.get(k, {}).get(field) is not None]
            assert not wrong, wrong
            trials.append(
                dict(
                    t=t,
                    field=field,
                    masked=len(cells),
                    remaining=len(set(cells) & set(prediction)),
                    unexpected=wrong,
                )
            )
    return trials


def gold_test(g, dest):
    records = []
    ref = next(get("A", [2954.5]))[2]
    img(dest / "三星面板.png", ref[85:199, 742:852])
    img(dest / "三星对手徽标.png", ref[110:187, 419:500])
    for t, pts, f in get("A", [3085, 3100, 3179, 3186, 3194]):
        if t == 3186:
            img(dest / "三星己方徽标.png", f[230:307, 275:356])
        for mode, p in variations(f):
            pred = g.read(p)["pieces"].get("r4c2", {})
            assert pred.get("stars") == 3 and pred.get("gear") != []
            records.append(dict(t=t, pts=pts, mode=mode, pred=pred))
    return records


def hd_frames(code, times):
    from vision.hd_frames import capture
    cap = capture(code)
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, f = cap.read()
            if not ok or f.shape != (1080, 1920, 3):
                raise RuntimeError(t)
            pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if abs(t - pts) > 0.09:
                raise RuntimeError("时间偏差过大")
            yield t, pts, f
    finally:
        cap.release()


def make_hd_proof(dest):
    records = []
    for t, pts, f in hd_frames("E", [1226.16, 1228, 1600, 1605]):
        p = dict(t=t, pts=pts, code="E")
        if t == 1226.16:
            rect = [675, 560, 1256, 758]
            name = "收集者提示框.png"
            tip = f[584:641, 700:756].copy()
        elif t == 1228:
            rect = [5, 255, 55, 523]
            name = "收集者道具栏.png"
            ref = f[480:518, 11:49].copy()
            compare = f[476:522, 6:56]
            p["score"] = round(
                max(
                    score(compare, cv2.resize(tip, (n, n), interpolation=cv2.INTER_AREA))
                    for n in range(32, 40)
                ),
                4,
            )
        else:
            rect = [1230, 357, 1430, 566]
            name = f"收集者归属{t}.png"
            q = f[421:465, 1270:1346]
            p["score"], p["size"] = max(
                (round(score(q, cv2.resize(ref, (n, n), interpolation=cv2.INTER_AREA)), 4), n)
                for n in range(18, 30)
            )
            assert p["score"] > 0.80
        x, y, u, v = rect
        img(dest / name, f[y:v, x:u])
        records.append(dict(**p, rect=rect, file=name))
    for t, pts, f in hd_frames("B", [2182.7, 2329.6, 2330, 2330.25, 2331, 2332]):
        x, y = (1399, 731) if t < 2200 else (1370, 597) if t <= 2330.25 else (567, 597)
        rect = [x - 99, y - 35, x + 155, y + 105]
        a, b, u, v = rect
        name = f"卡特琳娜{t}.png"
        img(dest / name, f[b:v, a:u])
        records.append(dict(t=t, pts=pts, code="B", rect=rect, file=name))
    return records


def evaluate():
    dest = ROOT / "outputs" / "第五轮" / "星装"
    dest.mkdir(exist_ok=True, parents=True)
    reader = GearReader()
    samples = []
    for c, times in [
        (
            "B",
            [
                2133.4,
                2137,
                2137.5,
                2138,
                2141,
                2145,
                2182.7,
                2308.5,
                2309,
                2309.5,
                2310.1,
                2311,
                2312,
                2314,
                2329.6,
                2330,
                2331,
                2332,
                2569,
                2571,
                2573,
            ],
        ),
        ("A", [1875, 1878, 1881, 1884]),
        (
            "E",
            [
                1114.65,
                1115.49,
                1115.89,
                1116.49,
                1117.86,
                1118.8,
                1119.9,
                1121.03,
                1122.5,
                1125.5,
                1598,
                1600,
                1602,
                1604,
                1605,
                1606,
            ],
        ),
        ("C", [869, 878]),
    ]:
        for t, pts, f in get(c, times):
            obs = reader.read(f)
            samples.append(dict(part=c, t=t, pts=pts, **obs))
    save(dest / "星装逐格.json", samples)
    checks = stress_test()
    checks["masks"] = verify_masks()
    checks["gold"] = gold_test(reader, dest)
    checks["hd"] = make_hd_proof(dest)
    save(dest / "扰动与高清复核.json", checks)
    print(
        "samples",
        len(samples),
        "stress",
        checks["counts"],
        "masks",
        sum(r["masked"] for r in checks["masks"]),
        "gold",
        len(checks["gold"]),
        "hd",
        [(d["file"], d.get("score")) for d in checks["hd"][:4]],
    )


if __name__ == "__main__":
    evaluate()
