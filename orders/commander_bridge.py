"""One non-blocking strategic observer per match. No device or director writes."""

import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from commander.core import Commander, identity
from commander.checkpoint import Checkpoint


def route_warning(s, info):
    """Read current carry strength independently of the most numerous chase unit."""
    g = info.get("guide") or {}
    level, target = s.get("level"), g.get("profile")
    if (
        not s.get("route_id")
        or s["route_id"] != g.get("id")
        or target not in (5, 6, 7)
        or level < target
        or s.get("conflicts")
        or s.get("phase") != "prepare"
        or not (
            s.get("commander_level_order")
            or (s["stage"] >= "4-3" and level <= target + 1)
        )
    ):
        return
    carries = [n for n in g.get("carries", []) if n in (g.get("chase") or [])]
    weak = []
    unconfirmed = []
    for name in carries:
        units = [p for p in (s.get("roster") or {}).values() if p.get("name") == name]
        if 0 < len(units) < 3 and all(p.get("stars") == 1 for p in units):
            if all(p.get("confirmed", s.get("roster_verified")) for p in units):
                weak.append(f"{name}{len(units)}张")
            else:
                unconfirmed.append(f"{name}待核")
    if not weak:
        return
    facts = "、".join(weak + unconfirmed)
    if level == target and not (s.get("macro_control") or {}).get("stop_chase"):
        return f"{target}级追三，{facts}。升人口前先比留级搜两星与升人口补位，转向需明确换人、转装和预算。"
    return f"原定{target}级追三，当前{level}级，{facts}。先核实本店和对子，再确认新阵容、转装和升级预算。"


def read_reply(path):
    try:
        with path.open("rb") as f:
            data = f.read(8193)
        if len(data) <= 8192:
            return json.loads(data.decode("utf-8"))
    except (ValueError, OSError, RecursionError):
        return None


class ReplyBox:
    """At most one background read, and only when there is a pending question."""

    def __init__(self, path):
        self.path = path
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="advice")
        self.future = None
        self.next = 0.0

    def poll(self, now):
        if self.future is not None:
            if not self.future.done():
                return None
            result = self.future.result()
            self.future = None
            return result
        if now >= self.next:
            self.next = now + 0.5
            self.future = self.worker.submit(read_reply, self.path)
        return None

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)


def observation(s, info):
    stage, ts = s.get("stage"), s.get("pts")
    hp, lv, gold = s.get("health"), s.get("level"), s.get("gold")
    if (
        s.get("mode") != "normal"
        or not s.get("normal_coordination")
        or s.get("set") not in ("S19", "19", 19)
        or not re.fullmatch(r"[2-9]-[1-7]", stage or "")
        or s.get("own_board") is not True
        or s.get("scout_rank") is not None
        or s.get("phase") not in ("prepare", "combat")
        or any(
            s.get(k)
            for k in (
                "stale",
                "occluded",
                "blocked_view",
                "pending_read",
                "dragging",
                "choice",
                "detail_open",
                "pending_merge",
                "pending_changes",
                "commander_busy",
            )
        )
        or type(ts) not in (float, int)
        or not math.isfinite(ts)
        or type(hp) is not int
        or not 0 < hp <= 100
        or type(lv) is not int
        or not 1 <= lv <= 10
        or type(gold) is not int
        or not 0 <= gold <= 999
    ):
        return
    seconds = s.get("seconds_left")
    if type(seconds) not in (int, float) or not math.isfinite(seconds):
        seconds = None
    roles = {}
    for role in ("carry", "tank"):
        p = info.get(role)
        if p and p.get("name"):
            roles[role] = [
                p["name"],
                p.get("stars"),
                None if p.get("complete") is None else sorted(p["complete"]),
            ]
    worn = sorted(
        [k, p.get("name"), p.get("stars"), sorted(p["gear"])]
        for k, p in (s.get("roster") or {}).items()
        if p.get("gear")
    )
    tray = sorted(str(x) for x in (s.get("items") or []))
    return dict(
        t=ts,
        stage=stage,
        phase=s["phase"],
        status="accepted",
        hp=hp,
        level=lv,
        gold=gold,
        seconds=seconds,
        roles=roles,
        targets=list(info.get("target") or []),
        needs=list(info.get("needs") or []),
        next_goal=((info.get("macro") or {}).get("next") or {}).get("goal"),
        shop=list(s.get("shop") or []),
        seats=s.get("bench_clear_slots"),
        route_id=s.get("route_id"),
        tray=tray,
        holders=[worn, tray],
        augments=sorted(
            c["name"] for c in (s.get("augment_rules") or {}).get("contracts", [])
        ),
    )


class Advice:
    def __init__(self, game=None):
        self.core = Commander(game or uuid4().hex)
        self.enabled = os.getenv("TFT_COMMANDER", "1") != "0"
        self.box = None
        self.active = None
        self.request = None
        self.last_error = None
        self.notice = None
        self.checkpoint = None

    def bind_run(self, folder, start):
        """Called once at observer startup. No filesystem waits in observe()."""
        if (
            not self.enabled
            or type(start) not in (float, int)
            or not math.isfinite(start)
        ):
            return
        self.checkpoint = Checkpoint(folder, start)
        prior = self.checkpoint.load()
        if prior:
            self.core, self.request = prior

    def close(self):
        if self.box:
            self.box.close()
            self.box = None
        if self.checkpoint:
            # A worker reload is not the end of a match.
            self.checkpoint.close()
            self.checkpoint = None
        else:
            self.core.finish()
        self.enabled = False

    def observe(self, s, info, reply=None):
        # Neither an old snapshot nor caller-provided text can inject an execution preference.
        s.pop("commander", None)
        s.pop("stabilize", None)
        if not self.enabled:
            return
        try:
            self._update(s, info, reply)
            if self.checkpoint:
                self.checkpoint.update(self.core, self.request)
                if self.checkpoint.error:
                    s.setdefault("commander", {})["save_error"] = self.checkpoint.error
        except Exception as exc:
            # A malformed optional observation must not stop the game observer or its executor.
            self.last_error = type(exc).__name__
            self.active = None
            s.pop("stabilize", None)
            s["commander"] = dict(error=self.last_error)

    def _update(self, s, info, reply):
        c = self.core
        if (
            s.get("phase") == "result"
            or s.get("health") == 0
            or any(
                s.get(k)
                for k in (
                    "paused",
                    "stop_requested",
                    "user_takeover",
                    "commander_paused",
                )
            )
        ):
            self.active = self.request = self.notice = None
            if c.plan:
                c.close_plan(c.last, "暂停、接管或本局结束")
            c.pair = c.waiting = None
            return
        if s.get("commander_level_order") or s.get("commander_busy"):
            self.active = None
        r = observation(s, info)
        if not r or (c.last and r["t"] <= c.last["t"]):
            return
        now = r["t"]
        count = len(c.events)
        if (
            c.plan
            and not c.plan["answer"]
            and now <= c.plan["expires"]
            and r["stage"] <= c.plan["due"]
        ):
            if reply is None and self.box:
                reply = self.box.poll(now)
            if reply is not None:
                c.reply(reply, now)
        c.observe(r)
        if c.last is not r:
            return
        events = c.events[count:]
        context = dict(game=c.game, t=now)
        warning = route_warning(s, info)
        if warning:
            context["route_warning"] = warning
        if c.waiting:
            context["waiting"] = "倒计时待核"
        if events:
            context["events"] = events
        for e in events:
            if e["kind"] == "预案":
                self.request = e["request"]
            elif e["kind"] in (
                "稳场复核",
                "紧急复核",
                "低血预警",
                "当轮复核",
                "阶段小结",
            ):
                self.active = (e, identity(r), r["gold"], r["hp"])
                self.notice = (r["stage"], now, e["kind"])
        if c.plan:
            context["pending"] = {
                k: c.plan[k] for k in ("id", "due", "issued", "expires")
            }
            context["pending"]["answered"] = bool(c.plan["answer"])
            if not c.plan["answer"]:
                context["pending"]["request"] = self.request
        else:
            self.request = None
        if self.active:
            e, original, gold, hp = self.active
            if (
                r["stage"] != e["stage"]
                or r["phase"] != "prepare"
                or now - e["t"] > 10
                or original != identity(r)
                or gold != r["gold"]
                or hp != r["hp"]
                or (r["seconds"] or 0) <= 5
                or s.get("conflicts")
                or s.get("commander_level_order")
            ):
                self.active = None
            else:
                control = s.get("macro_control") or {}
                floor = max(
                    s.get("reserve") or 0,
                    s.get("commander_floor") or 0,
                    control.get("floor") or 0,
                    control.get("invest_floor") or 0,
                )
                cap = (
                    min(e.get("cap", 0), max(0, gold - floor))
                    if control.get("paid")
                    else 0
                )
                context["review"] = dict(
                    kind=e["kind"],
                    source=e.get("source", "本地规则"),
                    text=e["text"].replace(
                        f"试算上限{e.get('cap')}金，含购牌",
                        f"试算上限{cap}金，含购牌" if cap else "先用现有资源",
                    ),
                    cap=cap,
                )
                # Prefer already validated core gear to a discretionary roll. No new permission.
                if (
                    not warning
                    and e["kind"] != "阶段小结"
                    and s.get("field_verified")
                    and r["roles"]
                ):
                    s["stabilize"] = {
                        p["pos"]: p["name"]
                        for key in r["roles"]
                        if (p := info[key]).get("pos")
                    }
        # Keep only a factual acknowledgement when an intervention invalidated the advice.
        if self.notice and not self.active:
            stage, t, kind = self.notice
            if stage == r["stage"] and r["phase"] == "prepare" and now - t < 4:
                context["notice"] = f"{kind}已完成，局面变化后由主控接续"
            else:
                self.notice = None
        if warning and (
            s.get("commander_level_order")
            or r["stage"] in c.triggers.get(r["stage"][0], [])
        ):
            if context.get("review"):
                context["review"]["text"] = context["review"]["text"] + warning
            elif s.get("commander_level_order") or (
                c.plan and c.plan["issued"] >= now - 4
            ):
                context["notice"] = warning
        if len(context) > 2:
            context["used"] = len(c.triggers.get(r["stage"].split("-")[0], []))
            s["commander"] = context
