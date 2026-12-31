"""Compare independent badge readings at the same times as the saved observer."""

from .recordings import open_recording
from .meta_match05 import views, SRC
from .session_paths import session_path
from .hud_2400 import HealthGate
from .health_fusion import HealthFusion
from standings.reader import read_scoreboard
from collections import Counter
import cv2
import json
from pathlib import Path

D = session_path("normal06")
OUT = Path(__file__).resolve().parents[1] / "outputs/普通匹配第五局"


def extract():
    cv2.setNumThreads(2)
    meta = json.loads((SRC / "game.json").read_text(encoding="utf-8"))
    cap = open_recording(
        SRC / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 4]
    )
    ts = {
        round((int(e["token"]) / 1000 - meta["start"]) * 30): (i, s)
        for i, e, _, s in views([])
    }
    assert len(ts) == 1373
    samples = []
    gate = HealthGate()
    fusion = HealthFusion()
    pos = 0
    for frame, (i, s) in sorted(ts.items()):
        if frame - pos > 185:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
            pos = frame
        while pos < frame:
            assert cap.grab()
            pos += 1
        ok, p = cap.read()
        pos += 1
        assert ok
        f = cv2.resize(p, (2048, 1152), interpolation=cv2.INTER_AREA)
        hp = gate.observe(f, frame * 1000 / 30)
        board = read_scoreboard(f)
        fused = fusion.read(f, frame * 1000 / 30, board)
        r = dict(
            index=i,
            frame=frame,
            stage=s["stage"],
            old=s["health"],
            table=board.get("health"),
            fused=fused,
            source=fusion.source,
            badge=gate.value,
            first=hp,
            combined=board.get("health") if board.get("health") is not None else hp,
        )
        samples.append(r)
        if len(samples) % 100 == 0:
            print(len(samples), flush=True)
    cap.release()
    (D / "baseline.json").write_text(
        json.dumps(samples, ensure_ascii=False), encoding="utf-8"
    )
    summary(samples)


def summary(q):
    print("missing", Counter(r["stage"] for r in q if r["old"] is None))
    for k in ("old", "table", "badge", "first", "combined", "fused"):
        print(
            k,
            sum(r[k] is not None for r in q),
            sum(r[k] is not None and r["old"] is None for r in q),
            Counter(
                (r[k], r["old"])
                for r in q
                if r[k] is not None and r["old"] is not None and r[k] != r["old"]
            ).most_common(8),
        )
    print("still missing", Counter(r["stage"] for r in q if r["combined"] is None))


if __name__ == "__main__":
    extract()
