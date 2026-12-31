"""Dual-panel layout. Receives only the current HUD snapshot; no I/O or model calls."""

from PIL import Image, ImageDraw
from functools import lru_cache
from PIL import ImageFont

W, H = 606, 246
INK = "#f2f7ff"
MUTED = "#aec4d8"
CYAN = "#67edd4"
GOLD = "#ffce7e"
LILAC = "#c1afff"
BLUE = "#8ac8ff"
SUB = "#355067"


@lru_cache(30)
def font(n, b):
    return ImageFont.truetype(
        __import__('os').getenv('WINDIR','.')+"/Fonts/msyh" + ("bd" if b else "") + ".ttc", n * 2
    )


@lru_cache(1536)
def trim(s, n, b, w):
    f = font(n, b)
    if f.getlength(s) <= 2 * w:
        return s
    lower, r = 0, len(s)
    while lower < r:
        m = (lower + r + 1) // 2
        if f.getlength(s[:m] + "…") <= 2 * w:
            lower = m
        else:
            r = m - 1
    return s[:lower] + "…"


class Card:
    def __init__(self):
        self.im = Image.new("RGBA", (W * 2, H * 2))
        self.draw = ImageDraw.Draw(self.im)
        self.box(2, 2, W - 2, H - 2, (6, 18, 32, 243), 16, "#49637b")

    def box(self, x, y, u, v, color, r=5, edge=None):
        self.draw.rounded_rectangle(
            (x * 2, y * 2, u * 2, v * 2),
            radius=r * 2,
            fill=color,
            outline=edge,
            width=2,
        )

    def text(self, x, y, s, n=18, c=INK, b=False, w=None):
        value = trim(str(s or "").replace("\n", " "), n, b, w or W - x - 18)
        self.draw.text((2 * x, 2 * y), value, font=font(n, b), fill=c, anchor="lm")

    def line(self, x, y, u, v, c=SUB, width=1):
        self.draw.line((2 * x, 2 * y, 2 * u, 2 * v), fill=c, width=width * 2)

    def circle(self, x, y, r, c):
        self.draw.ellipse(((x - r) * 2, (y - r) * 2, (x + r) * 2, (y + r) * 2), fill=c)

    def image(self):
        return self.im.resize((W, H), Image.Resampling.LANCZOS)


def left(d):
    p = Card()
    p.box(19, 15, 101, 48, "#154740", 8)
    p.text(35, 31, d.get("stage") or "准备", 22, CYAN, True, 64)
    p.text(120, 31, d.get("phase_text") or "对局概览", 20, INK, True, 110)
    for x, key, suffix, color in [
        (253, "level", "级", BLUE),
        (333, "gold", "金", GOLD),
        (425, "health", "血", CYAN),
        (520, "rank", "名", INK),
    ]:
        value = d.get(key)
        p.text(
            x,
            31,
            ("—" if value is None else str(value)) + " " + suffix,
            19,
            color,
            True,
            74,
        )
    p.line(20, 60, 585, 60)
    rows = [
        ("经济", "economy", GOLD),
        ("上场", "formation", BLUE),
        ("留牌", "watch", BLUE),
        ("装备", "gear", LILAC),
        ("拾取", "loot", CYAN),
        ("强化", "perks", GOLD),
    ]
    for i, (label, key, color) in enumerate(rows):
        y = 78 + i * 28
        p.box(21, y - 6, 24, y + 6, color, 1)
        p.text(37, y, label, 18, color, True)
        val = (d.get("checklist") or {}).get(key) or d.get(key) or "等待新信息"
        n = 18 if len(str(val)) <= 28 else 16
        p.text(91, y, val, n, INK)
    return p.image()


def right(d, style="A"):
    p = Card()
    a = d["assistant"]
    ix = a["index"]
    steps = ("读画面", "做决策", "执行", "核对")
    c = GOLD if a.get("waiting") else CYAN
    title = a["owner"] + "  ·  " + a["action"]
    state = a["status"]
    voice = a.get("voice")
    route = a["route"]
    fields = [
        ("阵容", route, GOLD),
        ("目标", a["target"], BLUE),
        ("出装", a["items"], LILAC),
        ("打法", a["advice"], CYAN),
    ]

    def row(x, y, k, v, tint, w=None):
        p.text(x, y, k, 17, tint, True, 43)
        p.text(x + 55, y, v, 18, INK, k == "阵容", w)

    if style == "B":
        p.box(14, 14, 131, 231, "#11293c", 10)
        for i, s in enumerate(steps):
            y = 40 + i * 54
            if i < 3:
                p.line(35, y, 35, y + 54, CYAN if i < ix else SUB, 2)
            p.circle(
                35, y, 9 if i == ix else 5, c if i == ix else CYAN if i < ix else SUB
            )
            if i == ix:
                p.circle(35, y, 4, "#142337")
            p.text(53, y, s, 18, c if i == ix else MUTED, i == ix)
        p.text(149, 31, title, 21, c, True)
        p.text(149, 62, state, 17, MUTED)
        p.line(149, 82, 582, 82)
        for j, f in enumerate(fields):
            row(149, 104 + j * 29, *f)
        if voice:
            p.text(149, 221, voice, 16, MUTED)
    elif style == "C":
        p.draw.arc((40, 33, 204, 197), start=-90, end=268, fill=SUB, width=10)
        p.draw.arc(
            (40, 33, 204, 197), start=-90, end=-90 + 88 * (ix + 1), fill=c, width=10
        )
        p.text(61 - len(steps[ix]) * 9, 58, steps[ix], 18, c, True, 69)
        p.text(122, 31, title, 21, INK, True)
        p.text(122, 61, state, 18, c)
        if voice:
            p.text(122, 89, voice, 16, MUTED)
        p.line(21, 111, 583, 111)
        for j, f in enumerate(fields):
            row(22, 130 + j * 29, *f)
    elif style == "D":
        p.text(20, 30, title, 21, INK, True, 379)
        p.text(413, 30, steps[ix] + "中", 18, c, True, 98)
        for i in range(4):
            p.box(496 + i * 22, 24, 513 + i * 22, 36, c if i <= ix else SUB, 3)
        p.text(20, 62, state, 18, c)
        p.box(16, 83, 590, 200, "#132738", 9)
        p.text(28, 109, route, 20, GOLD, True, 228)
        p.text(267, 109, a["target"], 17, INK)
        row(29, 146, *fields[2])
        row(29, 180, *fields[3])
        if voice:
            p.text(21, 220, voice, 17, MUTED)
    else:
        p.circle(27, 28, 6, c)
        left_end = min(376, 54 + round(font(21, True).getlength(title) / 2))
        p.text(44, 28, title, 21, INK, True, left_end - 51 if voice else 538)
        for i, s in enumerate(steps):
            x = 21 + i * 146
            if i != 3:
                p.line(x + 115, 65, x + 145, 65, SUB, 2)
            p.box(
                x,
                49,
                x + 124,
                81,
                ("#463826" if c == GOLD else "#154740") if i == ix else "#132a3d",
                6,
            )
            p.circle(x + 18, 65, 5, c if i == ix else CYAN if i < ix else SUB)
            p.text(x + 36, 65, s, 17, c if i == ix else MUTED, i == ix)
        p.text(21, 101, state, 17, c, False, 562)
        p.line(21, 118, 583, 118)
        for j, f in enumerate(fields):
            row(22, 137 + j * 28, *f)
        if voice:
            lead = voice.split("，")[0]
            p.text(
                left_end + 3,
                28,
                lead if len(voice) * 16 > 580 - left_end else voice,
                16,
                MUTED,
                False,
                580 - left_end,
            )
    return p.image()


def single(d):
    """One compact status card. A last hint is never presented as the active job."""
    a = d.get("assistant") or {}
    review = d.get("checklist") or {}
    p = Card()
    p.box(15, 12, 89, 42, "#16433f", 8)
    p.text(29, 27, d.get("stage") or "开局", 20, CYAN, True, 57)
    p.text(102, 27, d.get("phase_text") or "观察中", 17, INK, True, 75)
    for x, k, unit, c in [
        (190, "level", "级", BLUE),
        (261, "gold", "金", GOLD),
        (345, "health", "血", CYAN),
        (428, "rank", "名", INK),
    ]:
        v = d.get(k)
        p.text(x, 27, ("—" if v is None else str(v)) + " " + unit, 18, c, True, 74)
    depth = d.get("ahead") or 0
    p.text(491, 27, f"预排 {depth} 步" if depth else "持续观察", 16, MUTED, True, 100)
    p.line(19, 51, 586, 51)
    color = GOLD if a.get("waiting") else CYAN
    p.circle(25, 75, 5, color)
    title = "   ".join(x for x in (a.get("owner"), a.get("action")) if x)
    p.text(42, 75, title or d.get("headline") or "正在读取局面", 21, color, True, 540)
    p.text(
        20,
        101,
        a.get("status") or d.get("headline") or "等待反馈",
        16,
        MUTED,
        False,
        565,
    )

    def line(y, k, v, c, x=20, w=511):
        p.text(x, y, k, 16, c, True, 50)
        p.text(x + 52, y, v or "待确认", 16, INK, False, w)

    route = str(a.get("route") or d.get("route") or "")
    route = route.replace("主控指定，版本待核 · ", "待核 · ").replace("已锁定 · ", "")
    route = route.replace("历史候选 · 榜", "历史 #").replace("候选 · 榜", "候选 #")
    line(128, "阵容", route, GOLD, 20, 192)
    line(128, "留牌", d.get("watch") or a.get("target"), BLUE, 284, 248)
    gear = a.get("items") or review.get("gear") or d.get("gear") or ""
    groups = str(gear).split("  /  ")
    if len(groups) > 2:
        from .engine import UNITS

        tank = next(
            (
                g
                for g in groups[1:]
                if "坦克" in UNITS.get(g.strip().split(" ")[0], {}).get("role", "")
            ),
            groups[1],
        )
        gear = groups[0] + "  /  " + tank
    line(153, "装备", gear, LILAC)
    economy = d.get("economy") or review.get("economy")
    if economy and economy != a.get("status"):
        line(178, "经济", economy, GOLD)
    else:
        line(
            178,
            "上场",
            review.get("formation") or d.get("formation") or d.get("board"),
            GOLD,
        )
    n = d.get("coach") or {}
    if n.get("reply") or a.get("voice"):
        line(202, "主控", n.get("reply") or a["voice"], CYAN)
    elif a.get("next_action"):
        line(202, "下步", a["next_action"], BLUE)
    elif d.get("blue"):
        line(202, "拾取", d.get("loot"), CYAN)
    elif d.get("phase") == "choice":
        line(202, "强化", d.get("perks"), LILAC)
    else:
        line(202, "打法", a.get("advice") or d.get("formation"), BLUE)
    p.line(18, 216, 587, 216)
    if d.get("can_message"):
        p.text(20, 228, "Ctrl + Alt + M   提醒主控", 14, BLUE, True, 233)
        note = "阵容   /   装备   /   经济   /   站位"
        if n:
            note = (
                ("主控已回复" if n.get("reply") else "已送达简报")
                + " · "
                + n.get("topic", "其他")
            )
            if n.get("count"):
                note += f"    {n['count']} 条待回复"
        p.text(272, 228, note, 14, CYAN if n else MUTED, False, 310)
    else:
        p.text(20, 228, d.get("loot") or "离线复盘", 14, MUTED)
    return p.image()
