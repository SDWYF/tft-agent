"""Exercise the real JSONL process during paced playback. Offline files only."""

from __future__ import annotations
from time import perf_counter, sleep
from collections import Counter
from .verify_offline import ROOT, dump, stats
from .verify_flow import FIXTURE, OUT
from .verify_resident import service
from .stream_vision import _video_bank, split_balance, balance_parts
from vision.hd_frames import media


def balances():
    anchors = _video_bank().shop.numbers
    counts = Counter()
    for v, tile in anchors:
        parts = balance_parts([(n, b) for n, b in anchors if n != v])
        q = split_balance(tile, parts)
        if v < 10:
            counts["rejected_single" if q is None else "wrong"] += 1
        else:
            counts["correct" if q == v else "miss" if q is None else "wrong"] += 1
    return dict(counts)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with service() as call:
        key = "recording"
        call(
            "flow_start",
            game_id=key,
            source=str(ROOT / "data/vision_s19/games/R1.mp4"),
            start_s=83,
            duration_s=3.4,
            fixture=FIXTURE,
        )
        t = perf_counter()
        statuses = []
        ticket = None
        seen = []
        cursor = 0
        during = False
        while perf_counter() - t < 25:
            state, _ = call("status")
            begin = perf_counter()
            p, _ = call("flow_status", game_id=key, after_receipt=cursor)
            statuses.append((perf_counter() - begin) * 1000)
            if p.get("review_request") and not ticket:
                ticket = p["review_request"]
            if p["receipts"] and state["running"]:
                during = True
            assert not p["receipt_gap"]
            seen.extend(p["receipts"])
            cursor = p["receipt_cursor"]
            if not state["running"]:
                break
            sleep(0.04)
        report, _ = call("join")
        assert ticket is not None
        late, _ = call(
            "flow_reply", game_id=key, answer=dict(id=ticket["id"], text="迟到的建议")
        )
        result = dict(
            frames=report["frames"],
            skipped=report["skipped"],
            status_ms=stats(statuses),
            feedback_during_playback=during,
            late_advice_accepted=late["accepted"],
            receipt_sequences=[x["seq"] for x in seen],
            slots=[x.get("slot") for x in seen],
        )
        assert during and not late["accepted"] and result["slots"] == [1, 2, 4, 5]
        assert result["receipt_sequences"] == [1, 2, 3, 4]
        print(result, flush=True)
        call("reset")
        s = dict(
            mode="normal",
            stage="2-2",
            phase="prepare",
            health=75,
            level=4,
            xp=6,
            gold=16,
            roster={"r1c1": dict(name="安妮", stars=1, gear=[])},
            items=[],
            shop=["安妮", "佐伊", "妮蔻", "塔里克", "伊莉丝"],
        )
        call("flow_feed", game_id="history", state=s, pts_ms=0)
        for i in range(50):
            snap, _ = call("flow_status", game_id="history")
            if snap.get("complete"):
                break
            sleep(0.005)
        ack, _ = call(
            "flow_expect",
            game_id="history",
            version=snap["version"],
            pts_ms=5,
            action=dict(op="buy", name="安妮", slot=1),
        )
        assert ack["accepted"]
        s["gold"] = 14
        s["shop"][0] = "-"
        s["roster"]["b1"] = s["roster"]["r1c1"]
        p, _ = call("flow_feed", game_id="history", state=s, pts_ms=135)
        assert p["receipts"][0]["evidence"]["roster_verified"]
        result["constructed_receipt"] = p["receipts"][0]
        detail = []
        for point in (541, 1043, 1321):
            call("reset")
            report, _ = call(
                "flow_replay",
                game_id="HD",
                source=str(media("A")),
                start_s=point,
                duration_s=0.6,
                speed=1,
            )
            board = report["standings"]
            detail.append(
                dict(
                    time_s=point,
                    frames=report["frames"],
                    skipped=report["skipped"],
                    **board,
                )
            )
        result.update(hd=detail, balance_leaveout=balances())
        dump(OUT / "常驻反馈.json", result)
        print(detail, result["balance_leaveout"])


if __name__ == "__main__":
    main()
