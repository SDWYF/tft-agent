"""Local-only CLI: read one JSON task and write the trace to stdout."""

from pathlib import Path
import argparse
import json
import sys

from .engine import FIELDS, run


def loads(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("JSON 字段重复 " + key)
            result[key] = value
        return result

    def invalid(value):
        raise ValueError("非法 JSON 数值 " + value)

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def stream(source):
    from .feedback import Controller

    controller = Controller(loads(next(source, b"").decode("utf-8")))
    result = controller.advance()
    while result["status"] in ("issue", "wait"):
        print(json.dumps(result, ensure_ascii=False), flush=True)
        raw = next(source, None)
        result = controller.advance(loads(raw.decode("utf-8")) if raw else None)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 2 if result["status"] == "blocked" else 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="S19 本地指令实验，仅读取 JSON，不控制游戏")
    subs = p.add_subparsers(dest="cmd", required=True)
    subs.add_parser("list", help="列出动作名与必需参数")
    r = subs.add_parser("run", help="从 UTF-8 文件或者标准输入执行离线场景")
    r.add_argument("path", help="JSON 路径或 -")
    r.add_argument("--trace", action="store_true", help="输出简短步骤")
    a = subs.add_parser("audit", help="核验逐帧商店与金币，不推断完整棋盘")
    a.add_argument("path", help="录像观测 JSON 路径或 -")
    a = subs.add_parser("stream", help="逐条输出建议，等待外部逐帧回执")
    a.add_argument("path", nargs="?", default="-", help="JSONL 路径，默认标准输入")
    a = subs.add_parser("rounds", help="按多个离线阶段的独立快照运行自动策略")
    a.add_argument("path", help="多阶段 JSON 路径或 -")
    d = subs.add_parser("demo", help="运行项目随附的离线例子")
    d.add_argument(
        "case",
        choices=["search", "auto", "failure", "formation", "rounds"],
        default="search",
        nargs="?",
    )
    d.add_argument("--json", action="store_true")
    args = p.parse_args()
    if args.cmd == "list":
        print(json.dumps({k: v.split() for k, v in FIELDS.items()}, ensure_ascii=False, indent=2))
        return 0
    path = (
        str(Path(__file__).parent / "examples" / (args.case + ".json"))
        if args.cmd == "demo"
        else args.path
    )
    try:
        if args.cmd == "stream":
            if path == "-":
                return stream(sys.stdin.buffer)
            with Path(path).open("rb") as source:
                return stream(source)
        raw = (
            sys.stdin.buffer.read().decode("utf-8")
            if path == "-"
            else Path(path).read_text(encoding="utf-8")
        )
        if args.cmd == "rounds" or args.cmd == "demo" and args.case == "rounds":
            from .rounds import play

            result = play(loads(raw))
            if args.cmd == "demo" and not args.json:
                for w in result["windows"]:
                    print(
                        w["round"],
                        w["phase"],
                        w["steps"],
                        "步",
                        f"{w['start']}→{w['state']['gold']}金" if "state" in w else "",
                        w.get("reason", "只观察"),
                    )
                print(result["status"], result["reason"], "已确认", result["confirmed_steps"], "步")
                return 2 if result["status"] == "blocked" else 0
        elif args.cmd == "audit":
            from .feedback import audit

            result = audit(loads(raw))
        else:
            result = run(loads(raw))
    except (OSError, ValueError, RecursionError) as e:
        print(json.dumps(dict(status="blocked", reason=str(e)), ensure_ascii=False))
        return 2
    if (
        args.cmd in ("audit", "rounds")
        or args.cmd == "run"
        and not args.trace
        or args.cmd == "demo"
        and args.json
    ):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("离线场景", Path(path).name)
        for row in result["log"]:
            c = row["command"]
            desc = " ".join(
                f"{k}={v}" for k, v in c.items() if k not in {"reason", "op", "id", "round", "rev"}
            )
            print(
                f"{row['step']:02}  {c['op']} {desc}  {row['gold_before']}→{row['gold_observed']}金  {row['receipt']}  {c.get('reason', '')}"
            )
        s = result["state"]
        print(result["status"], result["reason"])
        if not result["log"]:
            return 2 if result["status"] == "blocked" else 0
        print(
            "已确认状态",
            s.get("round"),
            f"{s.get('level')}级",
            f"{s.get('gold')}金",
            "版本",
            s.get("rev"),
        )
        for cell, piece in s.get("pieces", {}).items():
            print(cell, piece["name"], str(piece["stars"]) + "星", *piece["gear"])
    return 2 if result["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
