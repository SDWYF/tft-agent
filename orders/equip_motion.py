"""Deterministic offline drag proposals. No OS, pointer, keyboard, or window APIs."""

from __future__ import annotations

from math import ceil, dist, isfinite
from .tray_feedback import known


def _xy(point):
    return (
        isinstance(point, (tuple, list))
        and len(point) == 2
        and all(type(x) is int for x in point)
        and 69 <= point[0] < 2048
        and 0 <= point[1] < 1152
    )


def trajectory(slot, target_xy, *, fps=30, profile="standard"):
    """Compile geometry only. Caller uses compile_motion for state and safety checks.

    Frame-count minima keep the start and destination visible for several ticks.
    The 110/240/90 ms profile is an engineering hypothesis from the trial runner.
    No control backend or claim about the game's actual drag threshold.
    """
    if profile not in ("standard", "trial"):
        raise ValueError("未知拖动配置")
    if type(fps) is not int or not 15 <= fps <= 240:
        raise ValueError("帧率需在15至240之间")
    if type(slot) is not int or not 1 <= slot <= 10 or not _xy(target_xy):
        raise ValueError("未核实的槽位或终点")
    source = (34, 302 + 57 * (slot - 1))
    dest = tuple(target_xy)
    length = dist(source, dest)
    if length <= 64:
        raise ValueError("目标与装备栏过近")
    steps = []

    def point(frame, kind, where):
        steps.append(
            dict(
                frame=frame,
                at_ms=round(frame * 1000 / fps, 3),
                kind=kind,
                xy=list(where),
            )
        )

    point(0, "source", source)
    point(1, "press", source)
    if profile == "trial":
        # Replay Match.drag's 110ms hold, 15 * 16ms interpolation, 90ms
        # end dwell. More than one motion event can share a capture frame.
        def timed(ms, kind, xy):
            point(1 + round(ms * fps / 1000), kind, xy)
            steps[-1]["at_ms"] = round(steps[1]["at_ms"] + ms, 3)

        for i in range(1, 16):
            xy = tuple(round(a + (b - a) * i / 15) for a, b in zip(source, dest))
            timed(110 + 16 * (i - 1), "land" if i == 15 else "move", xy)
        timed(350, "settle", dest)
        timed(440, "release", dest)
        return dict(
            steps=steps,
            fps=fps,
            duration_ms=steps[-1]["at_ms"],
            source=list(source),
            target_xy=list(dest),
            coordinate_space=[2048, 1152],
            profile=profile,
            read_only=True,
        )
    held = max(2, ceil(0.11 * fps))
    point(1 + held, "hold", source)
    # Leave the tray horizontally, avoiding adjacent slots on diagonal drops.
    edge = (min(dest[0], source[0] + 48), source[1])
    point(2 + held, "cross", edge)
    n = max(4, ceil(0.24 * fps))
    for k in range(1, n + 1):
        p = tuple(round(a + (b - a) * k / n) for a, b in zip(edge, dest))
        point(2 + held + k, "land" if k == n else "move", p)
    frame = 2 + held + n + max(2, ceil(0.09 * fps))
    point(frame, "settle", dest)
    point(frame + 1, "release", dest)
    return dict(
        steps=steps,
        fps=fps,
        duration_ms=steps[-1]["at_ms"],
        source=list(source),
        target_xy=list(dest),
        coordinate_space=[2048, 1152],
        read_only=True,
    )


def _validate(s, job, xy, duration):
    if not s.get("stage") or s.get("phase") != "prepare":
        return "仅在已确认的备战期编译固定坐标"
    if s.get("health") == 0 or s.get("own_board") is False or s.get("focused") is False:
        return "非己方有效棋盘"
    if s.get("mode") == "trial" and (
        s.get("button") is not True or s.get("own_board") is not True
    ):
        return "缺少试炼备战与己方视角证据"
    if s.get("scout_rank") is not None or s.get("is_scouting") or s.get("carousel"):
        return "棋盘视角已切换"
    if any(
        s.get(k)
        for k in (
            "cancelled",
            "canceled",
            "user_cancelled",
            "paused",
            "stop_requested",
            "stale",
            "occluded",
            "blocked_view",
            "pending_merge",
            "pending_changes",
            "selected",
            "detail_open",
            "menu",
            "offers",
            "choice",
            "pending_read",
            "blocked_by_user",
            "user_takeover",
        )
    ):
        return "已取消或观测待核"
    age = s.get("age_ms", 0)
    if type(age) not in (int, float) or not isfinite(age) or not 0 <= age <= 360:
        return "观测过期"
    left = s.get("seconds_left")
    if (left is None and s.get("clock_required")) or (
        left is not None
        and (
            type(left) not in (float, int)
            or not isfinite(left)
            or left < duration / 1000 + 1.2
        )
    ):
        return "剩余时间不足或未知"
    if not _xy(xy) or not 335 <= xy[0] <= 1670 or not 300 <= xy[1] <= 865:
        return "缺少经核实的持有人位置"
    if job.get("kind") != "equip" or "equip" in (s.get("blocked") or ()):
        return "当前不能配装"
    pos = job.get("pos")
    target = (s.get("roster") or {}).get(pos) if isinstance(pos, str) else None
    if (
        not isinstance(target, dict)
        or not target.get("confirmed", True)
        or not job.get("confirmed", True)
        or not known(job.get("target"))
        or target.get("name") != job.get("target")
        or type(job.get("stars")) is not int
        or not 1 <= job["stars"] <= 4
        or type(target.get("stars")) is not int
        or target.get("stars") != job["stars"]
        or not isinstance(job.get("expected_gear"), list)
        or any(not known(g) for g in job["expected_gear"])
        or pos in (s.get("blocked_cells") or ())
        or target.get("gear") != job["expected_gear"]
    ):
        return "持有人、星级或已有装备变化"
    slots = job.get("slots") or []
    use = job.get("use") or []
    items = s.get("items") or []
    if (
        not isinstance(slots, (tuple, list))
        or not isinstance(use, (tuple, list))
        or not slots
        or len(slots) != len(use)
        or len(slots) > 2
        or any(
            type(i) is not int
            or not 1 <= i <= min(len(items), 10)
            or not known(n)
            or items[i - 1] != n
            for i, n in zip(slots, use)
        )
        or len(slots) != len(set(slots))
    ):
        return "来源格或装备已变化"
    if set(slots).intersection(s.get("rejected_slots") or ()):
        return "来源槽暂缓"
    return None


def _point(s, job, xy):
    return xy if xy is not None else (s.get("target_points") or {}).get(job.get("pos"))


def compile_motion(state, job, *, target_xy=None, fps=30):
    """Only the first component is compiled. Never replay a second stale slot."""

    def reject(why):
        return dict(ready=False, reason=why, read_only=True, steps=[], duration_ms=0)

    xy = _point(state, job, target_xy)
    why = _validate(state, job, xy, 0)
    if why:
        return reject(why)
    try:
        plan = trajectory(
            job["slots"][0],
            xy,
            fps=fps,
            profile="trial" if state.get("mode") == "trial" else "standard",
        )
    except ValueError as e:
        return reject(str(e))
    why = _validate(state, job, xy, plan["duration_ms"])
    if why:
        return reject(why)
    evidence = {
        k: job.get(k)
        for k in ("kind", "pos", "target", "stars", "confirmed")
        if k in job
    }
    for k in ("slots", "use", "expected_gear"):
        evidence[k] = list(job[k])
    return dict(
        plan,
        ready=True,
        reason="仅演算一件装备，释放后重新核验来源与持有人",
        stage=state["stage"],
        mode=state.get("mode"),
        slot=job["slots"][0],
        item=job["use"][0],
        job=evidence,
        phase=state["phase"],
        reobserve=True,
    )


def checkpoint(plan, state, step, *, target_xy=None, feedback=None, receipt=None):
    """Revalidate one tick; a visual preview never grants authority to click."""

    def result(status, note):
        return dict(
            status=status,
            reason=note,
            read_only=True,
            allow_followup_click=False,
            proceed=status == "continue",
        )

    if (
        not plan.get("ready")
        or type(step) is not int
        or not 0 <= step < len(plan["steps"])
    ):
        return result("abort", "无有效轨迹")
    if any(
        state.get(k)
        for k in (
            "cancelled",
            "canceled",
            "user_cancelled",
            "paused",
            "stop_requested",
            "user_takeover",
        )
    ):
        return result("abort", "操作已取消")
    if (
        state.get("stage") != plan["stage"]
        or state.get("phase") != plan["phase"]
        or state.get("mode") != plan.get("mode")
    ):
        return result("abort", "回合或阶段已变")
    if receipt:
        return result("verify_recipient", "装备栏发生变化，不重拖，核实持有人")
    if feedback:
        if plan["slot"] in (feedback.get("rejected_slots") or ()) or plan[
            "slot"
        ] == feedback.get("rejected_slot"):
            return result("abort", "同槽暂停")
        # A different slot's cooldown must not block an unrelated fresh plan.
        # Unresolved active work still owns the whole tray until checked.
        if feedback.get("slot") not in (None, plan["slot"]):
            if feedback.get("hold"):
                return result("wait", "上一件装备反馈未结束")
            feedback = None
    if feedback:
        if feedback.get("item") not in (None, plan["item"]):
            return result("abort", "原槽物品已变化")
        if feedback.get("status") in (
            "source_only",
            "returned",
            "expired_preview",
            "no_change",
            "preparation_only",
            "uncertain",
        ):
            return result("abort", "来源提示或退回，禁止补点")
        if feedback.get("status") == "target_preview":
            return result("verify_preview", "核实目标头像与合成结果，禁止盲点")
        if feedback.get("hold"):
            return result("wait", "反馈待核实")
    job = plan["job"]
    xy = _point(state, job, target_xy)
    remaining = plan["duration_ms"] - plan["steps"][step]["at_ms"]
    why = _validate(state, job, xy, remaining)
    if why:
        return result("abort", why)
    if dist(xy, plan["target_xy"]) > 8:
        return result("abort", "持有人移动，重读位置")
    return result("continue", "当前检查点一致")
