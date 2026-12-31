"""Read-only drag feedback. Pixel evidence never confirms the recipient or emits inputs."""

from __future__ import annotations

from collections import deque
from math import dist, isfinite
import cv2
import numpy as np

from .tray_feedback import known, shifted

RETURN_TOOLS = frozenset(("金制装备拆卸器", "装备重铸器"))


def retained_growth(before, after, idx):
    """Some tools remain on the tray when the result animates back onto it."""
    return (
        0 <= idx < len(before) < len(after) <= 10
        and before[idx] in RETURN_TOOLS
        and tuple(after[: len(before)]) == tuple(before)
    )


def _gold_edge(tile, top):
    """Short gold edge over a dark teal tooltip; ignore its item icon/text."""
    rows = tile.mean(axis=1, dtype=np.float32)
    b, g, r = rows[: 5 if top else 32].T
    hits = np.flatnonzero((g > 62) & (g < 149) & (r - b > 10) & (b < 100) & (r > g - 7))
    for y in hits:
        area = rows[y + 4 : y + 9]
        if area[:, 2].mean() < 22 and area[:, 0].mean() < 44 and area.mean() < 34:
            return True
    return False


def _cue(top, source):
    if _gold_edge(top, True):
        return "target_preview"
    if _gold_edge(source, False):
        return "source_only"
    return "uncertain"


def cue(frame, y):
    """The action's y coordinate always uses 2048x1152. Resample two small bands."""
    if (
        not isinstance(frame, np.ndarray)
        or frame.ndim != 3
        or frame.shape[2] != 3
        or frame.dtype != np.uint8
    ):
        return "uncertain"
    h, w = frame.shape[:2]
    if (w, h) not in ((1920, 1080), (2048, 1152), (2560, 1440)) or not 278 <= y <= 846:
        return "uncertain"

    def area(x, y, x2, y2):
        f = frame[
            round(y * h / 1080) : round(y2 * h / 1080),
            round(x * w / 1920) : round(x2 * w / 1920),
        ]
        return (
            f
            if w == 1920
            else cv2.resize(f, (x2 - x, y2 - y), interpolation=cv2.INTER_AREA)
        )

    base = round(y * 1080 / 1152)
    return _cue(area(94, 0, 403, 14), area(180, base - 56, 463, base - 11))


def slot_of(a):
    if not (
        isinstance(a, (list, tuple))
        and len(a) == 4
        and all(type(v) is int for v in a)
        and 0 <= a[0] < 69
        and 69 <= a[2] < 2048
        and 0 < a[3] < 1152
    ):
        return None
    i = round((a[1] - 300) / 58)
    return i if 0 <= i < 10 and abs(a[1] - 300 - i * 58) <= 22 else None


class EquipFeedback:
    """One stream per match. Pass the receipt from TrayEvidence on the same frame.

    hold blocks a second gear action only while current evidence is pending.
    rejected_slot is one-based and should filter only jobs using that source.
    Queue advice never certifies the unit or issues a mouse/key event.
    """

    def __init__(self):
        self.stage = None
        self.when = None
        self.history = deque(maxlen=64)
        self.active = None
        self.failures = {}
        self.rejected = {}
        self.combat_only = set()
        self.recent = None
        # A possible held item may outlive the round. Never carry a decision
        # or an input lock across a stage change, just the unverified identity.
        self.cursor_watch = None

    def _clear(self):
        self.active = None
        self.recent = None
        self.failures.clear()
        self.rejected.clear()
        self.combat_only.clear()
        self.history.clear()

    def _item(self, items, idx):
        return items[idx] if idx < len(items) and known(items[idx]) else None

    def _snapshot(self, items, ms):
        # Preview text can cover the source and first two icons. Carry forward
        # only a compatible, recent, directly observed identity for each hole.
        if "?" not in items:
            return items
        filled = list(items)
        for t, before, _ in reversed(self.history):
            if ms - t > 12500 or len(before) != len(items):
                break
            if any(known(a) and known(b) and a != b for a, b in zip(filled, before)):
                break
            filled = [b if a == "?" and known(b) else a for a, b in zip(filled, before)]
            if "?" not in filled:
                break
        return tuple(filled)

    def _begin(self, idx, act, ms, items):
        # A direct drop can reach the reader before the operator's note.
        old = self._snapshot(items, ms)
        for t, _, before in reversed(self.history):
            if ms - t > 1200:
                break
            if shifted(before, items, idx) or retained_growth(before, items, idx):
                old = before
                break
        self.active = dict(
            start=ms,
            slot=idx + 1,
            item=self._item(old, idx),
            old=old,
            xy=act[2:],
            y=act[1],
            seen=None,
            observations=0,
            preview=False,
            clicked=None,
            lost=None,
            back_since=None,
        )
        self.recent = None

    def _remember(self, result, ms, ttl):
        self.recent = (ms + ttl, result)
        self.active = None
        return result

    def _result(self, p, ms, status, note, hold=False):
        return dict(
            status=status,
            slot=p["slot"],
            item=p["item"],
            elapsed_ms=round(ms - p["start"]),
            note=note,
            hold=hold,
            target_verified=False,
            rejected_slot=None,
            until_ms=None,
            rejected_slots=sorted(self.rejected),
        )

    def _blocked(self, p, ms, status, note):
        idx = p["slot"] - 1
        if not p["item"]:
            return self._remember(self._result(p, ms, status, note), ms, 900)
        key = (p["slot"], p["item"])
        n = self.failures[key] = self.failures.get(key, 0) + 1
        # The second identical failure yields the tray to other independent jobs.
        delay = 18000 if n >= 2 or status == "returned" else 4200
        until = ms + delay
        self.rejected[idx + 1] = (p["item"], until)
        if status == "preparation_only":
            self.combat_only.add(p["slot"])
        r = self._result(p, ms, status, note)
        r.update(rejected_slot=idx + 1, until_ms=until, attempts=n, blocked_at_ms=ms)
        return self._remember(r, ms, min(delay, 1800))

    def observe(
        self,
        frame,
        action,
        stage,
        ms,
        items,
        *,
        receipt=None,
        visible=True,
        phase=None,
        in_motion=False,
        avatar=None,
        cursor_clear=False,
    ):
        previous = self.when
        result = self._observe(
            frame,
            action,
            stage,
            ms,
            items,
            receipt=receipt,
            visible=visible,
            phase=phase,
            in_motion=in_motion,
        )
        if previous == self.when:
            return result
        if receipt or cursor_clear or slot_of(action) is not None:
            self.cursor_watch = None
        if not stage or not visible or in_motion:
            return result
        tray = tuple(items or ())
        watch = self.cursor_watch
        if watch and (ms > watch["expires"] or phase == "result"):
            self.cursor_watch = watch = None
        if (
            not watch
            and result
            and result.get("status") == "uncertain"
            and not cursor_clear
            and result.get("item")
            and result["item"] == self._item(tray, result["slot"] - 1)
            and result.get("blocked_at_ms") == ms
        ):
            watch = self.cursor_watch = dict(
                slot=result["slot"],
                item=result["item"],
                start=ms,
                old=tray,
                expires=ms + 125000,
                until=ms + 2400,
                stage=stage,
                walk=None,
                alerted=False,
                changed=None,
            )
        if not watch:
            return result
        if stage != watch["stage"]:
            watch.update(stage=stage, until=0, walk=None, changed=None)
        idx = watch["slot"] - 1
        if shifted(watch["old"], tray, idx):
            # The click can arrive after the icon disappeared in an earlier
            # frame. Do not attribute it to the original proposed recipient.
            if watch["changed"] is None:
                watch["changed"] = ms
            elif ms - watch["changed"] >= 350:
                self.cursor_watch = None
                return self._result(
                    watch,
                    ms,
                    "delayed_shift",
                    "先前未决装备延后离栏，重新核对实际持有人和棋盘",
                    True,
                )
            return result
        watch["changed"] = None
        if tray != watch["old"]:
            if "?" not in tray and tray:
                self.cursor_watch = None
            return result
        valid_xy = (
            isinstance(avatar, (list, tuple))
            and len(avatar) == 2
            and all(type(v) in (int, float) and isfinite(v) for v in avatar)
        )
        if valid_xy:
            walk = watch["walk"]
            if walk:
                duration = ms - walk["start"]
                if duration > 2200:
                    watch["walk"] = None
                elif dist(avatar, walk["origin"]) >= 65:
                    self.cursor_watch = None
                    return result
                elif duration >= 650 and dist(avatar, walk["origin"]) <= 24:
                    # Only a renewed failed movement earns another short hold.
                    watch.update(until=ms + 2400, alerted=True, walk=None)
            if (
                isinstance(action, (list, tuple))
                and len(action) == 3
                and action[2] == "right"
                and all(type(v) is int for v in action[:2])
                and dist(avatar, action[:2]) >= 150
            ):
                watch["walk"] = dict(start=ms, origin=tuple(avatar))
        if ms >= watch["until"]:
            return result
        if not result:
            result = self._result(watch, ms, "release_pending", "")
        notice = (
            "右击后未位移，核实是否持装，勿连点法球或弈子"
            if watch["alerted"]
            else "拖动未出现预览，先核实鼠标已放下装备，勿点弈子"
        )
        return dict(
            result,
            input_hold=True,
            review_until_ms=watch["until"],
            blocked_actions=["move", "sell", "equip", "reforge", "loot", "scout"],
            note=notice,
        )

    def _observe(
        self,
        frame,
        action,
        stage,
        ms,
        items,
        *,
        receipt=None,
        visible=True,
        phase=None,
        in_motion=False,
    ):
        """An action marks the completed gesture, not its first press.

        While the port reports in_motion, a transient source tooltip is expected.
        Submit the whole gesture once on release. Never delay another worker
        just because one slot is cooling down.
        """
        if (
            type(ms) not in (float, int)
            or not isfinite(ms)
            or (self.when is not None and ms <= self.when)
        ):
            return None
        self.when = ms
        items = tuple(items or ())
        if self.stage != stage or not stage:
            self._clear()
            self.stage = stage
        if not stage or not visible:
            # A temporary overlay invalidates visual continuity. It cannot
            # establish that the same item is now safe to retry.
            self.active = self.recent = None
            self.history.clear()
            return None
        if in_motion:
            return None
        if phase == "prepare" and self.combat_only:
            for slot in self.combat_only:
                rec = self.rejected.pop(slot, None)
                if rec:
                    self.failures.pop((slot, rec[0]), None)
            self.combat_only.clear()
            self.recent = None
        for slot, item in tuple(self.failures):
            if self._item(items, slot - 1) not in (None, item):
                self.failures.pop((slot, item))
                self.combat_only.discard(slot)
        for slot, (item, until) in list(self.rejected.items()):
            if ms >= until or self._item(items, slot - 1) not in (None, item):
                self.rejected.pop(slot)
                self.combat_only.discard(slot)
        if receipt:
            self._clear()
            return None  # TrayEvidence owns the "removed / refilled" UI message.
        i = slot_of(action)
        if i is not None:
            self._begin(i, action, ms, items)
        elif action and self.active:
            p = self.active
            if (
                isinstance(action, (tuple, list))
                and len(action) == 2
                and all(type(v) is int for v in action)
                and all(abs(v - q) <= 40 for v, q in zip(action, p["xy"]))
            ):
                p["clicked"] = ms
            else:
                self.active = None
        self.history.append((ms, items, self._snapshot(items, ms)))
        p = self.active
        if not p:
            if self.recent and self.recent[0] > ms:
                r = self.recent[1]
                if r["rejected_slot"] is None or r["rejected_slot"] in self.rejected:
                    return dict(r, rejected_slots=sorted(self.rejected))
            if self.rejected:
                s, (name, until) = next(iter(self.rejected.items()))
                return dict(
                    slot=s,
                    item=name,
                    status="cooldown",
                    hold=False,
                    elapsed_ms=0,
                    note=f"第{s}格暂缓，优先其他装备",
                    rejected_slot=s,
                    until_ms=until,
                    target_verified=False,
                    rejected_slots=sorted(self.rejected),
                )
            return None
        age = ms - p["start"]
        idx = p["slot"] - 1
        if age > 11000:
            self.active = None
            return None
        if p["item"] and "旅者号角" in p["item"] and phase == "combat":
            return self._blocked(
                p, ms, "preparation_only", "号角留到备战期，先处理其他装备"
            )
        state = cue(frame, p["y"])
        p["observations"] = (
            p["observations"] + 1
            if (p["seen"] == state and ms - (p["last"] if "last" in p else ms) <= 600)
            else 1
        )
        p.update(seen=state, last=ms)
        if p["observations"] >= 2 and state == "target_preview":
            p["preview"] = True
        if retained_growth(p["old"], items, idx):
            if items == p.get("growth") and 100 <= ms - p["growth_since"] <= 600:
                r = self._result(
                    p,
                    ms,
                    "tool_retained_tray_grew",
                    "工具留在原栏，另有物品回栏，先重读名称和持有人",
                    True,
                )
                r["added"] = list(items[len(p["old"]) :])
                return self._remember(r, ms, 700)
            if items != p.get("growth") or ms - p["growth_since"] > 600:
                p.update(growth=items, growth_since=ms)
            return self._result(p, ms, "recheck", "新物品回栏中，等稳定画面", True)
        p.pop("growth", None)
        if shifted(p["old"], items, idx):
            p["lost"] = ms
            p["back_since"] = None
            return self._result(
                p, ms, "pending_shift", "栏位变化中，等稳定反馈，勿再拖动", True
            )
        if p["lost"] is not None and items == p["old"]:
            if p["back_since"] is None:
                p["back_since"] = ms
            elif ms - p["lost"] >= 350 and p["item"]:
                return self._blocked(
                    p, ms, "returned", "装备回到原栏，先核实阶段和目标"
                )
            return self._result(p, ms, "recheck", "栏位回跳，等待确认", True)
        p["back_since"] = None
        if p["clicked"] is not None:
            if ms - p["clicked"] >= 1200:
                return self._blocked(
                    p, ms, "no_change", "目标点击后未见移出，先核查其他方案"
                )
            return self._result(p, ms, "after_click", "已点目标，等待装备栏稳定", True)
        if p["preview"]:
            if age >= 9000:
                return self._blocked(
                    p, ms, "expired_preview", "目标预览过期，需重新定位持有人"
                )
            if state == "target_preview" and p["observations"] >= 2:
                p["preview_at"] = ms
                return self._result(
                    p, ms, state, "出现目标预览，先核对头像和成装，勿重复拖动", True
                )
            # One occluded frame after a valid preview must neither cancel it
            # nor authorize a click on a stale target.
            if ms - p.get("preview_at", p["start"]) <= 500:
                return self._result(p, ms, "recheck", "等待预览再次稳定", True)
        if state == "source_only" and p["observations"] >= 2 and age >= 200:
            return self._blocked(
                p, ms, state, "仍是源提示，暂停同槽并重查起点，勿补点目标"
            )
        if p["item"] in RETURN_TOOLS and age < 2400:
            return self._result(p, ms, "observing", "等待工具效果回栏，暂不重拖", True)
        if age >= 1400:
            return self._blocked(
                p, ms, "uncertain", "无可靠预览或移出证据，复核目标与遮挡"
            )
        return self._result(p, ms, "observing", "等待拖动反馈", True)
