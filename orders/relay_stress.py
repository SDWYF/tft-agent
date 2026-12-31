"""Offline, real wall clock, one virtual window and no external driver per scenario."""

from .relay_preflight import simulation
from .scene_audit import save

SCENARIOS = {
    "mixed": [
        (1.1, 1.6, "user_takeover"),
        (3.1, 3.6, "stale"),
        (5.6, 6.3, "choice"),
        (7.9, 8.35, "away"),
    ],
    "rolling": [
        (0.8, 1.1, "paused"),
        (2.3, 2.9, "choice"),
        (4.2, 4.6, "away"),
        (6.5, 7.2, "stale"),
        (8.25, 8.65, "user_takeover"),
    ],
    "long": [(1.4, 3.8, "away"), (6.3, 7.15, "choice")],
}


def run(name):
    def perturb(t):
        delay = (0.12, 0.27, 0.42, 0.21, 0.14)[int(t * 2) % 5]
        for a, b, kind in SCENARIOS[name]:
            if a <= t < b:
                return (
                    kind,
                    ({"own_board": False} if kind == "away" else {kind: True}),
                    delay,
                )
        return "clear", {}, delay

    r = simulation(single_board=name != "mixed", perturb=perturb)
    obs = r.pop("interruptions")
    events = [f for f in obs if f["emitted"]]
    r["forbidden"] = [f for f in events if f["state"] != "clear"]
    r["resume"] = []
    for a, b, kind in SCENARIOS[name]:
        next_t = next((f["t"] for f in events if f["t"] >= b), None)
        r["resume"].append(
            dict(
                start=a, end=b, kind=kind, wait=round(next_t - b, 3) if next_t else None
            )
        )
    r["injected_frames"] = sum(o["state"] != "clear" for o in obs)
    # The idle tail after the final action is not latency between two inputs.
    stamps = [j["t"] for j in r["calls"]]
    r["max_between_actions"] = round(
        max((y - x for x, y in zip(stamps, stamps[1:])), default=0), 3
    )
    r["max_excluding_blocks"] = round(
        max(
            (
                y
                - x
                - sum(max(0, min(b, y) - max(a, x)) for a, b, _ in SCENARIOS[name])
                for x, y in zip(stamps, stamps[1:])
            ),
            default=0,
        ),
        3,
    )
    r["feedback_delay"] = [0.12, 0.27, 0.42, 0.21, 0.14]
    r["covered"] = [j["kind"] for j in r["calls"]]
    save(name + "_中断.json", r)
    print(
        name,
        len(events),
        r["max_gap"],
        r["forbidden"],
        [v["wait"] for v in r["resume"]],
        [v["why"] for v in r["receipts"]],
        flush=True,
    )


if __name__ == "__main__":
    for scenario in SCENARIOS:
        run(scenario)
