import json
from pathlib import Path
from collections import Counter
import numpy as np
import cv2
from orders.replay_experience import read_frame
from orders.local_brain import checked

root = Path("work/xp_audit")
dest = Path("outputs/经验与模型对照")


def load(p):
    return json.loads(p.read_text(encoding="utf8"))


def save(name, v):
    (dest / name).write_text(
        json.dumps(v, ensure_ascii=False, indent=1), encoding="utf8"
    )


counter = {}
xp_data = []
for p in [root, root / "hold"]:
    rows = load(p / "index.json")
    masks = np.load(p / "clips.npz")["crops"]
    labels = (p / "labels.txt").read_text(encoding="utf8").split()
    assert len(rows) == len(masks) == len(labels)
    for kind in ("original", "num", "den", "slash", "dark", "jpeg", "blur", "tiny"):
        stats = counter.setdefault(kind, Counter())
        frame = np.zeros((1152, 2048, 3), np.uint8)
        for crop, r, t in zip(masks, rows, labels):
            f = crop.copy()
            end = 192 if r["lv"] > 3 else 202
            if kind == "num":
                f[38:51, 174:end] = 0
            if kind == "den":
                f[38:51, end:216] = 0
            if kind == "slash":
                f[38:51, end : end + 6] = 0
            if kind == "dark":
                f //= 4
            if kind == "jpeg":
                f = cv2.imdecode(cv2.imencode(".jpg", f, [1, 80])[1], 1)
            if kind == "blur":
                f = cv2.GaussianBlur(f, (3, 3), 0.6)
            if kind == "tiny":
                f = cv2.resize(cv2.resize(f, (142, 45)), (285, 90))
            frame[910:1000, 250:535] = f
            v = read_frame(frame, r["lv"])
            expected = tuple(map(int, t.split("/")))
            stats["未读" if v is None else "正确" if v == expected else "错误"] += 1
            if kind == "original":
                xp_data.append(
                    dict(
                        game=r["id"],
                        line=r["line"],
                        time=r["t"],
                        phase="prepare" if p == root else "combat",
                        label=expected,
                        old=[r["old"]["xp"], r["old"]["xp_needed"]],
                        new=v,
                    )
                )
assert counter["original"]["正确"] == 168
save("经验逐帧验证.json", dict(counts=counter, frames=xp_data))
print(counter)


def q(n):
    return load(root / (n + ".json"))


a, b, c, d, e = [q("agent_" + s) for s in "abcde"]
x = q("verified")
raw = q("frozen")
base = load(Path("outputs/滚动主控验收/三局历史含运营.json"))
results = []
for i in range(43):
    assert all(arm[i]["i"] == i for arm in (a, b, c, d, e))
    for arm, brief in ((a, raw), (b, raw), (c, x)):
        checked(brief[i]["brief"], arm[i]["choice"])
    assert base[i]["line"] == x[i]["line"]
    s = x[i]["brief"]
    xp, cap = s["经验"]
    cost = 4 * ((cap - xp + 3) // 4)
    left = s["金币"] - cost
    if e[i]["now"] == "升级":
        assert left >= e[i]["floor"]
    assert 0 <= e[i]["floor"] <= s["金币"]
    results.append(
        dict(
            game=x[i]["label"],
            stage=s["回合"],
            line=x[i]["line"],
            xp=s["经验"],
            gold=s["金币"],
            cost=cost,
            remaining=left,
            original=base[i]["choice"],
            A=a[i],
            B=b[i],
            C=c[i],
            D=d[i],
            E=e[i],
            menu=s["可执行"],
        )
    )
save("逐节点决策对照.json", results)
save(
    "八项模拟.json",
    [dict(scene=s, decision=r) for s, r in zip(q("open_choices")[43:], d[43:])],
)
for arm in ["original", "A", "B", "C", "D", "E"]:
    print(arm, Counter(row[arm].get("choice", row[arm])["now"] for row in results))
print("old", sum(tuple(m["old"]) == m["label"] for m in xp_data))
