"""Same pipeline as match reader. Replay device records proposed jobs only."""

import time
import cv2
from .recordings import open_recording
from .field_session import Reviewer
from .standard_port import StandardPort
from .session_paths import session_path, D
from .meta_match05 import views
from .trial_status import read_json
from .round_timer import read_seconds


class Dry:
    def __init__(self):
        self.jobs = []

    def send(self, j, s, ticket):
        self.jobs.append((ticket, j["kind"], s.get("stage")))
        return time.perf_counter()


def run():
    assert D == session_path("normal06test")
    D.mkdir(exist_ok=True)
    src = session_path("normal05c")
    rec = read_json(src / "game.json")
    cap = open_recording(src / "game.mkv")
    cv2.setNumThreads(2)
    d = Dry()
    seen = []
    with Reviewer() as op:
        op.standard = StandardPort(d)
        op.standard.enabled = set("buy move level roll loot equip".split())
        samples = list(views([]))
        for idx in (52, 158, 368, 509, 710, 960, 1210, 1310):
            _, e, meta, s = samples[idx]
            pos = round((int(e["token"]) / 1000 - rec["start"]) * 30)
            cap.set(1, pos)
            for i in range(5):
                if i:
                    for _ in range(3):
                        cap.grab()
                f = cv2.resize(
                    cap.read()[1], (2048, 1152), interpolation=cv2.INTER_AREA
                )
                stamp = time.perf_counter() * 1000
                if i == 3:
                    n = next(
                        (n for n in (s["shop"] or []) if n not in ("?", "-", None)),
                        None,
                    )
                    if n:
                        op.standard.request(
                            dict(id=str(idx), time=time.time(), jobs=["b " + n])
                        )
                r = op.read(
                    f,
                    dict(
                        token=str(round(stamp)),
                        observed_ms=stamp,
                        native_seconds=read_seconds(f),
                        width=0,
                        set=dict(
                            own_board=True,
                            geometry_verified=True,
                            set=19,
                            roster=e["roster"],
                        ),
                    ),
                )
                if i == 4:
                    z = read_json(D / "pilot.json")
                    seen.append(
                        (
                            r.get("stage"),
                            r.get("lv"),
                            r.get("health"),
                            r.get("phase"),
                            r.get("seconds_left"),
                            len(z.get("loc", [])),
                            len(z.get("roster", {})),
                            r.get("strategy_revision"),
                            r.get("worker_errors"),
                        )
                    )
                time.sleep(0.06)
        op.standard.worker.shutdown()
    print(seen)
    print(d.jobs)
    cap.release()


if __name__ == "__main__":
    run()
