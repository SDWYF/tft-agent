from collect import *
from vision.hd_frames import capture
from orders.shop_names import read_names, bank


def read(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def candidates():
    h = {r["id"]: ("A", r["sec"]) for r in read("data/vision_s19/holdout/times.json")}
    h.update(
        {r["id"]: (r["part"], r["time_s"]) for r in read("data/vision_s19/frames.json")}
    )
    for n, g, t, i in read("orders/shop_anchors.json")["cards"]:
        if n not in bank()[0]:
            yield n, g, t, i
    for key in ("vision/extra_reference.json", "vision/reference.json"):
        for r in read(key):
            for i, n in enumerate(r.get("shop") or [], 1):
                if n in UNITS and n not in bank()[0]:
                    yield n, *h[r["id"]], i


if __name__ == "__main__":
    rows = []
    for n, g, t, i in candidates():
        print(n, g, t, i)
        c = capture(g)
        try:
            f = take(c, t)
        except LookupError:
            continue
        c.release()
        print(read_names(f, [1, 2, 3, 4, 5]))
        rows.append(f[927:, 468:1500])
    if rows:
        cv2.imencode(".png", np.vstack(rows))[1].tofile(P / "archive.png")
