from collect import *
from orders.recordings import open_recording
from orders.shop_names import read_names
from orders.shop_fallback import recover, classify
from time import perf_counter

truth = {
    903.3: "佛耶戈 安妮 瑟提 梅尔 薇恩",
    1110.3: "卢锡安 奎桑提 巴德 薇恩 奥拉夫",
    1287.1: "艾克 厄运小姐 古拉加斯 悠米 派克",
    1452.5: "崔斯特 纳尔 德莱文 希瓦娜 古拉加斯",
    1453.5: "崔斯特 纳尔 - 希瓦娜 古拉加斯",
    1454.3: "悠米 卡尔萨斯 卡特琳娜 奇亚娜 奥拉夫",
    1461.7: "阿萝拉 卢锡安 芮尔 梅尔 莉莉娅",
    1710.5: "拉克丝 永恩 梅尔 厄运小姐 拉克丝",
    1757.8: "格雷福斯 拉克丝 赛娜 崔斯特 吉格斯",
    1763.4: "巴德 霞 阿狸 格雷福斯 崔斯特",
    2035.0: "派克 约里克 卢锡安 阿萝拉 德莱文",
}


def refs(g):
    if g == 10:
        return {t: s.split() for t, s in truth.items()}
    return {
        ts[len(ts) // 2]: list(s)
        for s, ts in shops(g).items()
        if len(ts) > 4 and s.count("?") < 2
    }


def read(g):
    c = open_recording(source(g) / "game.mkv")
    for t, s in refs(g).items():
        file = P / f"crop{g}_{t}.npy"
        if not file.exists():
            f = take(c, t)
            np.save(file, f[920:, 465:1500])
        else:
            f = np.zeros((1080, 1920, 3), np.uint8)
            f[920:, 465:1500] = np.load(file)
        yield t, s, f
    c.release()


if __name__ == "__main__":
    for g in (10, 9):
        total = 0
        ok = 0
        wrong = 0
        failed = []
        for t, s, f in read(g):
            p = read_names(f, [1, 2, 3, 4, 5])
            for i, n in enumerate(s, 1):
                if n in UNITS:
                    total += 1
                    if n == p.get(i):
                        ok += 1
                    else:
                        failed.append((t, i, n, p.get(i)))
                if p.get(i) and n != "?" and p[i] != n:
                    wrong += 1
            if g == 10:
                print(t, p)
        print(g, total, ok, wrong, failed[:30], flush=True)
    stamps = []
    for i in range(300):
        t = perf_counter()
        recover(f, ["?"] * 5)
        stamps.append((perf_counter() - t) * 1000)
    print(np.percentile(stamps, [50, 95]))
