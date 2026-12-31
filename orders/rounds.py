"""Replay a sequence of independently confirmed phase snapshots, offline only."""

from .engine import Guard, Session, number, require
import tft


def play(scenario):
    require(
        isinstance(scenario, dict) and scenario.keys() == {"goal", "windows"},
        "需要目标和阶段快照列表",
    )
    windows = scenario["windows"]
    require(isinstance(windows, list) and 1 <= len(windows) <= 300, "阶段快照数量无效")
    agenda = list(tft.tab()["schedule"])
    summary = []
    seen = set()
    previous = -1
    last_rev = -1

    def result(status, reason):
        return dict(
            status=status,
            reason=reason,
            windows=summary,
            confirmed_steps=sum(row["steps"] for row in summary),
        )

    try:
        for window in windows:
            require(
                isinstance(window, dict)
                and "state" in window
                and window.keys() <= {"state", "shops", "fault"},
                "每个阶段只能提供局面和模拟反馈",
            )
            session = Session(dict(window, goal=scenario["goal"]))
            state = session.state
            stage = state.get("round")
            phase = state.get("phase")
            require(stage in agenda and agenda.index(stage) >= previous, "回合未知或发生倒退")
            require(isinstance(phase, str) and (stage, phase) not in seen, "同一阶段不能重复启动")
            require((stage, "combat") not in seen or phase == "result", "本回合已进入战斗")
            require(
                (stage, "prepare") not in seen or phase in ("combat", "result"), "本回合已完成准备"
            )
            require(
                state.get("game") == "TFT"
                and number(state.get("set"), 19, 19)
                and state.get("mode") == "Standard19",
                "游戏、赛季或模式不符",
            )
            require(number(state.get("rev")) and state["rev"] > last_rev, "阶段快照版本过旧")
            require(
                state.get("confirmed") is True
                and state.get("stale", False) is False
                and state.get("unknowns", []) == [],
                "新阶段局面未核实",
            )
            require(state.get("stop_requested", False) is False, "请求中止整段演示")
            require(
                phase == "result" or "hp" not in state or number(state["hp"], 1, 1000),
                "血量未知或已被淘汰",
            )
            previous = agenda.index(stage)
            seen.add((stage, phase))
            last_rev = state["rev"]
            row = dict(round=stage, phase=phase, steps=0, start=state.get("gold"))
            if phase in ("combat", "result"):
                row["status"] = "observe"
                summary.append(row)
                if phase == "result":
                    return result("done", "已看到结算，结束演示")
                continue
            if phase == "carousel":
                require(tft.tab()["schedule"][stage] == "Carousel", "选秀与本地回合表不符")
            if phase == "augment":
                require(tft.tab()["schedule"][stage] == "Augment", "强化与本地回合表不符")
            out = session.execute()
            confirmed = sum(e["receipt"] == "confirmed" for e in out["log"])
            row.update(steps=confirmed, **out)
            summary.append(row)
            if out["status"] == "blocked":
                return result("blocked", out["reason"])
            if phase in ("augment", "armory", "carousel") and not confirmed:
                return result("stopped", out["reason"])
            last_rev = out["state"]["rev"]
    except (Guard, ValueError, TypeError) as exc:
        return result("blocked", str(exc))
    return result("stopped", "已用完输入快照，等待下一阶段")
