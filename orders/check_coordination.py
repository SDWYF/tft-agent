"""Shadow the ordinary Reviewer and real candidate selector with a non-sending port."""

import cv2
from collections import Counter
from .audit_fifth import read, video, start, stats as distribution
from .round_timer import read_seconds
from .audit_coordination import OUT
from .field_session import Reviewer
from .session_paths import D, session_path
from .standard_port import StandardPort, valid
import time
import json


class Shadow(StandardPort):
    def __init__(self):
        super().__init__(None)
        self.enabled = set("buy sell position move equip loot".split())
        self.samples = []

    def submit(self, s, view):
        jobs = [
            (verb, j["kind"], j.get("name"))
            for j, verb in self.candidates(s, view)
            if valid(j, s)
        ]
        self.samples.append(
            dict(
                stage=s.get("stage"),
                phase=s.get("phase"),
                source=s.get("phase_source"),
                t=round(s["pts"] - start, 2),
                channels=s.get("ops"),
                proposals=jobs,
                held=view.get("hold"),
                workers=view.get("ready"),
                errors=view.get("errors"),
                stance=self.position or None,
                bench=len(s.get("free_seats", ())),
                shop_plans=len(view.get("combat_shop", ())),
                gear_plans=len(self.gear_jobs),
                to_candidates_ms=round(1000 * (time.perf_counter() - self.begin), 3),
            )
        )

    def close(self):
        self.worker.shutdown()
        self.reader.close()


def check():
    if D != session_path("normal06shadow"):
        raise RuntimeError("只允许独立的 normal06shadow 复测目录")
    D.mkdir(exist_ok=True, parents=True)
    c = video()
    cv2.setNumThreads(2)
    samples = [(int(x["token"]), x) for x in read("events")]
    shadow = Shadow()
    with Reviewer() as op:
        op.standard = shadow
        spans = [
            (t, 6, 5)
            for t in (
                160,
                189,
                246,
                275,
                344,
                395,
                500,
                552,
                617,
                640,
                647,
                670,
                694,
                702,
                713,
                766,
                834,
                939,
                1004,
                1084,
                1106,
                1198,
                1260,
                1348,
                1418,
                1527,
                1542,
                1582,
                1612,
                1682,
                1778,
                1812,
                1843,
            )
        ]
        spans.extend((t, 85, 6) for t in (507, 946, 1066, 1124, 1211, 1632))
        spans.extend((t, 18, 5) for t in (409, 437, 783, 790, 921, 1443))
        spans.append((1294, 78, 5))
        for t, n, step in sorted(spans):
            c.set(1, round(t * 30))
            for i in range(n):
                stamp = round((start + t + i * step / 30) * 1000)
                _, e = min(samples, key=lambda row: abs(row[0] - stamp))
                if i:
                    for _ in range(step - 1):
                        c.grab()
                ok, native = c.read()
                if not ok:
                    raise RuntimeError(f"无法读取 {stamp}")
                shadow.begin = time.perf_counter()
                f = cv2.resize(native, (2048, 1152), interpolation=cv2.INTER_AREA)
                op.read(
                    f,
                    dict(
                        native_frame=native,
                        native_seconds=read_seconds(native),
                        token=str(stamp),
                        observed_ms=stamp,
                        width=0,
                        set=dict(
                            set=19,
                            own_board=True,
                            geometry_verified=True,
                            roster=e["roster"],
                        ),
                    ),
                )
                shadow.samples[-1]["read_ms"] = round(
                    1000 * (time.perf_counter() - shadow.begin), 3
                )
                shadow.samples[-1]["prior_hold"] = e["obs"].get("hold")
                shadow.samples[-1]["prior_gap_ms"] = abs(stamp - int(e["token"]))
                time.sleep(0.015)
    shadow.close()
    c.release()
    stats = Counter(v for row in shadow.samples for v, k, n in row["proposals"])
    counts = Counter(r["phase"] for r in shadow.samples)
    errors = [r for r in shadow.samples if r["errors"]]
    x = dict(
        to_candidates_ms=distribution([r["to_candidates_ms"] for r in shadow.samples]),
        read_ms=distribution([r["read_ms"] for r in shadow.samples]),
        n=len(shadow.samples),
        by_phase=counts,
        proposals=stats,
        errors=errors,
        frames=shadow.samples,
    )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "真实读帧链路.json").write_text(
        json.dumps(x, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(len(shadow.samples), counts, stats, len(errors), str(errors[:1])[:240])


if __name__ == "__main__":
    check()
