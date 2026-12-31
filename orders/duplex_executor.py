"""A single input lane with independent, bounded visual receipt tracking.

No desktop or network API. ReplayPort only consumes proposals in memory. A
different port must implement send(packet, guard) -> bool. Run guard() just
before sending and guard(step_index) before each drag checkpoint, always
release any held input in finally, and return promptly. True means the port
finished its work. Only subsequent independent observations prove an outcome.
Use one executor per dispatch/session and a common monotonic millisecond clock.
"""

from __future__ import annotations

from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from math import dist, ceil
from threading import Lock, Condition
from time import perf_counter

from .engine import ITEMS, NEED, RULE, UNITS
from .equip_motion import checkpoint
from .fast_dispatch import _head, _scope, number
from .receipt import buy_receipt, known_shop
from .tempo import OWNERS, blocked_reason
from .tray_feedback import shifted

_MARKET = frozenset(("buy", "roll", "sell", "level"))


class ReplayPort:
    """Dry-run, optionally restricted to an ordered historical action trace.

    Each entry is a subset of the job to match, including kind. Optional
    not_before_ms / not_after_ms limit acceptance to an observed time window.
    No predicted actions or balances are written back into future frames.
    """

    def __init__(self, expected=None):
        self.expected = None if expected is None else deque(deepcopy(list(expected)))
        self.records = deque(maxlen=256)

    def matches(self, job, ms):
        if self.expected is None:
            return True
        if not self.expected:
            return False
        row = self.expected[0]
        return (
            row.get("kind") == job["kind"]
            and row.get("not_before_ms", 0) <= ms <= row.get("not_after_ms", ms)
            and all(
                job.get(k) == v
                for k, v in row.items()
                if k not in ("not_before_ms", "not_after_ms")
            )
        )

    def record(self, packet, ms):
        if self.expected is not None:
            self.expected.popleft()
        self.records.append(
            dict(at_ms=ms, revision=packet["revision"], head=deepcopy(packet["head"]))
        )


@dataclass
class _Pending:
    packet: dict
    before: dict
    start: float
    sample: tuple | None = None
    sent: bool = False
    tray_seen: bool = False
    early: tuple | None = None
    scout_rank: int | None = None

    @property
    def job(self):
        return self.packet["head"]


def _pause(s, gate):
    return (
        any(
            s.get(k) or gate.get(k)
            for k in (
                "paused",
                "stop_requested",
                "user_takeover",
                "blocked_by_user",
                "user_cancelled",
                "cancelled",
                "canceled",
            )
        )
        or s.get("focused") is False
        or gate.get("focused") is False
        or s.get("health") == 0
        or s.get("phase") == "result"
    )


def _can_send(s, packet, gate):
    """Independently validate the requested job against the newest observation."""
    j = packet["head"]
    kind = j["kind"]
    if (
        s.get("stage") != packet["stage"]
        or not s.get("stage")
        or s.get("mode") not in ("normal", "trial")
        or not number(s.get("health"))
        or _pause(s, gate)
        or blocked_reason(s, gate)
        or s.get("needs_recheck")
        or s.get("own_board") is not True
        and kind != "carousel"
        or kind in (s.get("blocked") or ())
    ):
        return False
    if not _head(s, dict(queue=[j], owner=dict(owner=OWNERS[kind])), gate):
        return False
    if kind in ("roll", "level", "buy", "sell"):
        if not known_shop(s.get("shop")) or type(s.get("gold")) is not int:
            return False
        if kind == "buy":
            return j["cost"] == UNITS[j["name"]]["cost"] and (
                s.get("bench_clear_slots") != 0 or bool(j.get("merge"))
            )
        if kind == "roll":
            return (
                not s.get("locked")
                and type(j.get("cost")) is int
                and (
                    j["cost"] == s.get("reroll_cost", RULE["reroll_cost"])
                    or j["cost"] == 0
                    and bool(s.get("free_rolls"))
                )
            )
        if kind == "level":
            return (
                type(s.get("xp")) is int
                and type(s.get("level")) is int
                and 1 <= s["level"] < 10
                and type(s.get("xp_needed", NEED[s["level"]])) is int
                and 0 <= s["xp"] < s.get("xp_needed", NEED[s["level"]])
                and type(j.get("cost")) is int
                and j["cost"] > 0
            )
    if kind in ("sell", "move", "equip", "reforge"):
        if not s.get("roster_verified"):
            return False
        if kind == "equip":
            motion = packet.get("motion") or {}
            return (
                motion.get("ready")
                and motion["slot"] == j["slots"][0]
                and motion["item"] == j["use"][0]
                and all(j.get(k) == v for k, v in motion["job"].items())
                and checkpoint(motion, s, 0)["proceed"]
            )
    if kind in ("choose", "refresh"):
        slot = j.get("slot")
        offers = s["offers"]
        return (
            type(slot) is int
            and 1 <= slot <= len(offers)
            and offers[slot - 1] not in (None, "", "?", "-")
            and (kind != "refresh" or s["can_refresh"][slot - 1] is True)
        )
    if kind in ("loot", "carousel"):
        x, y = j["point"]
        if not (number(x) and number(y) and x < 2048 and y < 1152):
            return False
        if kind == "loot":
            return (
                (s.get("mode") == "trial" or s.get("geometry_verified") is True)
                and bool(s.get("drops"))
                and all(dist((x, y), (q["x"], q["y"])) > 55 for q in s["drops"])
            )
        ring = s["carousel"]
        return (
            s.get("phase") == "carousel"
            and ring.get("released") is True
            and not any(ring.get(k) for k in ("picked", "barrier", "closed", "stale"))
        )
    if kind == "scout":
        return s.get("allow_scout") is True and s.get("scout_rank") is None
    return True


def _market(a, b, j):
    """Evaluate one immutable historical transition. Stability is enforced later."""
    if type(b.get("gold")) is not int or not known_shop(b.get("shop")):
        return None
    spent = a["gold"] - b["gold"]
    kind = j["kind"]
    if b.get("level") is None:
        return None
    if kind != "level" and a.get("level") != b["level"]:
        return "mismatch", "level_changed"
    if kind == "buy":
        status = buy_receipt(
            a["gold"], j["cost"], a["shop"], j["slot"], b["gold"], b["shop"], 2
        )
        if status == "confirmed":
            if (
                a.get("mode") == "trial"
                and a.get("verify_arrival")
                and not j.get("merge")
            ):
                fresh = set(b.get("roster") or {}) - set(a.get("roster") or {})
                if not b.get("roster_verified") or len(fresh) != 1:
                    return None
                cell = next(iter(fresh))
                if not cell.startswith("b") or b["roster"][cell]["name"] != j["name"]:
                    return "mismatch", "unexpected_arrival"
                return "confirmed", "shop_gold_bench"
            return "confirmed", "shop_gold"
        if status == "conflict":
            return "mismatch", "other_shop_or_debit"
        return None
    if kind == "roll":
        if spent not in (0, j["cost"]):
            return "mismatch", "other_debit"
        if b["shop"] != a["shop"] and "-" not in b["shop"] and spent == j["cost"]:
            return "confirmed", "reroll_shop_gold"
        return None
    if a["shop"] != b["shop"]:
        return "mismatch", "shop_changed"
    if kind == "sell":
        if not b.get("roster_verified"):
            return None
        roster = dict(a["roster"])
        del roster[j["src"]]
        if roster == b.get("roster") and spent == -UNITS[j["name"]]["cost"]:
            return "confirmed", "bench_gold"
        if spent != 0 and b.get("roster") != a["roster"]:
            return "mismatch", "other_sale"
        return None
    if type(b.get("xp")) is not int or not spent:
        return None
    cost, gain = (
        a.get("xp_cost", RULE["buy_xp_cost"]),
        a.get("xp_gain", RULE["buy_xp_gain"]),
    )
    if spent != j["cost"] or cost <= 0 or spent % cost:
        return None if 0 < spent < j["cost"] else ("mismatch", "xp_cost")
    lv = a["level"]
    xp = a["xp"] + spent // cost * gain
    cap = a.get("xp_needed", NEED[lv])
    if type(cap) is not int or cap <= 0:
        return None
    if lv < 10 and xp >= cap:
        xp -= cap
        lv += 1
        if "xp_needed" not in a:
            while lv < 10 and xp >= NEED[lv]:
                xp -= NEED[lv]
                lv += 1
        elif lv < 10 and xp >= gain:
            return None
    elif b.get("xp_needed", cap) != cap:
        return None
    if (b["level"], b["xp"]) == (lv, xp if lv < 10 else 0):
        return "confirmed", "level_xp_gold"
    return None


def _gear(p, b, packet, cue):
    a, j = p.before, p.job
    slot, item = j["slots"][0], j["use"][0]
    if (
        a.get("mode") == "trial"
        and j.get("batch_id")
        and j.get("strip")
        and item == "金制装备拆卸器"
    ):
        if (
            len(j["expected_gear"]) != 1
            or b.get("items") != a["items"] + j["expected_gear"]
        ):
            return None
        holder = (b.get("roster") or {}).get(j["pos"], {})
        if (
            b.get("roster_verified")
            and holder.get("gear") == []
            and (holder.get("name"), holder.get("stars")) == (j["target"], j["stars"])
        ):
            return "confirmed", "tool_returned_gear"
        return "partial", "tray_only"
    if cue and cue.get("slot") == slot and cue.get("item") == item:
        if cue.get("status") in (
            "source_only",
            "returned",
            "no_change",
            "expired_preview",
            "preparation_only",
        ):
            return "mismatch", cue["status"]
    receipt = packet.get("feedback") or {}
    if receipt.get("slot") == slot and receipt.get("item") == item:
        if receipt.get("status") in ("removed", "refilled"):
            p.tray_seen = True
    if b.get("items") is None or not shifted(a["items"], b["items"], slot - 1):
        return None
    if not b.get("roster_verified"):
        return "partial", "tray_only"
    unit = (b.get("roster") or {}).get(j["pos"], {})
    if not unit or not unit.get("confirmed", True) or unit.get("gear") is None:
        return "partial", "tray_only"
    if (unit["name"], unit["stars"]) != (j["target"], j["stars"]):
        return "mismatch", "other_recipient"
    if unit["gear"] == j["expected_gear"]:
        return "partial", "tray_only"
    if j["kind"] == "reforge":
        return "confirmed", "reforge_tray_gear"
    expected = list(j["expected_gear"])
    if ITEMS[item]["category"] == "散件":
        other = next((n for n in expected if ITEMS[n]["category"] == "散件"), None)
        if other:
            recipes = [
                n
                for n, v in ITEMS.items()
                if v["category"] == "可合成"
                and Counter(v["components"]) == Counter((item, other))
            ]
            if len(recipes) != 1:
                return "partial", "unknown_recipe"
            expected.remove(other)
            item = recipes[0]
    if Counter(expected + [item]) == Counter(unit["gear"]):
        return "confirmed", "tray_recipient_gear"
    return "mismatch", "other_gear"


def _receipt(p, b, packet, cue):
    j, a = p.job, p.before
    kind = j["kind"]
    if kind in ("buy", "roll", "level", "sell"):
        return _market(a, b, j)
    if kind in ("equip", "reforge"):
        return _gear(p, b, packet, cue)
    if kind == "move" and b.get("roster_verified"):
        expected = dict(a["roster"])
        unit = expected.pop(j["src"])
        if j["dst"] in expected:
            expected[j["src"]] = expected.pop(j["dst"])
        expected[j["dst"]] = unit
        if expected == a["roster"]:
            return None
        if b.get("roster") == expected:
            return "confirmed", "roster_swap"
        if b.get("roster") != a["roster"]:
            return "mismatch", "other_position"
    if kind == "loot" and b.get("drops_verified") and b.get("drops") == []:
        return "confirmed", "drops_disappeared"
    if kind == "refresh" and b.get("offers"):
        i = j["slot"] - 1
        if (
            len(b["offers"]) == len(a["offers"])
            and [n for n, v in enumerate(a["offers"]) if v != b["offers"][n]] == [i]
            and b["offers"][i] not in (None, "?", "-", "")
        ):
            return "confirmed", "offer_changed"
    if kind == "choose" and not b.get("offers"):
        name = a["offers"][j["slot"] - 1]
        for field in ("chosen", "active_augments"):
            old, new = a.get(field), b.get(field)
            if (field == "chosen" and old != new and new == name) or (
                isinstance(old, list) and new == old + [name]
            ):
                return "confirmed", field
    if kind == "carousel" and (b.get("carousel") or {}).get("picked") is True:
        return "confirmed", "picked_flag_only"
    if kind == "scout":
        rank = b.get("scout_rank")
        if (
            b.get("own_board") is False
            and type(rank) is int
            and 1 <= rank <= 8
            and rank != b.get("rank")
        ):
            return "partial", "scout_view"
        if p.scout_rank is not None and rank is None and b.get("own_board") is True:
            return "confirmed", "scout_returned"
    return None


def _time():
    return perf_counter() * 1000


def _signature(j, state):
    fields = {
        "buy": ("shop", "gold", "level"),
        "roll": ("shop", "gold", "level"),
        "sell": ("shop", "gold", "roster"),
        "level": ("shop", "gold", "level", "xp"),
        "move": ("roster",),
        "equip": ("items", "roster"),
        "reforge": ("items", "roster"),
        "loot": ("drops",),
        "choose": ("chosen", "offers", "active_augments"),
        "refresh": ("offers",),
        "scout": ("own_board", "scout_rank"),
    }
    return tuple(state.get(k) for k in fields.get(j["kind"], ()))


class DuplexExecutor:
    """Nonblocking observations, one guarded sender, separate walking progress.

    observe() receives the same raw_state and packet as FastDispatch.observe.
    Replay is deterministic and uses the supplied frame clock. An injected
    sender uses a single worker, never an unbounded queue. Feedback, including
    evidence that arrives before send() returns, is evaluated independently.
    """

    def __init__(self, dispatch, port=None, *, timeout_ms=4500, clock=_time):
        if not number(timeout_ms) or not timeout_ms:
            raise ValueError("操作反馈超时必须大于零")
        self.port = ReplayPort() if port is None else port
        self.replay = type(self.port) is ReplayPort
        if not self.replay and not callable(getattr(self.port, "send", None)):
            raise TypeError("外部端口需要 send(packet, guard)")
        self.dispatch = dispatch
        self.timeout = timeout_ms
        self.clock = clock
        self.lock = Lock()
        self._frame = Condition(self.lock)
        self._pool = (
            None
            if self.replay
            else ThreadPoolExecutor(max_workers=1, thread_name_prefix="duplex-input")
        )
        self._pending = {}
        self._flight = None
        self._latest = None
        self._ms = -1
        self._counts = Counter()
        self._events = deque(maxlen=64)
        self._closed = False
        self._release = None
        self._paused = False
        self._last_observation = -1
        self._risk_at = -1
        self._cash_sample = None
        self._device_gaps = deque(maxlen=20)

    def _device_step_ms(self):
        # Independent local input budget. Never use model round trips to
        # price a worker's clicks, or insert sleeps to consume the budget.
        samples = sorted(self._device_gaps)
        if len(samples) < 4:
            return max([1100, *samples])
        return max(450, ceil(samples[ceil(len(samples) * 0.75) - 1] * 1.25))

    def _emit(self, packet, ms, status, **detail):
        j = packet.get("head") or {}
        self._counts[status] += 1
        self._events.append(
            dict(
                status=status,
                at_ms=ms,
                stage=packet.get("stage"),
                revision=packet.get("revision"),
                kind=j.get("kind"),
                name=j.get("name"),
                slot=j.get("slot"),
                simulated=self.replay,
                **detail,
            )
        )

    def _view(self, consume=False):
        events = list(self._events)
        if consume:
            self._events.clear()
        waiting = [
            dict(
                kind=p.job["kind"],
                name=p.job.get("name"),
                revision=p.packet["revision"],
                since_ms=p.start,
                sent=p.sent,
                tray_seen=p.tray_seen,
            )
            for p in self._pending.values()
        ]
        status = (
            "closed"
            if self._closed
            else "paused"
            if self._paused
            else "sending"
            if self._flight
            else "waiting"
            if waiting
            else events[-1]["status"]
            if events
            else "idle"
        )
        return dict(
            status=status,
            events=deepcopy(events),
            pending=waiting,
            busy=bool(self._flight),
            motion_active=bool(self._flight and self._flight.job["kind"] == "equip"),
            market_recheck=self._risk_at >= 0,
            device_step_ms=self._device_step_ms(),
            counts=dict(self._counts),
            simulated=self.replay,
        )

    def snapshot(self):
        with self.lock:
            return self._view()

    def gear_observation(self, stage, pts_ms):
        """Attach a released drag to the first subsequent frame of its stage.

        This marker only enables visual verification. Do not infer success.
        The dry-run video port never synthesizes historical mouse actions.
        """
        with self.lock:
            active = bool(self._flight and self._flight.job["kind"] == "equip")
            if not self._release or pts_ms < self._release[0]:
                return active, None
            end, expected, gesture = self._release
            self._release = None
            return (
                active,
                gesture if stage == expected and pts_ms - end <= 1200 else None,
            )

    def _resolve(self, lane, ms, status, reason):
        p = self._pending.pop(lane)
        if (
            not self.replay
            and p.job["kind"] in ("buy", "move", "sell", "roll")
            and status in ("confirmed", "timeout", "mismatch")
            and ms > p.start
        ):
            self._device_gaps.append(ceil(ms - p.start))
        if status in ("timeout", "mismatch", "failed"):
            self._risk_at = ms
            self._cash_sample = None
        self._emit(
            p.packet,
            ms,
            status,
            scope=reason,
            elapsed_ms=round(ms - p.start, 3),
            tray_seen=p.tray_seen,
            target_verified=status == "confirmed"
            and reason in ("tray_recipient_gear", "reforge_tray_gear", "roster_swap"),
        )

    def _recheck_market(self, s, packet, gate, ms):
        """After ambiguous input, require two *subsequent* clean matching reads."""
        if self._risk_at < 0 or ms <= self._risk_at:
            return
        if (
            self._paused
            or s.get("phase") != "prepare"
            or s.get("own_board") is not True
            or s.get("needs_recheck")
            or blocked_reason(s, gate)
            or not s.get("stage")
            or s.get("menu")
            or s.get("choice")
            or s.get("offers")
            or not known_shop(s.get("shop"))
            or type(s.get("gold")) is not int
            or s["gold"] < 0
            or type(s.get("level")) is not int
            or not 1 <= s["level"] <= 10
            or packet.get("event") in ("hold", "expired", "discard")
            or packet.get("expires_ms", -1) <= ms
        ):
            self._cash_sample = None
            return
        sig = tuple(
            s.get(k)
            for k in (
                "mode",
                "stage",
                "level",
                "xp",
                "gold",
                "shop",
                "bench_clear_slots",
            )
        )
        if (
            self._cash_sample
            and self._cash_sample[0] == sig
            and ms - self._cash_sample[1] <= 640
        ):
            self._risk_at = -1
            self._cash_sample = None
        else:
            self._cash_sample = (sig, ms)

    def _check_pending(self, s, packet, cue, ms, gate):
        for lane, p in list(self._pending.items()):
            if self._paused:
                self._resolve(lane, ms, "paused", "interrupted")
                continue
            if ms - p.start >= self.timeout:
                self._resolve(
                    lane, ms, "timeout", "tray_only" if p.tray_seen else "unverified"
                )
                continue
            if (
                s.get("stage")
                and s.get("stage") != p.before["stage"]
                or (s.get("mode") and s.get("mode") != p.before["mode"])
                or (
                    p.job["kind"] not in ("choose", "loot")
                    and s.get("phase") in ("prepare", "combat", "choice", "carousel")
                    and s["phase"] != p.before["phase"]
                )
            ):
                self._resolve(lane, ms, "cancelled", "scene_changed")
                continue
            try:
                kind = p.job["kind"]
                scouting = kind == "scout" and s.get("own_board") is False
                # Only a scouting observation can use an opponent's view.
                # This local copy never updates the player's own state.
                feedback_state = dict(s, own_board=True) if scouting else s
                ok = (
                    s.get("stage") == p.before["stage"]
                    and s.get("mode") == p.before["mode"]
                    and s.get("phase") not in ("unknown", None)
                    and (feedback_state.get("own_board") is True or kind == "carousel")
                    and not _pause(s, gate)
                    and not s.get("needs_recheck")
                    and not blocked_reason(feedback_state)
                    and packet.get("observed_ms", -1) > p.start
                    and packet.get("expires_ms", -1) > ms
                    and packet.get("event") not in ("discard", "expired")
                )
                verdict = _receipt(p, s, packet, cue) if ok else None
            except (ValueError, KeyError, TypeError, IndexError, AttributeError):
                verdict = None
            if not verdict:
                p.sample = None
                continue
            signature = verdict, _signature(p.job, s)
            same = p.sample and p.sample[0] == signature and ms - p.sample[1] <= 640
            p.sample = signature, ms
            if not same:
                continue
            status, reason = verdict
            if reason == "scout_view":
                p.scout_rank = s["scout_rank"]
                continue
            if status == "partial":
                if not p.tray_seen:
                    self._emit(
                        p.packet, ms, "partial", scope=reason, target_verified=False
                    )
                p.tray_seen = True
            elif not p.sent and status == "confirmed":
                # Input adapters may observe a screen transition before their
                # own callback finishes. Never certify a failed or aborted send.
                p.early = ms, status, reason
            else:
                self._resolve(lane, ms, status, reason)

    def _guard(self, p, step):
        with self.lock:
            if (
                self._closed
                or self._paused
                or self._flight is not p
                or not any(t is p for t in self._pending.values())
            ):
                return False
            s, gate, cue, new = self._latest
            now = self.clock()
            if (
                not number(now)
                or not self._ms <= now < new["expires_ms"]
                or now - p.start >= self.timeout
                or _pause(s, gate)
                or gate.get("owner") not in (None, "", OWNERS[p.job["kind"]])
                or s.get("needs_recheck")
                or not s.get("own_board")
                and p.job["kind"] != "carousel"
            ):
                return False
            try:
                if step == "place" and p.job["kind"] in ("move", "sell"):
                    # Only an independent observation of the requested cell can
                    # complete a two-part command. Never infer a selection from
                    # the initial pick call or merely from seeing a sell bar.
                    clean = dict(s, selected=False, dragging=False)
                    return bool(
                        new["observed_ms"] > p.start
                        and s.get("phase") == "prepare"
                        and s.get("stage") == p.before["stage"]
                        and s.get("mode") == p.before["mode"]
                        and (s.get("selected") or s.get("dragging"))
                        and s.get("selected_cell") == p.job["src"]
                        and s.get("roster_verified") is True
                        and s.get("roster") == p.before["roster"]
                        and s.get("level") == p.before["level"]
                        and not blocked_reason(clean, gate)
                        and not s.get("offers")
                        and not s.get("menu")
                        and not (cue or {}).get("input_hold")
                        and p.job["kind"] not in (s.get("blocked") or ())
                        and (
                            not s.get("clock_required")
                            or (s.get("seconds_left") or 0) > 1.2
                        )
                        and (
                            p.job["kind"] != "sell"
                            or (
                                s.get("gold") == p.before.get("gold")
                                and s.get("sale_price") == UNITS[p.job["name"]]["cost"]
                            )
                        )
                        and _scope(clean, p.job) == _scope(p.before, p.job)
                    )
                if step is not None and p.job["kind"] == "equip":
                    if (
                        not s.get("roster_verified")
                        and s.get("mode") == "trial"
                        and s.get("stable_holder") != p.job["pos"]
                    ):
                        return False
                    # The original proposal has already been taken. Subsequent
                    # frames normally have no head. Recheck the independent
                    # trajectory against the *current* target and tray instead.
                    if (
                        not s.get("roster_verified")
                        and s.get("roster", {}).get(p.job["pos"], {}).get("confirmed")
                        is not True
                    ):
                        return False
                    return checkpoint(
                        p.packet["motion"],
                        s,
                        step,
                        feedback=cue,
                        receipt=new.get("feedback"),
                    )["proceed"]
                return (
                    now < p.packet["expires_ms"]
                    and _scope(s, p.job) == _scope(p.before, p.job)
                    and _can_send(s, p.packet, gate)
                )
            except (ValueError, KeyError, TypeError, IndexError, AttributeError):
                return False

    def _pick_and_place(self, p, guard):
        """An optional pick() adapter uses one worker for both halves."""
        if self.port.pick(deepcopy(p.packet), guard) is not True:
            return False
        with self._frame:
            self._frame.wait_for(
                lambda: self._closed
                or self._paused
                or self._flight is not p
                or not any(v is p for v in self._pending.values())
                or (
                    self._ms > p.start
                    and self._latest[0].get("selected_cell") is not None
                    and (
                        p.job["kind"] != "sell"
                        or self._latest[0].get("sale_price") is not None
                    )
                ),
                timeout=min(1.2, self.timeout / 1000),
            )

        def place_guard():
            return guard("place")

        return place_guard() and self.port.send(deepcopy(p.packet), place_guard) is True

    def _send(self, lane, p):
        def guard(step=None):
            return self._guard(p, step)

        failure = None
        try:
            if not guard():
                failure = "cancelled"
            elif p.job["kind"] in ("move", "sell") and callable(
                getattr(self.port, "pick", None)
            ):
                if not self._pick_and_place(p, guard):
                    failure = "failed"
            elif self.port.send(deepcopy(p.packet), guard) is not True:
                failure = "failed"
        except Exception:
            failure = "failed"
        with self.lock:
            self._flight = None
            at = self.clock()
            if failure:
                if self._pending.get(lane) is p:
                    self._resolve(lane, at, failure, "port_or_guard")
                return
            p.sent = True
            if p.job["kind"] == "equip" and self._pending.get(lane) is p:
                track = p.packet["motion"]
                self._release = (
                    at,
                    p.before["stage"],
                    [*track["source"], *track["target_xy"]],
                )
            self._emit(p.packet, at, "sent", elapsed_ms=round(at - p.start, 3))
            if p.early and self._pending.get(lane) is p:
                self._resolve(lane, *p.early)

    def observe(
        self, raw_state, packet, *, now_ms=None, gate=None, equip_feedback=None
    ):
        ms = self.clock() if now_ms is None else now_ms
        with self.lock:
            if self._closed:
                return self._view(True)
            if not number(ms):
                raise ValueError("需要单调递增的毫秒时钟")
            gate = dict(gate or {})
            observed = packet.get("observed_ms")
            if (
                ms <= self._ms
                or packet.get("event") == "discard"
                or not number(observed)
                or observed > ms
                or observed <= self._last_observation
            ):
                if _pause(raw_state, gate):
                    self._paused = True
                    for lane in list(self._pending):
                        self._resolve(lane, max(ms, self._ms), "paused", "interrupted")
                return self._view(True)
            self._ms = ms
            self._last_observation = observed
            self._paused = _pause(raw_state, gate)
            s = deepcopy(raw_state)
            cue = deepcopy(equip_feedback or s.get("equip_feedback"))
            self._latest = s, gate, cue, deepcopy(packet)
            self._frame.notify_all()
            self._check_pending(s, packet, cue, ms, gate)
            self._recheck_market(s, packet, gate, ms)
            j = packet.get("head")
            if (
                self._paused
                or self._flight
                or not j
                or ms <= self._risk_at
                or self._risk_at >= 0
                and j.get("kind") in _MARKET
                or packet.get("event")
                in (
                    "expired",
                    "hold",
                    "consumed",
                )
            ):
                return self._view(True)
            # Movement continues after the port releases the mouse. Only an
            # independent preparation job may run while walking is unconfirmed.
            lane = "walk" if j.get("kind") == "loot" else "main"
            if self._pending and not (
                list(self._pending) == ["walk"]
                and j.get("kind") in ("buy", "roll", "level", "move", "equip", "sell")
            ):
                return self._view(True)
            if self.replay and not self.port.matches(j, ms):
                return self._view(True)
            try:
                actual = self.dispatch.snapshot(now_ms=ms)
                valid = all(
                    actual.get(k) == packet.get(k)
                    for k in ("revision", "head", "stage", "observed_ms", "motion")
                ) and _can_send(s, actual, gate)
            except (ValueError, KeyError, TypeError, IndexError, AttributeError):
                valid = False
            if not valid:
                self._emit(packet, ms, "blocked", scope="preflight")
                return self._view(True)
            taken = self.dispatch.take(actual["revision"], now_ms=ms)
            if not taken or taken["observed_ms"] != actual["observed_ms"]:
                return self._view(True)
            p = self._pending[lane] = _Pending(taken, s, ms)
            self._emit(taken, ms, "accepted")
            if self.replay:
                self.port.record(taken, ms)
                p.sent = True
                self._emit(taken, ms, "sent", elapsed_ms=0)
            else:
                self._flight = p
                self._pool.submit(self._send, lane, p)
            return self._view(True)

    def close(self):
        with self.lock:
            self._closed = True
            self._frame.notify_all()
            for lane in list(self._pending):
                self._resolve(lane, max(0, self._ms), "cancelled", "closed")
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)
