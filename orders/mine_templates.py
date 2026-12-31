"""Optional recreation of the R1/R2 contact sheets for manual template labelling."""

import cv2
import numpy as np
from vision.frames import ROOT, get, img, save
from orders.video_stream import slot, gray
import time


def run():
    tic = time.monotonic()
    amounts = []
    cells = []
    xs = []
    for code, lo, hi in [("A", 228, 1700), ("B", 2135, 3580), ("C", 8, 460)]:
        times = list(range(lo, hi, 6))
        for t, pts, f in get(code, times):
            g = gray(f)
            if g[457:476, 130:190].mean() > 70 or g[400:404, 165:180].mean() > 80:
                continue
            if g[394:404, 421:435].max() >= 165 and g[394:404, 421:435].min() < 42:
                vals = g[394:404, 421:435]
                if not any(cv2.absdiff(v, vals).mean() <= 13 for v, *_ in amounts):
                    amounts.append((vals.copy(), code, round(pts, 5)))
            for j in range(1, 6):
                y = slot(g, j)
                if y[49:59].mean() < 20 or y[:45].std() < 32:
                    continue
                v = (
                    cv2.resize(y[:43, 3:-3], (22, 14), interpolation=cv2.INTER_AREA)
                    .astype("float32")
                    .reshape(-1)
                )
                v -= v.mean()
                v /= np.linalg.norm(v)
                cells.append((code, round(pts, 5), j, slot(f, j).copy()))
                xs.append(v)
    print(time.monotonic() - tic, len(xs))
    X = np.asarray(xs)
    m = X @ X.T
    pts = []
    while True:
        counts = (m >= 0.86).sum(axis=1)
        best = counts.argmax()
        if counts[best] < 1:
            break
        p = np.where(m[best] >= 0.86)[0]
        if len(p) < 2 and len(pts) > 150:
            break
        a, b, j, pic = cells[best]
        pts.append((a, b, j, pic, len(p)))
        m[p, :] = m[:, p] = 0
    print(len(pts))
    dest = ROOT / "work" / "template_review"
    dest.mkdir(parents=True, exist_ok=True)
    save(dest / "probe_amounts.json", [[a, b] for _, a, b in amounts])
    print("gold", len(amounts))
    for offset in range(0, len(amounts), 100):
        sheet = np.zeros((840, 1200, 3), np.uint8)
        for i, (v, *_) in enumerate(amounts[offset : offset + 100]):
            x = i % 10 * 120
            y = i // 10 * 84
            sheet[y : y + 60, x : x + 84] = cv2.resize(v, (84, 60))[:, :, None]
            cv2.putText(sheet, str(i + offset), (x + 12, y + 76), 0, 0.45, (170, 200, 190), 1)
        img(dest / f"probe_gold{offset}.png", sheet)
    save(dest / "probe_orders.json", [[a, b, j, count] for a, b, j, _, count in pts])
    for n in range(0, len(pts), 60):
        block = pts[n : n + 60]
        sheet = np.zeros((144 * ((len(block) + 9) // 10), 1580, 3), np.uint8)
        for i, (_, _, _, pic, count) in enumerate(block):
            x = i % 10 * 158
            y = i // 10 * 144
            sheet[y : y + 120, x : x + 158] = cv2.resize(pic, (158, 120))
            cv2.putText(sheet, f"{i + n} x{count}", (x + 10, y + 138), 0, 0.48, (210, 240, 210), 1)
        img(dest / f"probe_orders{n}.jpg", sheet)


if __name__ == "__main__":
    run()
