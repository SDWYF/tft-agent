from orders.session_paths import D, BASE
import json


def rows(n):
    with (D / n).open(encoding="utf8") as f:
        for x in f:
            yield json.loads(x)


def thin():
    start = json.loads((D / "game.json").read_text(encoding="utf8"))["start"]
    data = []
    for e in rows("events.jsonl"):
        o = e["obs"]
        q = e.get("decision_trace") or {}
        u = q.get("parts") or {}
        ma = u.get("market", {}).get("book", {})
        h = u.get("gear", {})
        cmd = o.get("commander") or {}
        panel = e.get("panel", {})
        ui = panel.get("assistant") or {}
        roster = {
            k: [p["name"], p.get("stars"), p.get("gear")]
            for k, p in e["roster"].items()
        }
        plan = q.get("macro") or {}
        c = o.get("channels") or {}
        shop = o.get("shop") or []
        vals = dict(
            t=round(int(e["token"]) / 1000 - start, 3),
            stage=o.get("stage"),
            phase=e.get("phase"),
            hp=o.get("health"),
            lv=o.get("lv"),
            g=o.get("g"),
            items=o.get("gear"),
            xp=o.get("xp"),
            sec=o.get("seconds_left"),
            raw=o.get("raw_phase"),
            ps=o.get("phase_source"),
            held=o.get("hold"),
            pending=o.get("input_pending"),
            gate={k: v for k, v in c.items() if v is True},
            shop=shop,
            roster=roster,
            workers=list(u),
            watch=panel.get("watch"),
            voice=ui.get("voice"),
            status=ui.get("status"),
            action=ui.get("action"),
            owner=ui.get("owner"),
            sk=panel.get("economy"),
            floor=plan.get("floor"),
            profile=plan.get("profile"),
            paid=plan.get("paid"),
            focus=plan.get("focus"),
            stop=plan.get("stop_chase"),
            target=(o.get("lineup") or {}).get("target"),
            route=q.get("guide"),
            rev=o.get("strategy_revision"),
            review=cmd.get("events"),
            commander=cmd.get("game"),
            choice=(q.get("selected") or {}).get("kind"),
            queue=[x.get("kind") for x in e.get("queue", []) if not x.get("preview")],
            book=ma.get("economy"),
            tf=next((v for v in ma.get("shop", []) if v.get("name") == "崔斯特"), None),
            transition=(h.get("transfer") or None),
            gear=(h.get("allocations") or [])[:1],
            ms=e.get("ms"),
            local=(e.get("timing") or {}).get("local_ms"),
            work=(e.get("timing") or {}).get("workers_ms"),
        )
        data.append(vals)
    return data


if __name__ == "__main__":
    data = thin()
    (BASE / "review09" / "tenth.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(len(data), data[0]["t"], data[-1]["t"])
