"""Offline only. Replay the 2026-12-31 ranked session and audit actual device timing."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys
import cv2
import numpy as np
from .session_paths import session_path
from .recordings import open_recording
from .board_vision import detect, layout
from .game_gear import inventory
from .trial_status import read_json


D = session_path("normal12")
VOW = "圣盾使的誓约"


def rows(name):
    with (D / name).open(encoding="utf-8") as src:
        for line in src:
            yield json.loads(line)


def stats(xs):
    return dict(n=len(xs), **{
        k: round(float(v), 2) for k, v in zip(
            ("mean", "median", "p75", "p90", "max"),
            [np.mean(xs), *np.percentile(xs, [50, 75, 90, 100])])
    }) if xs else {"n": 0}


def audit(meta):
    jobs, press, events = {}, defaultdict(list), Counter()
    start = meta["start"]
    stages, parts, timings = {}, Counter(), defaultdict(list)
    hits, skips = defaultdict(int), defaultdict(int)
    errors = Counter()
    draft_reasons, prepared, buys = Counter(), Counter(), Counter()
    for d in rows("device.jsonl"):
        k, event = d.get("ticket"), d["event"]
        events[event] += 1
        if event == "accepted":
            jobs[k] = d
            if d["job"]["kind"] == "buy":
                buys[f'{d["phase"]}/{d.get("verified")}'] += 1
        elif event == "press":
            press[k].append(d.get("ts", d["at"]) - start)
        elif event in ("confirmed", "unresolved", "sent", "failed"):
            jobs[k].update(out=event, why=d["why"], end=d["at"]-start)
    for e in rows("events.jsonl"):
        o = e["obs"]
        st = o.get("stage")
        t = int(e["token"])/1000-start
        q = e.get("decision_trace") or {}
        c = q.get("control") or {}
        v = c.get("version", 0)
        chain = c.get("chain") or {}
        if chain.get("shop"):
            prepared[chain["shop"]] += 1
        if q.get("draft"):
            draft_reasons[q["draft"].get("reason", "unknown")] += 1
        hits[v] = max(hits[v], chain.get("hits", 0))
        skips[v] = max(skips[v], chain.get("skips", 0))
        for name in q.get("parts") or {}:
            parts[name] += 1
        if o.get("error") or o.get("worker_errors"):
            errors[str(o.get("error") or o["worker_errors"])[:120]] += 1
        tm = e.get("timing") or {}
        for name in ("gap_ms", "vision_ms", "local_ms"):
            if isinstance(tm.get(name), (int, float)):
                timings[name].append(tm[name])
        if st:
            state = stages.setdefault(st, dict(t=round(t, 2), frames=0))
            state["frames"] += 1
            if e["phase"] == "prepare" and o.get("health") and o.get("lv"):
                state["last_ready"] = [o.get(k) for k in ("health","rank","lv","g")]
    first = [p[0] for p in press.values()]
    kinds = Counter()
    gaps, window, trade, paired = [], [], [], []
    last = None
    for k, a in jobs.items():
        kind = a["job"]["kind"]
        kinds[(kind,a["out"],a["why"])] += 1
        if last:
            b = jobs[last]
            g = (press[k][0] - press[last][0]) * 1000
            gaps.append(g)
            if a["stage"] == b["stage"] and a["phase"] == b["phase"] and g <= 2000:
                window.append(g)
                if kind in ("buy","roll") and b["job"]["kind"] in ("buy","roll"):
                    trade.append(g)
                    paired.append([last, k, round(g, 1)])
        last = k
    return dict(events=events, actions=len(first), observed_parts=parts,
                draft_reasons=draft_reasons, prepared_frames=prepared, buy_context=buys,
                busy_frames=read_json(D/"pilot.json")["frames_busy"],
                by_kind=[[*p,n] for p,n in sorted(kinds.items())],
                sources=Counter(a["source"] for a in jobs.values()),
                chain_hits_by_version=hits, chain_skips_by_version=skips,
                press_edges=sum(map(len,press.values())), trade_pairs=paired,
                timings_ms=dict(all=stats(gaps), same_phase_within_2s=stats(window),
                                trades_within_2s=stats(trade),
                                issue=stats([a["obs_to_submit_ms"] for a in jobs.values()]),
                                **{k:stats(v) for k,v in timings.items()}),
                stages=stages, errors=errors), jobs


def drafts(v):
    from .carousel_intercept import DraftTracker
    results={}
    for st, t, hp in [('2-4',351,86),('3-4',830,74),('4-4',1298,56)]:
        tracker=DraftTracker()
        s=dict(mode='normal',stage=st,health=hp,own_board=True)
        tracker.prime(s, dict(top_items=['巨人腰带','女神之泪']))
        counts=Counter()
        first={}
        v.set(0,t*1000)
        for i in range(30*29):
            if not v.grab():break
            if i%6:continue
            f=cv2.resize(v.retrieve()[1],(2048,1152),interpolation=cv2.INTER_AREA)
            a=tracker.observe(f,s,round((t+i/30)*1000))
            reason=a['reason']
            counts[reason]+=1
            first.setdefault(reason,round(t+i/30,2))
            if a.get('move'):break
        results[st]=dict(counts=counts, first=first,anchor=tracker.last_bar,
                         gate=tracker.gate, move=a.get('move'))
    return results


def replay(jobs, rebuild):
    from .standard_port import match_receipt, recover_tall_bench
    from .gear_steward import read_icons
    v = open_recording(D / "game.mkv")
    def frame(t):
        assert v.set(0, t*1000)
        ok, pic = v.read()
        assert ok
        f = cv2.resize(pic, (2048,1152), interpolation=cv2.INTER_AREA)
        loc, off = detect(layout(f))
        return f,loc,off
    checks = []
    try:
        if rebuild:
            f,loc,_ = frame(762)
            x,y = loc["r1c3"]
            x,y = round(x*2048/852),round(y*2.4)
            icon = cv2.resize(f[y+10:y+40,x-45:x-15],(20,20),interpolation=cv2.INTER_AREA)
            np.save(Path(__file__).with_name("holder_vow_s19.npy"), icon[2:18,2:18],
                    allow_pickle=False)
        for ticket, before, times, name, stars in [
            (69,708.95,[709.95,710.5],"内瑟斯",2),
            (90,955.65,[956.55,957.1],"布隆",1),
            (153,1418.5,[1419.6,1420.4],"内瑟斯",2),
        ]:
            job = jobs[ticket]["job"]
            move = job["kind"] == "move"
            src = job["src" if move else "pos"]
            f,loc,_ = frame(before)
            a = dict(stage=jobs[ticket]["stage"], loc=loc, items=inventory(f),
                     roster={src:dict(name=name, stars=stars, gear=[VOW if move else "锁子甲"])})
            before_items = read_icons(f,loc,a["roster"])[src]
            assert [it["name"] for it in before_items] == a["roster"][src]["gear"]
            for t in times:
                f,loc,off = frame(t)
                b = dict(a, loc=loc, items=inventory(f), phase="prepare",
                         own_board=True, geometry_verified=True)
                prior = match_receipt(a,b,job,f)
                recover_tall_bench(b,loc,off,f,dict(base=a,job=job))
                result = match_receipt(a,b,job,f)
                assert result and result[0] == ("placed" if move else "worn")
                dst = job.get("dst",src)
                assert result[1][dst]["gear"] == [VOW]
                checks.append(dict(ticket=ticket, t=t, result=result[0],
                                   recovered=prior is None, holder=name,
                                   evidence=read_icons(f,loc,result[1])[dst]))
        # No vow in play before the first craft. Count all visible searches.
        negatives = 0
        for t in range(130,700,15):
            f,loc,_ = frame(t)
            icons = read_icons(f,loc,{p:{} for p in loc})
            assert not any(i["name"] == VOW for group in icons.values() for i in group)
            negatives += len(loc)
        return dict(checks=checks, negative_positions=negatives, drafts=drafts(v))
    finally:
        v.release()


if __name__ == "__main__":
    meta = read_json(D / "game.json")
    assert meta["closed"] and meta["frames"] == 52301
    assert read_json(D/"one_game.json")["queue_id"] == 1100
    dest = D.parents[2] / "outputs" / "排位第十二局"
    report, jobs = audit(meta)
    report["replay"] = replay(jobs, "--rebuild" in sys.argv)
    (dest / "实测与回放复核.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print({k:v for k,v in report.items() if k not in ("stages","trade_pairs","by_kind")})
