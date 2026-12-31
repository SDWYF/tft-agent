"""Rebuild the offline reference and replay archived observations, with no client or model."""

from collections import Counter
import json
from pathlib import Path
import re
from .level_book import export_book
from .level_view import render
from .session_paths import session_path
from .forecast_ledger import ForecastLedger

OUT = Path(__file__).resolve().parents[1] / "outputs" / "二十套专精"
GAMES = [f"normal{i:02d}" for i in range(7, 12)]


def save(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf8"
    )


def export_reference():
    OUT.mkdir(parents=True, exist_ok=True)
    payload = export_book()
    save(OUT / "人口配置.json", payload)
    (OUT / "专精阵容.html").write_text(render(payload), encoding="utf8")
    return payload


def purchases(label):
    """Align each historical single buy by capture token. Check payment before a later command, then track delayed roster evidence separately."""
    folder = session_path(label)
    if (
        json.loads((folder / "game.json").read_text(encoding="utf8")).get("closed")
        is not True
    ):
        raise ValueError("只读已结束对局")
    jobs = []
    with (folder / "device.jsonl").open(encoding="utf8") as f:
        for line in f:
            a = json.loads(line)
            if a.get("event") == "accepted":
                a["pts"] = round(a["at"] * 1000 - a["obs_to_submit_ms"])
                jobs.append(a)
    results = []
    windows = []
    for idx, a in enumerate(jobs):
        if a["job"]["kind"] != "buy":
            continue
        a["cut"] = jobs[idx + 1]["at"] if idx + 1 < len(jobs) else a["at"] + 2
        a["end"] = a["at"] + 5
        for nxt in jobs[idx + 1 :]:
            j = nxt["job"]
            if nxt["at"] >= a["end"]:
                break
            if j["kind"] in ("move", "sell") or (
                j["kind"] == "buy" and j["name"] == a["job"]["name"]
            ):
                a["end"] = nxt["at"]
                break
        windows.append((a, []))

    def check(a, frames):
        if a["job"]["kind"] != "buy":
            return
        job = a["job"]
        result = dict(
            game=label, ticket=a["ticket"], name=job["name"], status="无对应帧"
        )
        results.append(result)
        candidates = [
            v
            for v in frames
            if v["pts"] <= a["at"] and abs(v["pts"] * 1000 - a["pts"]) <= 50
        ]
        if not candidates:
            return
        first = min(candidates, key=lambda f: abs(f["pts"] * 1000 - a["pts"]))
        result["offset_ms"] = round(first["pts"] * 1000 - a["pts"])
        if a.get("verified") is not True:
            result.update(status="原记录名单未确认")
            return
        if first["gold"] != a["gold"] or first["stage"] != a["stage"]:
            result.update(status="原始状态不符")
            return
        ledger = ForecastLedger()
        ledger.observe(first)
        ledger.track_job(job, a["ticket"])
        f = ledger.snapshot()
        if not f["pending"]:
            result.update(status="不满足预测条件")
            return
        effect = f["pending"][0]["effect"]
        result.update(
            status="后续证据不足",
            dst=effect["dst"],
            stars=effect["stars"],
            gold=effect["gold_after"],
        )
        for row in frames:
            if row["pts"] <= a["at"]:
                continue
            if (
                row["pts"] >= a["cut"]
                or row["pts"] - first["pts"] >= 2
                or row["stage"] != first["stage"]
                or row["phase"] != first["phase"]
            ):
                break
            ledger.observe(row)
            for event in ledger.snapshot()["events"]:
                result.update(settlement=event["status"], observed_dst=event.get("dst"))
            p = row["roster"].get(effect["dst"]) or {}
            if (
                row["gold"] != effect["gold_after"]
                or not row["shop"]
                or len(row["shop"]) != 5
                or row["shop"][job["slot"] - 1] != "-"
            ):
                continue
            if (
                p.get("name") == job["name"]
                and p.get("stars") == effect["stars"]
                and p.get("confirmed", True)
            ):
                result.update(
                    status="四项吻合",
                    elapsed_ms=round(1000 * (row["pts"] - first["pts"])),
                )
                break
            result.update(status="扣款清槽后落点或星级未吻合")
        if result["status"].startswith("扣款"):
            for row in frames:
                if row["pts"] < a["cut"]:
                    continue
                if row["stage"] != first["stage"] or row["phase"] != first["phase"]:
                    break
                p = row["roster"].get(effect["dst"]) or {}
                if (
                    p.get("name") == job["name"]
                    and p.get("stars") == effect["stars"]
                    and p.get("confirmed", True)
                ):
                    result["later_ms"] = round(1000 * (row["pts"] - first["pts"]))
                    break

    with (folder / "events.jsonl").open(encoding="utf8") as file:
        cursor = 0
        for line in file:
            m = re.search(r'"token"\s*:\s*"?(\d+)', line[:160])
            if not m:
                raise ValueError("无时间戳")
            ts = int(m[1])
            while cursor < len(windows) and ts >= windows[cursor][0]["end"] * 1000:
                cursor += 1
            if cursor >= len(windows):
                break
            observation = None
            for j in range(cursor, len(windows)):
                a, frames = windows[j]
                if ts < a["pts"] - 50:
                    break
                if ts >= a["end"] * 1000:
                    continue
                if observation is None:
                    row = json.loads(line)
                    o = row["obs"]
                    observation = dict(
                        pts=ts / 1000,
                        phase=row.get("phase"),
                        stage=o.get("stage"),
                        gold=o.get("g"),
                        level=o.get("lv"),
                        roster=row.get("roster") or {},
                        shop=o.get("shop"),
                        health=o.get("health"),
                        own_board=True,
                        roster_verified=True,
                    )
                frames.append(observation)
    for a, frames in windows:
        check(a, frames)
    return results


def audit(rows):
    total = Counter()
    for r in rows:
        view = r["review"]
        status = view["status"]
        total["样本"] += 1
        total[r["source"]] += 1
        total["有专精计划"] += bool(view["strategy"]["level_plan"])
        assert (
            view["forecast"]["revision"] == status["revision"]
            and not view["forecast"]["pending"]
        )
        facts = {
            p["pos"]: p for group in ("board", "bench") for p in status[group]["pieces"]
        }
        holders = view["gear"]["holders"]
        counts = Counter(p["name"] for p in facts.values())
        total["同名样本"] += any(n > 1 for n in counts.values())
        total["有同名且至少一人持装"] += any(
            counts[p["name"]] > 1 and p.get("gear") for p in facts.values()
        )
        total["棋子"] += len(facts)
        total["有效持装记录"] += len(holders)
        for pos, p in holders.items():
            assert (
                p["unit_id"] == facts[pos]["unit_id"]
                and p["name"] == facts[pos]["name"]
            )
            if p["gear"] is not None:
                assert p["gear"] == facts[pos]["gear"]
        for name, p in view["gear"]["primary"].items():
            assert (
                p == dict(holders[p["pos"]], missing=p["missing"])
                and p["zone"] == "board"
            )
            assert p["stars"] == max(
                t["stars"]
                for t in holders.values()
                if t["name"] == name and t["zone"] == "board"
            )
        assert len({v["unit_id"] for v in holders.values()}) == len(holders)
    return total


def run(reuse=False):
    from .audit_closed_strategy import export

    d = OUT / "录像复盘"
    payload = export_reference()
    rows = []
    buys = []
    for label in GAMES:
        data = (
            json.loads((d / f"{label}复盘题.json").read_text(encoding="utf8"))
            if reuse
            else export(label, destination=d)
        )
        rows.extend(data)
        buys.extend(purchases(label))
        print(label, len(data), flush=True)
    stats = audit(rows)
    stages = [s for r in payload["routes"] for s in r["stages"]]
    summary = dict(
        frames=stats,
        settlement=Counter(
            x.get("settlement", "无完整回执") for x in buys if "dst" in x
        ),
        corrected=sum(
            1
            for x in buys
            if x.get("settlement") == "confirmed" and x["dst"] != x["observed_dst"]
        ),
        purchases=Counter(r["status"] for r in buys),
        later=sum("later_ms" in r for r in buys),
        slots=Counter(u["slot_source"] for s in stages for u in s["units"]),
        stages=len(stages),
    )
    save(OUT / "购买复核.json", buys)
    save(OUT / "统计.json", summary)
    print(summary)


if __name__ == "__main__":
    import sys

    run("--reuse" in sys.argv)
