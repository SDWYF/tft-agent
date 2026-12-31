from orders.recordings import open_recording
from collect import *

bank = {}
for g in (8, 7, 6):
    for n, (t, i) in json.loads((P / f"{g}.json").read_text(encoding="utf8")).items():
        bank.setdefault(n, (g, t, i))
bank.update(
    {
        "可酷伯": (8, 1252.59, 5),
        "拉露恩": (6, 1123.82, 5),
        "厄斐琉斯": (6, 1499.54, 5),
        "亚索": (3, 1242.62, 5),
        "派克": (10, 1287.1, 5),
        "薇恩": (10, 2023.68, 2),
    }
)
patches = []
for n, (g, t, i) in bank.items():
    path = P / f"{g}_{n}.npy"
    if not path.exists():
        c = open_recording(source(g) / "game.mkv")
        x = 484 + round((i - 1) * 202.5)
        np.save(path, take(c, t)[1037:1075, x : x + 159])
        c.release()
    patches.append(np.load(path)[9:31, :144, 1])
np.savez_compressed(
    "orders/shop_names.npz", names=list(bank), source=list(bank.values()), green=patches
)
print(len(bank), set(UNITS) - bank.keys())
for n, a in zip(bank, patches):
    x = np.where((a > 164).sum(0) >= 2)[0]
    print(n, len(n), x.min(), x.max(), a.min(), a.max(), np.sum(a > 164))
