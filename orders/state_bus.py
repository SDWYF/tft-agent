"""One match, one observer, many independent readers. No images, I/O or decisions.

Each accepted frame has a revision. versions[domain] is the *last revision*
that changed that domain. delta(since) can therefore skip intermediate frames
without requiring a FIFO or reapplying stale snapshots. Receipts are the latest
known outcome only; the full action history remains in the device log.
"""

from copy import deepcopy
from math import isfinite
from threading import Lock


_DOMAINS = {
    "clock": ("stage", "phase", "seconds_left", "own_board", "geometry_verified"),
    "economy": (
        "gold",
        "health",
        "rank",
        "alive_count",
        "level",
        "xp",
        "xp_needed",
        "xp_cost",
        "xp_gain",
        "sale_price",
    ),
    "shop": (
        "shop",
        "roll_price",
        "verified_free",
        "locked",
        "bench_clear_slots",
        "free_seats",
        "paid_reserve",
    ),
    "roster": (
        "roster",
        "roster_verified",
        "field_verified",
        "uncertain",
        "conflicts",
        "dummy_cells",
    ),
    "items": ("items", "tray_visible", "remover_charges", "anvil_slots"),
    "strategy": ("route_id", "strategy_version"),
    "ops": (
        "ops",
        "blocked",
        "paused",
        "user_takeover",
        "stop_requested",
        "stale",
        "hold",
        "error",
    ),
    "receipt": ("pending", "last_receipt"),
}
_META = ("revision", "versions", "pts", "unreliable")


def _plain(v):
    """Detach only projected JSON data, never call tolist() on an image."""
    if type(v) in (str, int, bool) or v is None:
        return v
    if type(v) is float:
        return v if isfinite(v) else None
    if isinstance(v, dict):
        return {
            k: _plain(x)
            for k, x in v.items()
            if isinstance(k, str) and not k.startswith("_")
        }
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return sorted((_plain(x) for x in v), key=str)
    return None


def _project(s, view, port):
    # Explicit projection. Never attach port.last_frame, pending.base, worker
    # previews or a prior plan to a newer observation.
    pending = getattr(port, "pending", None)
    pending = pending if isinstance(pending, dict) else {}
    receipt = getattr(port, "last_receipt", None)
    fields = {k: s.get(k) for domain in _DOMAINS.values() for k in domain}
    fields.update(
        roster={
            pos: dict(
                name=p.get("name"),
                stars=p.get("stars"),
                gear=p.get("gear"),
                confirmed=p.get("confirmed", True),
                **{k: p[k] for k in ("unit_id", "cost", "sell_price") if k in p},
            )
            for pos, p in (s.get("roster") or {}).items()
            if isinstance(p, dict)
        },
        strategy_version=(s.get("active_strategy") or {}).get("version"),
        hold=view.get("hold"),
        error=view.get("error"),
        pending=dict(
            ticket=pending.get("id"), kind=(pending.get("job") or {}).get("kind")
        )
        if pending
        else None,
        last_receipt=receipt if isinstance(receipt, dict) else None,
    )
    return _plain(fields)


def _unreliable(frame):
    unknown = [
        k
        for k in (
            "stage",
            "phase",
            "health",
            "gold",
            "level",
            "xp",
            "xp_needed",
            "rank",
            "seconds_left",
        )
        if frame[k] in (None, "unknown", "?")
    ]
    shop = frame["shop"]
    if not shop or len(shop) != 5 or any(n in (None, "?") for n in shop):
        unknown.append("shop")
    if (
        not frame["roster_verified"]
        or frame["uncertain"]
        or frame["conflicts"]
        or any(
            not p["confirmed"] or not p["name"] or not p["stars"]
            for p in frame["roster"].values()
        )
    ):
        unknown.append("roster")
    if not frame["tray_visible"] or frame["items"] is None or "?" in frame["items"]:
        unknown.append("items")
    if frame["remover_charges"] == -1:
        unknown.append("remover_charges")
    if (
        frame["own_board"] is not True
        or not frame["geometry_verified"]
        or frame["stale"]
    ):
        unknown.append("frame")
    return unknown


class FrameStateBus:
    """Snapshot and delta reads return detached dictionaries; no consumer acknowledgement."""

    def __init__(self):
        self._lock = Lock()
        self._frame = None
        self._last_pts = None

    def observe(self, s, view, port):
        frame = _project(s, view, port)
        pts = _plain(s.get("pts"))
        if type(pts) not in (float, int):
            pts = None
        frame["unreliable"] = _unreliable(frame)
        with self._lock:
            prev = self._frame
            if pts is not None and self._last_pts is not None and pts <= self._last_pts:
                # Never merge an old observation with the most recent receipt.
                return dict(deepcopy(prev), discarded=True, changed=[])
            revision = prev["revision"] + 1 if prev else 1
            versions = dict(prev["versions"]) if prev else {}
            changes = []
            for group, keys in _DOMAINS.items():
                if prev is None or any(frame[k] != prev[k] for k in keys):
                    versions[group] = revision
                    changes.append(group)
            frame.update(pts=pts, revision=revision, versions=versions, changed=changes)
            if pts is not None:
                self._last_pts = pts
            self._frame = frame
        return deepcopy(frame)

    def latest(self):
        with self._lock:
            frame = self._frame
        return deepcopy(frame)

    def delta(self, since):
        """Include every domain touched since the caller's revision, even A to B to A."""
        with self._lock:
            frame = self._frame
        if frame is None:
            return None
        if type(since) is not int or since < 0 or since > frame["revision"]:
            since = 0
        data = {k: frame[k] for k in _META}
        data["changed"] = [k for k, v in frame["versions"].items() if v > since]
        for group in data["changed"]:
            data.update({k: frame[k] for k in _DOMAINS[group]})
        return deepcopy(data)


def status_summary(frame):
    """User and agent views share the same frame. Unknown values never become zero."""
    from .engine import BENCH, CELLS, UNITS

    def piece(pos, p):
        name = p.get("name")
        return dict(
            pos=pos,
            unit_id=p.get("unit_id"),
            name=name,
            stars=p.get("stars"),
            cost=p.get("cost", UNITS.get(name, {}).get("cost")),
            sell_price=p.get("sell_price"),
            gear=deepcopy(p.get("gear")),
            confirmed=p.get("confirmed", True),
        )

    roster = frame.get("roster") or {}

    def group(cells):
        people = [piece(pos, roster[pos]) for pos in cells if pos in roster]
        return dict(count=len(people), pieces=people)

    shop = frame.get("shop") or []
    slots = []
    for i in range(5):
        name = shop[i] if i < len(shop) else None
        slots.append(
            dict(
                slot=i + 1,
                name=name,
                cost=UNITS.get(name, {}).get("cost"),
                status="已知" if name in UNITS else "空" if name == "-" else "未知",
            )
        )
    return dict(
        revision=frame.get("revision"),
        stage=frame.get("stage"),
        phase=frame.get("phase"),
        level=frame.get("level"),
        health=frame.get("health"),
        gold=frame.get("gold"),
        rank=frame.get("rank"),
        xp=frame.get("xp"),
        xp_needed=frame.get("xp_needed"),
        board=group(CELLS),
        bench=group(BENCH),
        shop=slots,
        items=deepcopy(frame.get("items")),
        roster_verified=frame.get("roster_verified"),
        unknown_positions=sorted(set(roster) - set(CELLS) - set(BENCH)),
    )
