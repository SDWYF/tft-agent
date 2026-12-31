from archive import *
from concurrent.futures import ThreadPoolExecutor


def probe(g):
    out = []
    c = capture(g)
    for p, q in read("data/vision_s19/hd_samples/" + g + "/index.json")["requested"]:
        t = round((p + q) / 2, 4)
        try:
            f = take(c, t)
        except LookupError:
            continue
        for i in range(5):
            x = 484 + round(i * 202.5)
            a = f[1046:1068, x : x + 144, :].copy()
            if np.sum(a[:, :, 1] > 170) > 45:
                out.append((g, t, i + 1, a))
    c.release()
    return out


def show(samples):
    refs = [s[-1].copy() for s in samples]
    for j, img in enumerate(refs):
        cv2.putText(img, str(j), (103, 17), 0, 0.44, (255, 255, 255), 1)
    refs.extend([refs[0] * 0] * (-len(refs) % 8))
    cv2.imencode(
        ".png", np.vstack([np.hstack(refs[j : j + 8]) for j in range(0, len(refs), 8)])
    )[1].tofile(P / "hd.png")
    (P / "list.json").write_text(json.dumps([s[:3] for s in samples]), encoding="utf8")


with ThreadPoolExecutor(3) as pool:
    show(sum(pool.map(probe, "ABCE"), []))
