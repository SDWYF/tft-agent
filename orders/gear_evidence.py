"""A two-observation, cell-only cross-check for an accepted equipment motion."""

from .equip_target import icon_presence
from .tray_feedback import shifted


class GearEvidence:
    def __init__(self):
        self.pending = None

    def observe(self, frame, state, at_ms, packet, execution, *, unobscured=True):
        events = (execution or {}).get("events", [])
        if not (
            state.get("own_board") is True
            and state.get("phase") == "prepare"
            and state.get("stage")
            and not state.get("stale")
            and not state.get("paused")
            and not state.get("stop_requested")
        ):
            self.pending = None
            return None
        if any(
            e["status"] in ("failed", "cancelled", "paused", "timeout", "mismatch")
            for e in events
        ):
            self.pending = None
        if any(e["status"] == "accepted" for e in events):
            self.pending = None
            motion = packet.get("motion") or {}
            if (
                (packet.get("head") or {}).get("kind") == "equip"
                and motion.get("ready")
                and unobscured
            ):
                self.pending = dict(
                    at=at_ms,
                    stage=state["stage"],
                    image=frame.copy(),
                    tray=list(state["items"]),
                    motion=motion,
                )
            return None
        p = self.pending
        if not p:
            return None
        if state["stage"] != p["stage"] or at_ms - p["at"] > 4500:
            self.pending = None
            return None
        m = p["motion"]
        pos = m["job"]["pos"]
        holder = (state.get("roster") or {}).get(pos, {})
        if (holder.get("name"), holder.get("stars")) != (
            m["job"]["target"],
            m["job"]["stars"],
        ):
            self.pending = None
            return None
        if (
            not unobscured
            or (execution or {}).get("motion_active")
            or not shifted(p["tray"], state.get("items") or [], m["slot"] - 1)
        ):
            p.pop("prior", None)
            return None
        prior = p.get("prior")
        if prior and at_ms <= prior[0]:
            return None
        if not prior or at_ms - prior[0] > 640 or prior[1] != state["items"]:
            p["prior"] = (at_ms, list(state["items"]), frame.copy())
            return None
        self.pending = None
        signal = icon_presence(
            p["image"], m["slot"], pos, [prior[2], frame], confirmed_item=m["item"]
        )
        return dict(signal, pos=pos, source_slot=m["slot"], target_verified=False)
