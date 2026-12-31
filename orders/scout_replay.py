"""Independent replay of outgoing avatar checks and labelled away-view pairs."""

import json
import cv2
from .recordings import open_recording
from .scene_audit import save, session_path
from .scout_lane import (
    analyze,
    button,
    click_guard,
    same_face,
    identity,
    strip,
    read_scoreboard,
)
from .standings_feed import StandingsFeed
from standings.verify import specs
from vision.hd_frames import capture
from .match_hud import read_round


def foreign():
    results = []
    sources = {}
    for token, rank, *items in specs("scout_truth.txt"):
        code = token[0]
        if code not in sources:
            sources[code] = capture(code)
        v = sources[code]
        v.set(0, int(token[1:]) * 1000)
        ok, a = v.read()
        for _ in range(6):
            ok, b = v.read()
        assert ok
        rank = int(rank)
        expected = {g[1:]: int(g[0]) for g in items}
        panel = read_scoreboard(a)
        enemy = panel["rows"][rank - 1]
        ref = identity(strip(a), rank - 1, panel["rank"] - 1, True)
        next_panel = read_scoreboard(b)
        matched = bool(
            next_panel["scout_rank"] == rank and same_face(b, next_panel, rank, ref)
        )
        out = analyze([a, b], dict(enemy, id="example"), 200) if matched else None
        traits = (out or {}).get("traits")
        f = cv2.resize(a, (2048, 1152), interpolation=cv2.INTER_AREA)
        home = click_guard(f, dict(stage="2-3", back=True))
        results.append(
            dict(
                frame=token,
                expected=expected,
                traits=traits,
                matched=matched,
                hp=panel["health"],
                rank=panel["scout_rank"],
                home=home,
                home_rank=panel["rank"],
                wrong=bool(traits and traits != expected),
            )
        )
    for v in sources.values():
        v.release()
    return results


def home(run):
    d = session_path(run)
    meta = json.loads((d / "game.json").read_text(encoding="utf-8"))
    assert meta["closed"]
    samples = {}
    for line in (d / "events.jsonl").open(encoding="utf-8"):
        v = json.loads(line)
        o = v["obs"]
        k = o.get("stage")
        if not (
            k
            and k[0] in "2345"
            and k[-1] not in "47"
            and o.get("phase") == "prepare"
            and o.get("health")
            and (o.get("seconds_left") or 0) >= 13
            and not o.get("hold")
            and not o.get("input_pending")
        ):
            continue
        samples.setdefault(k, []).append(int(v["token"]) / 1000 - meta["start"])
    cap = open_recording(d / "game.mkv")
    result = []
    for stage, stamps in samples.items():
        t = stamps[len(stamps) // 2]
        cap.set(0, t * 1000)
        feed = StandingsFeed()
        for i in range(7):
            ok, f = cap.read()
            assert ok
            if i in (0, 4):
                a = cv2.resize(f, (2560, 1440))
                p = feed.observe(a, round(t * 1000) + i * 33, own_board=True)
        n = cv2.resize(
            cv2.resize(f, (2560, 1440)), (2048, 1152), interpolation=cv2.INTER_AREA
        )
        b = read_scoreboard(n)
        me = p.get("rank")
        eligible = 0
        allowed = []
        if (
            me
            and not feed.away
            and sum((r.get("health") or 0) > 0 for r in feed.rows) >= 3
        ):
            for r in feed.rows:
                if r["is_self"] or not r.get("id") or not r.get("health"):
                    continue
                eligible += 1
                rank = r["rank"]
                job = dict(
                    rank=rank,
                    me=me,
                    stage=stage,
                    back=False,
                    observed_alive=True,
                    ref=identity(strip(a), rank - 1, me - 1, False),
                )
                if click_guard(n, job):
                    allowed.append(rank)
        result.append(
            dict(
                stage=stage,
                t=round(t, 3),
                rank=me,
                alive=p.get("alive_count"),
                complete=b["complete"],
                eligible=eligible,
                guarded=allowed,
                stage_read=read_round(n),
                false_return=bool(click_guard(n, dict(back=True))),
                button=button(n),
            )
        )
    cap.release()
    return result


if __name__ == "__main__":
    cv2.setNumThreads(2)
    result = foreign()
    save("侦察样本.json", result)
    print(
        len(result),
        sum(bool(r["home"]) for r in result),
        sum(bool(r["traits"]) for r in result),
        sum(r["wrong"] for r in result),
        flush=True,
    )
    for run in ("normal06", "normal07", "normal08"):
        r = home(run)
        print(
            run,
            len(r),
            sum(bool(q["guarded"]) for q in r),
            sum(bool(q["alive"]) for q in r),
            flush=True,
        )
        save(run + "_离场.json", r)
