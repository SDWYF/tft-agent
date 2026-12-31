from pathlib import Path
import json, cv2, numpy as np
from orders.recordings import open_recording
from orders.session_paths import session_path
from orders.audit_closed_strategy import samples
from orders.hud_2400 import read
from concurrent.futures import ThreadPoolExecutor

p = Path("work/xp_audit/hold")


def get(label):
    d = session_path(label)
    game = json.loads((d / "game.json").read_text(encoding="utf8"))
    assert game["closed"]
    cap = open_recording(d / "game.mkv", cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    assert cap.isOpened()
    ids = {}
    seen = set()
    with (d / "events.jsonl").open(encoding="utf8") as handle:
        for i, line in enumerate(handle, 1):
            row = json.loads(line)
            o = row["obs"]
            a = o.get("stage")
            if (
                a in seen
                or row.get("phase") != "combat"
                or not a
                or a[0] < "2"
                or not o.get("lv")
                or not o.get("health")
            ):
                continue
            seen.add(a)
            ids[i] = {"level": o["lv"]}
    out = []
    with (d / "events.jsonl").open(encoding="utf8") as f:
        for i, line in enumerate(f, 1):
            if i not in ids:
                continue
            row = json.loads(line)
            t = int(row["token"]) / 1000 - game["start"]
            cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * game["fps"]))
            ok, im = cap.read()
            assert ok
            im = cv2.resize(im, (2048, 1152), interpolation=cv2.INTER_AREA)
            out.append(
                (
                    im[910:1000, 250:535].copy(),
                    dict(id=label, line=i, t=t, lv=ids[i]["level"], old=read(im)),
                )
            )
    cap.release()
    print(label, len(out), flush=True)
    return out


cv2.setNumThreads(1)
with ThreadPoolExecutor(3) as ex:
    items = sum(ex.map(get, ("normal08", "normal09", "normal10", "normal11")), [])
np.savez_compressed(p / "clips.npz", crops=np.stack([r[0] for r in items]))
(p / "index.json").write_text(
    json.dumps([r[1] for r in items], ensure_ascii=False), encoding="utf8"
)
sheet = np.zeros((((len(items) + 4) // 5) * 52, 5 * 198, 3), np.uint8)
for i, (crop, r) in enumerate(items):
    y, x = i // 5 * 52, i % 5 * 198
    sheet[y : y + 50, x + 38 : x + 198] = cv2.resize(
        crop[32:57, 152:232], (160, 50), interpolation=cv2.INTER_CUBIC
    )
    cv2.putText(
        sheet,
        str(i),
        (x + 1, y + 29),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.53,
        (100, 220, 255),
        1,
        cv2.LINE_AA,
    )
cv2.imencode(".png", sheet)[1].tofile(str(p / "sheet.png"))
