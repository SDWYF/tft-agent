"""Run from project root: python -B -m commander.replay"""

import argparse
from collections import Counter
import json
from pathlib import Path

from .core import Commander

BASE = Path(__file__).resolve().parent
OUT = BASE / "outputs"
GAMES = ("normal07", "normal08")


def run(data, replies=(), until=None):
    # Preserve v0.1 sample IDs and the unthrottled comparison baseline.
    c = Commander(data["game"], stage_limit=None)
    pending = sorted(replies, key=lambda a: a["at"], reverse=True)
    rejected = 0
    for r in data["samples"]:
        if until is not None and r["t"] > until:
            break
        while pending and pending[-1]["at"] < r["t"]:
            answer = pending.pop()
            if not c.reply(answer, now=answer["at"]):
                rejected += 1
        c.observe(r)
        while pending and pending[-1]["at"] == r["t"]:
            if not c.reply(pending.pop(), now=r["t"]):
                rejected += 1
    if until is None:
        c.finish()
        rejected += len(pending)
    else:
        while pending and pending[-1]["at"] <= until:
            answer = pending.pop()
            if not c.reply(answer, now=answer["at"]):
                rejected += 1
    return c, rejected


def stamp(t):
    return f"{int(t // 60):02d}:{t % 60:05.2f}"


def dump(name, data):
    (OUT / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def report(sessions, suffix):
    lines = [
        "# 离线军师复盘",
        "",
        "仅回放历史记录。每个建议只使用截至该时点的样本。表中的金额是试算上限，不代表实际花费。",
        "“重算”表示关键条件已变化，原预案中的具体意见不再沿用。后续血量属于原对局，不能归因于军师。",
        "",
    ]
    for data, c, rejected in sessions:
        stats = data["stats"]
        counts = Counter(x["kind"] for x in c.events)
        filled = Counter(
            k for r in data["samples"] if r["status"] == "accepted" for k in r["filled"]
        )
        used = sum(e.get("source") == "会话意见" for e in c.events)
        total = len(data["samples"])
        lines += [
            f"## {c.game}",
            "",
            f"读取 {stats['events']} 条日志，抽取 {total} 帧，通过 {stats['accepted']} 帧。"
            f"其中录像补血量 {filled['hp']} 帧、补等级 {filled['level']} 帧。"
            f"建立 {len(c.history)} 个备战检查点。",
            "",
            " · ".join(f"{k} {v}" for k, v in counts.items()),
            "",
            f"会话示例采纳 {used} 次，格式、时间或归属不合的回复 {rejected} 条。",
            "",
            "| 录像时间 | 回合 | 等级 / 血量 / 金币 | 判断 | 依据与建议 |",
            "|---|---|---|---|---|",
        ]
        points = {p["t"]: p for p in c.history}
        for e in c.events:
            p = points.get(e["t"])
            state = f"{p['level']} / {p['hp']} / {p['gold']}" if p else "—"
            text = e["text"].replace("|", "／").replace("\n", " ")
            src = " · " + e["source"] if "source" in e else ""
            lines.append(
                f"| {stamp(e['t'])} | {e['stage']} | {state} | {e['kind']}{src} | {text} |"
            )
        lines.append("")
        dump(
            c.game + suffix + ".trace.json",
            dict(memory=c.history, events=c.events, rejected=rejected),
        )
    (OUT / ("复盘" + suffix + ".md")).write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--replies", type=Path, help="本地研判 JSON 数组，按模拟录像时间送达"
    )
    parser.add_argument("--ask", choices=GAMES)
    parser.add_argument("--until", type=float, help="仅查看截至录像第几秒的待研判问题")
    args = parser.parse_args()
    if bool(args.ask) != (args.until is not None):
        parser.error("--ask 和 --until 需要同时使用")
    replies = (
        json.loads(args.replies.read_text(encoding="utf-8")) if args.replies else []
    )
    if not isinstance(replies, list) or any(
        not isinstance(x, dict)
        or x.get("game") not in GAMES
        or type(x.get("at")) not in (float, int)
        for x in replies
    ):
        parser.error("回复数组需要有效的 game 和 at")
    sessions = []
    for game in (args.ask,) if args.ask else GAMES:
        data = json.loads((OUT / (game + ".json")).read_text(encoding="utf-8"))
        if data["game"] != game:
            raise ValueError("对局编号不符")
        c, rejected = run(data, [x for x in replies if x["game"] == game], args.until)
        if args.ask:
            ticket = next(
                (
                    x
                    for x in reversed(c.events)
                    if c.plan
                    and not c.plan["answer"]
                    and args.until <= c.plan["expires"]
                    and x["kind"] == "预案"
                    and x["id"] == c.plan["id"]
                ),
                None,
            )
            print(
                json.dumps(ticket, ensure_ascii=False, indent=2)
                if ticket
                else "没有待研判计划"
            )
            return
        print(
            game,
            len(c.history),
            dict(Counter(e["kind"] for e in c.events)),
            "拒收",
            rejected,
        )
        sessions.append((data, c, rejected))
    report(sessions, "含会话意见" if args.replies else "")


if __name__ == "__main__":
    main()
