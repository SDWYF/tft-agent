"""Experimental per-game appearance memory. No action path or file persistence for the bank."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from heapq import merge

import cv2
import numpy as np

from .board_vision import detect, purchase_delta, texture
from .engine import BENCH, number, shop_ok


def patch(f, xy, margin=0):
    return tuple(cv2.GaussianBlur(a, (7, 7), 0.9) for a in texture(f, *xy, margin))


def similarity(window, ref):
    chan = [cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED) for a, b in zip(window, ref, strict=True)]
    return float((0.5 * (chan[0] + chan[1])).max())


def torso(window, ref):
    # On the bench, the summoning glow and terrain dominate the outer edges.
    # Use a smaller central detail as additional evidence for later queries.
    chan = [
        cv2.matchTemplate(a, b[5:-5, 5:-5], cv2.TM_CCOEFF_NORMED)
        for a, b in zip(window, ref, strict=True)
    ]
    return float((0.5 * (chan[0] + chan[1])).max())


@dataclass
class Seen:
    t: float
    # A recognized shop/gold pair and the set of visible cells; no downstream names.
    data: dict
    loc: dict
    frame: np.ndarray

    def signature(self):
        return (self.data["gold"], tuple(self.data["shop"]), frozenset(self.loc))


class GameMemory:
    """Use one instance per match, reset before a new game. Input is an owned-board
    prepare frame, gold and shop from a separate reader. Query never changes the bank.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.bank = []
        self.events = []
        self.last = -1
        self._break()

    def _break(self):
        self.before = None
        self.group = []
        self.stage = None

    def observe(self, frame, t, *, round_id, phase, gold, shop, own_board=False):
        if (
            isinstance(t, bool)
            or not isinstance(t, (float, int))
            or not math.isfinite(t)
            or t <= self.last
        ):
            raise ValueError("时间戳应递增")
        if (
            not isinstance(frame, np.ndarray)
            or frame.shape != (480, 852, 3)
            or frame.dtype != np.uint8
        ):
            raise ValueError("要求 852×480 BGR 画面")
        if (
            self.stage != round_id
            or t - self.last > 0.22
            or own_board is not True
            or not round_id
            or phase != "prepare"
        ):
            self._break()
        self.last = t
        if own_board is not True or not round_id or phase != "prepare":
            return None
        self.stage = round_id
        loc, off = detect(frame)
        if off or not number(gold) or not shop_ok(shop) or not loc:
            self.group = []
            return None
        now = Seen(t, dict(gold=gold, shop=shop.copy()), loc, frame.copy())
        if self.group and self.group[-1].signature() != now.signature():
            self.group = []
        self.group.append(now)
        self.group = self.group[-3:]
        if len(self.group) < 3 or now.t - self.group[0].t < 0.06:
            return None
        old = self.before
        if not old or old.signature() == now.signature() or now.t - old.t > 0.65:
            self.before = now
            return None
        bought = purchase_delta(old.data, now.data)
        added = set(now.loc) - old.loc.keys()
        if not bought or len(bought) != 1 or len(added) != 1 or (old.loc.keys() - now.loc.keys()):
            self.before = now
            return None
        key = next(iter(added))
        if key not in BENCH:
            self.before = now
            return None
        # Reappearing old bars, pop-ups and a simultaneous swap are ambiguous.
        x, y = now.loc[key]
        vacant = old.frame[308:353, x - 18 : x + 19]
        g = cv2.cvtColor(vacant, cv2.COLOR_BGR2GRAY)
        if g.std() < 2 or (g < 40).mean() > 0.45 or cv2.Laplacian(g, cv2.CV_16S).std() > 46:
            return None
        poses = [patch(o.frame, o.loc[key]) for o in self.group]
        stable = min(similarity(patch(now.frame, now.loc[key], 4), a) for a in poses)
        if stable < 0.64 or any(
            abs(o.loc[key][0] - x) > 3 or abs(o.loc[key][1] - y) > 3 for o in self.group
        ):
            return None
        neighbours = {k: patch(old.frame, p) for k, p in old.loc.items()}
        keep = min(similarity(patch(now.frame, now.loc[k], 4), a) for k, a in neighbours.items())
        if keep < 0.48:
            return None
        # Require the added body to be textured and visually distinct from the
        # old empty background. Nothing here sees another classifier's guesses.
        if (
            poses[-1][1].std() < 10
            or similarity(patch(now.frame, now.loc[key], 4), patch(old.frame, now.loc[key])) > 0.72
        ):
            return None
        ev = dict(
            t=t,
            round=round_id,
            name=bought[0],
            cell=key,
            gold_before=old.data["gold"],
            gold_after=gold,
            slot=next(i for i, (a, b) in enumerate(zip(old.data["shop"], shop), 1) if a != b),
            stable=round(stable, 4),
            other_min=round(keep, 4),
            frames=[o.t for o in self.group],
            confirmed=False,
        )
        self.bank.append((bought[0], poses, tuple(neighbours.values())))
        self.bank = self.bank[-32:]
        self.events.append(ev)
        self.before = now
        return ev

    def suggest(self, frame):
        """Appearance-only candidates. No timestamp, source, previous slot or prior guess."""
        if (
            not isinstance(frame, np.ndarray)
            or frame.shape != (480, 852, 3)
            or frame.dtype != np.uint8
        ):
            raise ValueError("要求 852×480 BGR 画面")
        if not self.bank:
            return {}
        loc, off = detect(frame)
        if off:
            return {}
        result = {}
        for k, xy in loc.items():
            p = patch(frame, xy, 5)
            by_name = {}
            for name, refs, negative in self.bank:
                # At least two independently observed views must agree.
                value = sorted(torso(p, r) for r in refs)[1]
                bg = max((torso(p, r) for r in negative), default=0.0)
                if value > by_name.get(name, (-1,))[0]:
                    by_name[name] = (value, bg)
            best = max(by_name, key=by_name.get)
            score, neg = by_name[best]
            other = max([neg] + [v[0] for n, v in by_name.items() if n != best])
            lead = score - other
            if score >= 0.62 and lead >= 0.12:
                result[k] = dict(
                    name=best, score=round(score, 4), lead=round(lead, 4), confirmed=False
                )
        return result


def _frames(c, start, end):
    from vision.frames import DIR, SOURCES

    path = DIR / "sources" / (SOURCES[c] + ".mp4")
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3])
    try:
        if not cap.isOpened() or not cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * start):
            raise ValueError(path)
        i = 0
        while cap.grab():
            t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if t > end:
                break
            if i % 2 == 0:
                ok, f = cap.retrieve()
                if not ok:
                    raise ValueError("读取样本失败")
                yield t, f
            i += 1
    finally:
        cap.release()


def evaluate():
    """Preselected windows; labels and model comparisons are scoring-only.
    Never expose later acquisitions to an earlier query.
    """
    from vision.frames import ROOT, get, save

    from .board_vision import Eyes
    from .hd_pieces import Refined480Reader
    from .piece_reader import evaluation_cases
    from .video_stream import gray

    windows = {
        "B": [(2136.8, 2138.5), (2182.6, 2187), (2308.6, 2310)],
        "E": [(1114.6, 1117), (1589.7, 1591.4)],
        "A": [(1876.5, 1878.4)],
        "C": [(868.5, 871.7)],
    }
    eyes = Eyes()
    rows = []
    logs = []
    counts = Counter()
    for c, segments in windows.items():
        memory = GameMemory()
        baseline = Refined480Reader(exclude=c)
        tests = {t: label for code, ts, label in evaluation_cases() if code == c for t in ts}
        exposures = ((t, "read", None, f) for lo, hi in segments for t, f in _frames(c, lo, hi))
        queries = ((p, "test", t, f) for t, p, f in get(c, sorted(tests)))
        for t, kind, req, f in merge(exposures, queries, key=lambda x: (x[0], x[1] == "read")):
            h = eyes.probe(f)
            if kind == "read":
                o = eyes.economy(f, gray(f))
                ev = memory.observe(
                    f,
                    t,
                    round_id=h["round"],
                    phase="prepare" if h["phase"].startswith("prepare") else "unknown",
                    own_board=True,
                    **o,
                )
                if ev:
                    logs.append(dict(part=c, **ev))
                continue
            label = tests[req]
            # The memory query never receives the reference, baseline result, source or time.
            obs = memory.suggest(f) if h["phase"].startswith("prepare") else {}
            # A candidate must be repeated on an earlier independent frame.
            qtime, qpts, earlier = next(get(c, [t - 0.08]))
            earlier_hint = eyes.probe(earlier)
            prev = (
                memory.suggest(earlier)
                if earlier_hint["round"] == h["round"]
                and earlier_hint["phase"].startswith("prepare")
                else {}
            )
            if memory.events and qpts <= memory.events[-1]["t"]:
                prev = {}
            retained = {
                k: d["name"] for k, d in obs.items() if prev.get(k, {}).get("name") == d["name"]
            }
            old = {k: v["name"] for k, v in baseline.read(f).items() if v["name"]}
            extra = {k: n for k, n in retained.items() if k not in old}
            conflicts = {k: n for k, n in retained.items() if k in old and old[k] != n}
            old_correct = sum(n == label.get(k) for k, n in old.items())
            gained = sum(n == label.get(k) for k, n in extra.items())
            counts.update(
                dict(
                    frames=1,
                    occupied=len(label),
                    base_correct=old_correct,
                    base_wrong=len(old) - old_correct,
                    base_full=int(old == label),
                    extra_correct=gained,
                    extra_wrong=len(extra) - gained,
                    conflicts=len(conflicts),
                    combined_full=int({**old, **extra} == label),
                )
            )
            rows.append(
                dict(
                    part=c,
                    t=req,
                    pts=t,
                    previous=qpts,
                    base=old,
                    reference=label,
                    single=obs,
                    repeated=retained,
                    extras=extra,
                    conflicts=conflicts,
                )
            )
        memory.reset()
        assert not memory.bank and not memory.events
    assert len(rows) == 50
    path = ROOT / "outputs" / "第五轮" / "弈子"
    path.mkdir(parents=True, exist_ok=True)
    save(
        path / "跨局临时外观.json",
        dict(
            scope="按分 P 排除外观模板，与优化 480p 比较。购买读取使用原有商店模板和人工圈定的己方准备窗口。临时建议独立统计，不下单。",
            windows=windows,
            learned=logs,
            counts=counts,
            rows=rows,
        ),
    )
    print(counts)
    print("samples", [(v["part"], v["name"], v["cell"], round(v["t"], 3)) for v in logs])
    print("extra", [(r["part"], r["t"], r["extras"]) for r in rows if r["extras"]])


def foreground(frame, empty, center):
    """Apply to the same stable camera. Require clear background from this exact cell.
    center labels the health bar in normalized 852x480 coordinates.
    """
    if (
        frame.shape != empty.shape
        or frame.ndim != 3
        or frame.shape[2] != 3
        or frame.dtype != np.uint8
        or empty.dtype != np.uint8
    ):
        raise ValueError("两份画面应来自同一尺寸的 BGR 取景")
    x, y = center
    h, w = frame.shape[:2]
    if not 20 < x < 830 or not 10 < y < 420:
        raise ValueError("无效格位")
    rows = slice(round((y + 6) * h / 480), round((y + 47) * h / 480))
    cols = slice(round((x - 19) * w / 852), round((x + 20) * w / 852))
    a = frame[rows, cols]
    b = empty[rows, cols]
    diff = cv2.cvtColor(a, cv2.COLOR_BGR2LAB).astype(np.float32) - cv2.cvtColor(
        b, cv2.COLOR_BGR2LAB
    ).astype(np.float32)
    hsv = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)
    mask = (np.sum(diff**2, axis=2) > 32**2) & (hsv[:, :, 1] > 60) & (hsv[:, :, 2] > 42)
    if not 0.04 < mask.mean() < 0.6:
        return None
    hist = cv2.calcHist([hsv], [0, 1], mask.astype(np.uint8), [24, 4], [0, 180, 0, 256])
    return np.sqrt(hist / hist.sum()).ravel()


def color_support(seeds, current):
    """Appearance evidence for a previously confirmed piece only, never a name classifier."""
    if len(seeds) < 3 or current is None or any(x is None for x in seeds):
        return None
    return round(float(np.median([x @ current for x in seeds])), 4)


def practice():
    from vision.frames import DIR, ROOT, load, save

    from .board_vision import layout
    from .hd_pieces import HDPieceReader, Refined480Reader
    from .piece_reader import PieceReader

    readers = dict(
        original=PieceReader(), refined_480=Refined480Reader(), refined_native=HDPieceReader()
    )

    def frame(i):
        return load(DIR / "practice" / f"trial{i:02d}.jpg")

    before, after = frame(7), frame(11)
    anchor = (180, 313)
    seeds = [foreground(frame(i), after, anchor) for i in (3, 4, 5)]
    rows = []
    support_run = 0
    for i in range(3, 15):
        f = frame(i)
        small = layout(f)
        loc, off = detect(small)
        predictions = {
            k: r.read(
                cv2.resize(f, (1920, 1080), interpolation=cv2.INTER_AREA)
                if k == "refined_native"
                else small
            )
            for k, r in readers.items()
        }
        row = dict(image=f"trial{i:02d}", visible=loc, unplaced=off, readers=predictions)
        if i >= 11:
            key = "r4c4"
            score = color_support(seeds, foreground(f, before, loc[key])) if key in loc else None
            support_run = support_run + 1 if score is not None and score >= 0.8 else 0
            row["movement_check"] = dict(
                cell=key, score=score, repeated=support_run >= 2, confirmed=False
            )
            if i >= 12:
                # This b1 bar was located by manual review, NOT named or placed by detect().
                row["negative_control"] = dict(
                    manual_cell="b1",
                    reviewed_name="瑟提",
                    xy=[179, 305],
                    score=color_support(seeds, foreground(f, after, (179, 305))),
                )
        rows.append(row)
    dest = ROOT / "outputs" / "第五轮" / "弈子"
    dest.mkdir(parents=True, exist_ok=True)
    save(
        dest / "跨局实机冷启动.json",
        dict(
            scope="仅核对已知单次移动。人工复核 trial06 详情，trial03–05 的 b1 获得妮蔻种子，trial11 b1 与 trial07 r4c4 分别提供可见空背景。试验阈值在查看这次结果后设定。未操作任何窗口。",
            rows=rows,
        ),
    )
    for row in rows[-4:]:
        print(row["image"], row["movement_check"], row.get("negative_control"))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--practice", action="store_true")
    if parser.parse_args().practice:
        practice()
    else:
        evaluate()
