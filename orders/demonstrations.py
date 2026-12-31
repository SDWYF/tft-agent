"""Read-only comparison of observable market decisions. No client or input backend."""

from pathlib import Path
from statistics import median
from collections import Counter
import json
import cv2
from .reaction_stream import replay
from .stream_vision import StreamReader
from .reaction_truth import clips, holdout, score
from .engine import UNITS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "人工示范与协同"


class GameReader(StreamReader):
    def read(self, frame, **kw):
        if frame.shape[:2] in ((1440, 2560), (1152, 2048)):
            frame = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)
        self.latest = super().read(frame, **kw)
        return self.latest


def observe(path, start, seconds):
    reader = GameReader()
    series = []

    def collect(note):
        raw = reader.latest
        series.append((note["pts_s"], raw.get("gold"), tuple(raw.get("shop") or ())))

    run = replay(
        path,
        start_s=start,
        duration_s=seconds,
        speed=0,
        reader=reader,
        on_update=collect,
    )
    states = []
    trades = []
    for e in run["events"]:
        states.append(
            {
                k: e[k]
                for k in ("time_s", "stage", "phase", "level", "health", "gold", "shop")
            }
        )
        for r in e["receipts"]:
            if r["kind"] == "buy" and r["status"] == "possible":
                trades.append(
                    dict(
                        time_s=e["time_s"],
                        name=r["name"],
                        slot=r["slot"],
                        gold=e["gold"],
                    )
                )
    if run["skipped"] or not run["read_only"]:
        raise RuntimeError("回放不完整")
    return dict(frames=run["frames"], states=states, trades=trades), series


def sampling(series, events, period):
    # Restrict to visible payment evidence. No simulation of clicks or landing.
    chosen = []
    for item in series:
        if not chosen or item[0] - chosen[-1][0] >= period - 0.0005:
            chosen.append(item)
    delays = []
    for e in events:

        def visible(row):
            t, g, shop = row
            return (
                -0.0005 <= t - e["time_s"] <= 0.7
                and g == e["gold"]
                and len(shop) == 5
                and shop[e["slot"] - 1] == "-"
            )

        delays.append(
            next(
                (
                    round((b[0] - e["time_s"]) * 1000, 2)
                    for a, b in zip(chosen, chosen[1:])
                    if visible(a) and visible(b)
                ),
                None,
            )
        )
    return delays


def pairs(records):
    # The previous run restarted its input process. Ticket values can repeat.
    current = None
    for r in records:
        if r["event"] == "accepted":
            current = r
        elif (
            current
            and r.get("ticket") == current["ticket"]
            and r["event"] in ("confirmed", "sent", "failed", "unresolved")
        ):
            if r.get("kind") == current["job"]["kind"]:
                yield current, r
            current = None


def agent_data():
    d = ROOT / "work" / "trials" / "normal06"
    batches = list(
        pairs(
            [
                json.loads(line)
                for line in (d / "device.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
        )
    )
    events = []
    with (d / "events.jsonl").open(encoding="utf-8") as lines:
        for line in lines:
            row = json.loads(line)
            o = row["obs"]
            events.append(
                (
                    int(row["token"]) / 1000,
                    o.get("stage"),
                    o.get("g"),
                    o.get("shop"),
                    o.get("lv"),
                    o.get("health"),
                )
            )
    buys = []
    for i, (a, b) in enumerate(batches):
        j = a["job"]
        if j["kind"] != "buy":
            continue
        before = [
            r
            for r in events
            if 0 <= a["at"] - r[0] < 0.45
            and r[1] == a["stage"]
            and r[2] == a["gold"]
            and len(r[3] or []) == 5
            and r[3][j["slot"] - 1] == j["name"]
        ]
        sent = a["at"]
        after = next(
            (
                r
                for r in events
                if sent < r[0] <= b["at"]
                and r[1] == a["stage"]
                and r[2] == a["gold"] - UNITS[j["name"]]["cost"]
                and len(r[3] or []) == 5
                and r[3][j["slot"] - 1] == "-"
            ),
            None,
        )
        buys.append(
            dict(
                stage=a["stage"],
                name=j["name"],
                slot=j["slot"],
                gold=a["gold"],
                source=a["source"],
                status=b["event"],
                reason=b["why"],
                accepted=sent,
                confirmed=b["at"] if b["event"] == "confirmed" else None,
                observed=after[0] if after else None,
                wait_ms=round((b["at"] - after[0]) * 1000)
                if after and b["event"] == "confirmed"
                else None,
                before=before[-1] if before else None,
                next_kind=batches[i + 1][0]["job"]["kind"]
                if i + 1 < len(batches)
                else None,
            )
        )
    return buys


def main():
    cv2.setNumThreads(2)
    OUT.mkdir(exist_ok=True, parents=True)
    samples = []
    gaps = []
    tally = Counter()
    for tag, source in [("reference", clips()), ("additional", holdout())]:
        for c in source:
            x, series = observe(ROOT / c["source"], c["start"], c["duration"])
            x["sampling_ms"] = {
                str(ms): sampling(series, c["expected"], ms / 1000) for ms in [100, 50]
            }
            result = score(c, x["trades"])
            x.update(clip=c, source_group=tag, score=result)
            samples.append(x)
            tally.update({k: result[k] for k in ("tp", "fp", "fn")})
            if len(c["expected"]) >= 2:
                gaps.extend(
                    round(1000 * (b["time_s"] - a["time_s"]), 2)
                    for a, b in zip(c["expected"], c["expected"][1:])
                )
            print(c["game"], c["start"], len(x["trades"]), result["tp"], flush=True)
    own = agent_data()
    waits = [b["wait_ms"] for b in own if b["wait_ms"] is not None]
    summary = dict(
        clips=len(samples),
        frames=sum(x["frames"] for x in samples),
        score=tally,
        intervals_ms=gaps,
        median_ms=median(gaps),
        agent_status=Counter(b["status"] for b in own),
        agent_observed=len(waits),
        agent_wait_median_ms=median(waits) if waits else None,
    )
    for ms in ["100", "50"]:
        available = [v for x in samples for v in x["sampling_ms"][ms] if v is not None]
        summary["sampling_" + ms] = dict(
            n=len(available), median_ms=median(available) if available else None
        )
    (OUT / "示范事件.json").write_text(
        json.dumps(
            dict(summary=summary, human=samples, agent=own),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(summary)


if __name__ == "__main__":
    main()
