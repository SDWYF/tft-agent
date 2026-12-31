"""Cross-check tray and holder icons in the original port03 video, separate from scheduling."""

from collections import Counter
from .rolling_audit import D, OUT, analyze
from .equip_target import icon_presence
from .board_vision import layout
from .game_gear import inventory
from .tray_feedback import shifted
import cv2
import json


def main():
    _, steps = analyze()
    cv2.setNumThreads(2)
    f = cv2.VideoCapture(
        str(D / "test.mkv"), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3]
    )
    if not f.isOpened():
        f = cv2.VideoCapture(str(D / "test.mkv"))

    def frame(t):
        i = round(t * 30)
        if i < int(f.get(1)) or i - int(f.get(1)) > 90:
            f.set(1, i)
        while f.get(1) < i:
            assert f.grab()
        ok, p = f.read()
        assert ok
        return p

    results = []
    for s in steps:
        if not s["item"]:
            continue
        start = s["input_s"]
        end = start + s["elapsed_ms"] / 1000
        old = frame(start - 0.11)
        first = frame(end - 0.09)
        second = frame(end - 0.02)
        items_before = inventory(layout(old))
        items_after = inventory(layout(second))
        strip = s["action"] == "拆卸"
        if strip:
            pos = len(items_after)
            name = items_after[-1] if items_after else "?"
            tray = (
                items_before == items_after[:-1]
                and len(items_after) == len(items_before) + 1
                and name not in ("?", None)
            )
            votes = icon_presence(
                second, pos, s["dst"], [old, first], confirmed_item=name
            )
            match = votes.get("scores") or []
            supported = bool(
                match
                and max(match[1]) >= 0.82
                and max(match[0]) < 0.68
                and max(match[2]) < 0.68
            )
        else:
            name = s["item"]
            pos = items_before.index(name) + 1 if name in items_before else 0
            tray = bool(pos and shifted(items_before, items_after, pos - 1))
            votes = icon_presence(
                old, pos, s["dst"], [first, second], confirmed_item=name
            )
            supported = votes.get("supported", False)
        results.append(
            dict(
                batch=s["batch"],
                step=s["step"],
                action=s["action"],
                target=s["unit"],
                dst=s["dst"],
                start=start,
                end=end,
                before=items_before,
                after=items_after,
                gear=name,
                slot=pos,
                tray=tray,
                icon=supported,
                scores=votes.get("scores"),
                ok=bool(tray and supported),
            )
        )
    f.release()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "实录装备核验.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(Counter((r["action"], r["ok"]) for r in results))
    print(
        [(r["batch"], r["step"], r["tray"], r["icon"]) for r in results if not r["ok"]]
    )


if __name__ == "__main__":
    main()
