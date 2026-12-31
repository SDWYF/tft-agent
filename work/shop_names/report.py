from check import *
from collections import Counter
from orders.shop_names import bank

out = Path("outputs/第九局协同修复/商店")
out.mkdir(exist_ok=True, parents=True)
timing = {}
data = {}
for g in (10, 9, 5):
    counts = Counter()
    rows = []
    for t, s, f in read(g):
        a = read_names(f, [1, 2, 3, 4, 5])
        b = recover(f, ["?"] * 5)
        if g == 10:
            old = [classify(f, i) or "?" for i in range(1, 6)]
            scaled = recover(cv2.resize(f, (2048, 1152)), ["?"] * 5)
            counts["原补读正确"] += sum(v == n for v, n in zip(old, s) if n in UNITS)
            counts["缩放2048补读正确"] += sum(
                v == n for v, n in zip(scaled, s) if n in UNITS
            )
        rows.append(
            dict(秒=t, 对照=s, 全名=[a.get(i, "?") for i in range(1, 6)], 新补读=b)
        )
        for i, n in enumerate(s, 1):
            if n in UNITS:
                counts["有名"] += 1
                counts["全名正确"] += int(a.get(i) == n)
                counts["补读正确"] += int(b[i - 1] == n)
                counts["补读冲突"] += int(b[i - 1] not in (n, "?"))
            if n == "-":
                counts["空格"] += 1
                counts["空格误报"] += int(b[i - 1] != "?")
    data[g] = dict(帧数=len(rows), 统计=dict(counts), 逐帧=rows)
    print(g, len(rows), counts)
for n in (1, 5):
    stamps = []
    shots = list(read(10))
    for i in range(220):
        f = shots[i % len(shots)][2]
        shop = ["?"] * n + ["-"] * (5 - n)
        t = perf_counter()
        recover(f, shop)
        stamps.append((perf_counter() - t) * 1000)
    timing[n] = np.percentile(stamps[20:], [50, 95]).round(3).tolist()
print(timing)
(out / "原片逐格.json").write_text(
    json.dumps(
        dict(模板数=len(bank()[0]), 毫秒中位数及P95=timing, 录像=data),
        ensure_ascii=False,
        indent=2,
    ),
    encoding="utf8",
)
