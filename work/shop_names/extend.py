from archive import *
from orders.shop_names import BANK

extra = {
    "艾希": ("A", 2978.0, 1),
    "崔丝塔娜": ("A", 2969.8525, 5),
    "锤石": ("A", 1121.99031, 5),
    "史密奇": ("C", 80, 5),
    "弗拉基米尔": ("B", 3267.8, 3),
}
with np.load(BANK, allow_pickle=False) as z:
    names = z["names"][:75].tolist()
    meta = z["source"][:75].tolist()
    patch = list(z["green"][:75])
check = []
for n, (g, t, i) in extra.items():
    c = capture(g)
    x = 484 + round((i - 1) * 202.5)
    f = take(c, t)
    patch.append(f[1046:1068, x : x + 144, 1].copy())
    names.append(n)
    meta.append([-(ord(g) - 64), t, i])
    f = take(c, t - 0.06)
    check.append((n, i, f))
    c.release()
np.savez_compressed(P / "extended.npz", names=names, source=meta, green=patch)
import orders.shop_names as reader

reader.BANK = P / "extended.npz"
reader.bank.cache_clear()
valid = True
for n, i, f in check:
    y = read_names(f, [i])
    print(n, y)
    valid = valid and y.get(i) == n
if valid:
    (P / "extended.npz").replace(BANK)
    print("saved", len(names))
