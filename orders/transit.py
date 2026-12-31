"""Economic work during autonomous walking in a single-player trial.

An avatar keeps walking after the right button is released. One foreground
actor issues economy inputs and reads receipts while the route is in motion.
"""

from time import perf_counter as clock, monotonic
from math import dist
from copy import deepcopy
from .engine import UNITS, shop_ok, BENCH
from .roster_receipts import buy_delta, review, stable_shop
from .second_trial import bar_length, earned_xp, write_event
from .sweep import detect_loot, waypoints


def resolve(task, s, roster, reserve):
    op = task["op"]
    if type(s.get("gold")) is not int or s["gold"] < reserve:
        return
    if op == "xp":
        if s.get("level") and s["level"] < 10 and s["gold"] >= 4 + reserve:
            return dict(op=op, cost=4, point=(385, 1019))
        return
    if not stable_shop(s.get("shop")):
        return
    if op == "roll":
        if not shop_ok(s["shop"]):
            return
        if s.get("locked") or s["gold"] < 2 + reserve:
            return
        if any(n in s["shop"] for n in task.get("protect", [])):
            return
        return dict(op=op, cost=2, point=(385, 1100))
    if op in ("buy", "star"):
        if set(s["loc"]) != set(roster):
            return
        for name in task.get("names", []):
            if name not in UNITS or name not in s["shop"]:
                continue
            cost = UNITS[name]["cost"]
            if cost > s["gold"] - reserve:
                continue
            pair = [p for p in roster.values() if p["name"] == name and p["stars"] == 1]
            if op == "star" and len(pair) != 2:
                continue
            if len(pair) > 2 or (
                len(pair) == 2
                and (
                    any(p.get("gear") != [] for p in pair)
                    or sum(
                        p["name"] == name and p["stars"] == 2 for p in roster.values()
                    )
                    >= 2
                )
            ):
                continue
            if len(pair) < 2 and not any(k not in roster for k in BENCH):
                continue
            slot = s["shop"].index(name) + 1
            return dict(
                op=op,
                cost=cost,
                name=name,
                slot=slot,
                point=(612 + 216 * (slot - 1), 1065),
            )


def receipt(cmd, roster, a, b, oldbar, newbar):
    if b.get("round") != a.get("round") or not b.get("button") or b.get("dragging"):
        return
    if type(b.get("gold")) is not int or b["gold"] < a["gold"] - cmd["cost"]:
        return
    if cmd["op"] in ("buy", "star"):
        return buy_delta(roster, a, b, cmd["slot"], cmd["name"])
    if (
        cmd["op"] == "roll"
        and stable_shop(b["shop"])
        and "-" not in b["shop"]
        and b["shop"] != a["shop"]
    ):
        if (
            "?" in b["shop"]
            and sum(x != y and y in UNITS for x, y in zip(a["shop"], b["shop"])) < 3
        ):
            return
        return dict(kind="new_shop", shop=b["shop"])
    if cmd["op"] == "xp" and earned_xp(a, b, oldbar, newbar):
        return dict(kind="xp", level=b["level"], xp=b.get("xp"), bar=newbar)


def read_scan(m, s):
    return detect_loot(m.raw, dict(s, obstacles=[]))


def safe(point, scan):
    x, y = point
    return (
        356 <= x <= 1660
        and 150 <= y <= 745
        and not any(dist(point, (u, v)) <= r for u, v, r in scan.get("obstacles", []))
        and not any(dist(point, (d["x"], d["y"])) < 59 for d in scan["drops"])
    )


def choose_path(m, s, scan):
    edges = [d for d in scan["drops"] if d["kind"] == "blue" and d["y"] < 230]
    if edges:
        p = min(edges, key=lambda d: d["y"])
        # An orb on the top rail cannot be approached by extending a ray
        # outside the board. Traverse the rail between two free flanks.
        ends = []
        for side in (-1, 1):
            candidates = [
                [p["x"] + side * dx, y]
                for dx in (135, 190, 245, 300, 360)
                for y in (168, 190, 216)
            ]
            point = next(
                (z for z in candidates if 550 <= z[0] <= 1435 and safe(z, scan)), None
            )
            if point:
                ends.append(point)
        if len(ends) == 2:
            return sorted(
                ends, key=lambda z: dist(z, scan.get("avatar") or [1024, 480])
            )
    points = waypoints(
        m.raw, dict(s, mode="trial", obstacles=[], phase="prepare", choice=None)
    )
    if points and any(safe(p, scan) for p in points):
        return [p for p in points if safe(p, scan)]
    # Some arena skins have little pink floor. Extend the ray past a
    # visible drop. Reject landings on units, pickups and off-board UI.
    start = scan.get("avatar")
    if not start:
        return []
    for drop in sorted(scan["drops"], key=lambda d: dist(start, (d["x"], d["y"]))):
        p = [drop["x"], drop["y"]]
        gap = dist(start, p)
        if gap < 10:
            continue
        for length in (260, 180, 100, 68):
            dest = [round(b + length * (b - a) / gap) for a, b in zip(start, p)]
            if safe(dest, scan):
                return [dest]
    return []


def validate(req):
    spec = req["transit"]
    jobs = deepcopy(spec.get("tasks", []))
    path = deepcopy(spec.get("path", []))
    reserve = spec.get("reserve", 0)
    finish_gear = spec.get("finish_gear", 0)
    if type(finish_gear) is not int or not 0 <= finish_gear <= 8:
        raise ValueError("行进交接的装备事务数无效")
    if (
        type(reserve) is not int
        or reserve < 0
        or not isinstance(jobs, list)
        or len(jobs) > 8
        or not isinstance(path, list)
        or len(path) > 4
        or any(j.get("op") not in ("xp", "roll", "buy", "star") for j in jobs)
        or any(len(p) != 2 or not all(type(t) is int for t in p) for p in path)
    ):
        raise ValueError("试炼移动队列无效")
    if req.get("rolling") or req.get("steps"):
        raise ValueError("本次仅接收行进中的经济任务")
    return jobs, path, reserve


def transit(m, req):
    stage = req["stage"]
    spec = req["transit"]
    jobs, path, reserve = validate(req)
    stream = req.get("batch_id") or req["id"]
    m.w.deadline = monotonic() + 28
    m.w.prev = None
    m.remember(req.get("roster", {}))
    s = m.check()
    if s["round"] == stage and s["detail"].get("name"):
        m.w.click(1460, 895)
        m.w.point(1460, 895)
        m.read(0.14)
        s = m.check()
    if s["round"] != stage or s["detail"].get("name"):
        raise ValueError("需同一关且详情关闭")
    m.show(
        "拾取与经济并行",
        "先指向空地，走动时核对可用金币、升星与新商店。",
        kind="walk",
        caption="等待处理 " + " → ".join(j["op"] for j in jobs),
    )
    log = []

    def emit(event, **kw):
        row = dict(at=clock(), event=event, **kw)
        log.append(row)
        write_event("transit", request=stream, **row)

    start = clock()
    pending = None
    skip = []
    route = 0
    pending_point = None
    goal_since = 0
    leg_start = None
    leg_limit = 2.65
    moving = False
    manual = bool(path)
    auto = not manual
    empty_frames = 0
    prev = None
    fired = 0
    last_loc = None
    failed = []
    last_frame = -1
    first = m.check()
    scan = read_scan(m, first)
    emit(
        "open",
        tasks=jobs,
        stage=stage,
        avatar=scan["avatar"],
        drops=scan["drops"],
        gold=first["gold"],
        shop=first["shop"],
        roster=m.roster,
    )
    planner = m.pool.submit(m.parallel_hint, m.raw, first, deepcopy(m.roster))
    m.update_gear()
    reported = False
    while clock() - start < 18:
        last_loc = set(s["loc"])
        s = m.check()
        if s["round"] != stage or s["detail"].get("name"):
            raise ValueError("回合或详情变化")
        if m.w.last_frame <= last_frame:
            continue
        last_frame = m.w.last_frame
        scan = read_scan(m, s)
        now = clock()
        avatar = scan.get("avatar")
        emit(
            "frame",
            pts=last_frame,
            avatar=avatar,
            loc=sorted(s["loc"]),
            drops=scan["drops"],
            gold=s["gold"],
            level=s["level"],
            xp=s["xp"],
            shop=s["shop"],
        )
        if scan["drops"]:
            empty_frames = 0
        else:
            empty_frames += 1
        if planner.done():
            if not reported:
                emit(
                    "background_ready",
                    elapsed_ms=round((now - start) * 1000),
                    ok=planner.exception() is None,
                )
                reported = True
        if pending:
            cmd, a, bar, when = pending
            result = receipt(cmd, m.roster, a, s, bar, bar_length(m.raw))
            if result and result == prev:
                if result.get("roster") is not None:
                    m.roster = result["roster"]
                    m.keep()
                emit(
                    "confirmed",
                    op=cmd["op"],
                    name=cmd.get("name"),
                    evidence=result,
                    avatar=avatar,
                    gold=s["gold"],
                    ms=round((now - when) * 1000, 1),
                )
                pending = None
                prev = None
                jobs.pop(0)
                m.update_gear()
            elif now - when > 2.8:
                emit("unresolved", op=cmd["op"], gold=s["gold"], avatar=avatar)
                failed = jobs
                jobs = []
                pending = None
            else:
                prev = result
                # The previous economic input is pending. Navigation is still
                # safe on an unobstructed tile. Do not repeat the purchase.
        if pending_point:
            if avatar and leg_start and dist(leg_start, avatar) > 23:
                moving = True
            if (
                (avatar and dist(avatar, pending_point) < 60 and now - goal_since > 0.2)
                or now - goal_since > leg_limit
                or (not moving and avatar and leg_start and now - goal_since > 0.72)
                or (auto and empty_frames >= 4 and now - goal_since > 0.45)
            ):
                emit(
                    "leg_end",
                    avatar=avatar,
                    elapsed=round(now - goal_since, 3),
                    moving=moving,
                )
                pending_point = None
                m.update_gear()
        if not pending_point and route < 4:
            if auto and scan["drops"] and not path:
                path = choose_path(m, s, scan)
            if auto and empty_frames >= 4:
                path = []
            if path:
                point = path.pop(0)
                if not safe(point, scan):
                    emit("blocked_waypoint", point=point)
                    if manual and path:
                        continue
                    path = []
                else:
                    m.w.click(*point, right=True)
                    goal_since = clock()
                    leg_start = avatar
                    leg_limit = (
                        min(5.5, 0.48 + dist(avatar, point) / 165) if avatar else 1.1
                    )
                    moving = False
                    pending_point = point
                    route += 1
                    emit(
                        "walk",
                        point=point,
                        avatar=avatar,
                        press=m.w.clicks[-1],
                        drops=scan["drops"],
                    )
                    continue
        if pending or (pending_point and not moving):
            continue
        # A vetoed refresh must not make the wanted purchase wait for the
        # entire walk. Keep the order of the remaining economic actions.
        while (
            jobs
            and jobs[0]["op"] == "roll"
            and any(n in s["shop"] for n in jobs[0].get("protect", ()))
        ):
            emit("preserve_shop", shop=s["shop"])
            skip.append(jobs.pop(0))
        if jobs and (
            pending_point
            or route
            or manual
            or (auto and not scan["drops"] and empty_frames >= 3)
        ):
            cmd = resolve(jobs[0], s, m.roster, reserve)
            if cmd:
                bar = bar_length(m.raw)
                m.w.click(*cmd["point"])
                when = m.w.clicks[-1]
                m.w.point(1460, 895)
                emit(
                    "input",
                    op=cmd["op"],
                    press=when,
                    avatar=avatar,
                    leg=route if pending_point else None,
                    name=cmd.get("name"),
                    level=s["level"],
                    xp=s["xp"],
                    gold=s["gold"],
                    shop=s["shop"],
                )
                pending = (cmd, deepcopy(s), bar, when)
                fired += 1
                continue
            if not pending_point and not path and (manual or empty_frames >= 4):
                skip.append(jobs.pop(0))
                continue
        if (
            not pending
            and not jobs
            and not failed
            and (spec.get("follow") or spec.get("finish_gear"))
            and not path
            and fired
            and not scan["drops"]
            and empty_frames >= 3
        ):
            break
        if (
            not pending_point
            and not path
            and not jobs
            and (not auto or empty_frames >= 4)
        ):
            break
        if not pending_point and (
            route >= 4 or (auto and scan["drops"] and not path and now - start > 1.6)
        ):
            break
    checks = review(m.roster, s["loc"], previous=last_loc)
    result = dict(
        fired=fired,
        confirmed=sum(r["event"] == "confirmed" for r in log),
        remaining=jobs,
        skipped=skip,
        unverified=failed,
        route=route,
        checks=checks,
        gold=s["gold"],
        drops=scan["drops"],
        roster=m.roster,
    )
    emit("end", **result)
    m.show(
        "移动队列 · 已确认 " + str(result["confirmed"]) + "/" + str(fired),
        "未知格位 " + "、".join(checks["check"])
        if checks["check"]
        else "已知棋子与星级沿用本局记录，无须逐个开详情。",
        caption="本次走位 " + str(route) + " 段",
    )
    return result
