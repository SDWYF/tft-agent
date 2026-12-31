"""Cross-reference purchases with visible health bars on the local 1-3 clip.

Only the geometry of seven selected cells is calibrated. A dark tooltip is not
evidence of vacancy. Never assign identities by purchase order alone.
"""

import cv2
import numpy as np

from vision.frames import get, img, read, save
from .feedback import audit
from .replay import CLIPS, DEST


# Explicit manual calibration, relative to the original 852 x 480 E clip.
CENTERS = {
    "r4c1": (250, 266),
    "r4c2": (310, 266),
    "b1": (181, 319),
    "b2": (234, 319),
    "b3": (290, 319),
    "b4": (342, 319),
    "b5": (397, 319),
}


def visible_cells(frame):
    if frame.shape != (480, 852, 3):
        raise ValueError("该定位仅适用于校准片段")
    b, g, r = cv2.split(frame.astype("int16"))
    green = (g > 115) & (g > r + 45) & (g > b + 35)
    stats = cv2.connectedComponentsWithStats(green.astype("uint8"))[2]
    bars = [(int(x + w // 2), int(y)) for x, y, w, h, n in stats if 20 <= w <= 32 and 2 <= h <= 4]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    result = {}
    for name, (x, y) in CENTERS.items():
        dark = (gray[y - 8 : y + 18, x - 15 : x + 15] < 55).mean()
        present = any(abs(u - x) <= 7 and abs(v - y) <= 7 for u, v in bars)
        result[name] = None if dark > 0.4 else present
    return result


class PartialTracker:
    """Offline hypotheses over a small observation window, never a verified board."""

    def __init__(self):
        self.last = {}
        self.known = {}
        self.pending = []
        self.events = []
        self.last_frame = None

    def push(self, i, cells, purchase=None):
        if self.last_frame is None or self.last_frame + 1 != i:
            self.last = {}
        self.last_frame = i
        if purchase:
            self.pending.append(purchase)
        stable = {k: v for k, v in cells.items() if v is not None and self.last.get(k) is v}
        self.last = cells.copy()
        added = [k for k, v in stable.items() if v and self.known.get(k) is False]
        removed = [k for k, v in stable.items() if not v and self.known.get(k)]
        event = dict(frame=i, added=added, removed=removed)
        new = {k: "?" for k in added}
        # No simultaneous hidden changes are assumed. Only one-to-one events
        # yield a tentative name. Retain ambiguity for every grouped change.
        if len(added) == 1 and not removed and len(self.pending) == 1:
            name = self.pending.pop()
            new[added[0]] = name
            event.update(kind="purchase", name=name)
        elif len(added) == len(removed) == 1 and not self.pending:
            name = self.known[removed[0]]
            new[added[0]] = name
            event.update(kind="move", name=name)
        elif added or removed:
            event.update(kind="ambiguous", candidates=self.pending.copy())
            self.pending.clear()
        if added or removed:
            self.events.append(event)
        for k, v in stable.items():
            if not v:
                self.known[k] = False
            elif k in new:
                self.known[k] = new[k]
            elif k not in self.known:
                self.known[k] = "?"
        return {k: self.known[k] if k in stable else None for k in cells}


def main():
    tape = read(DEST / "E.json")
    receipts = audit(tape)
    if receipts["status"] != "done":
        raise ValueError(receipts)
    purchases = {e["frame"]: e["command"]["name"] for e in receipts["log"]}
    start, indices, *_ = CLIPS["E"]
    tracker = PartialTracker()
    details, tiles = [], []
    for i, (_, pos, f) in zip(indices, get("E", [start + i / 30 for i in indices]), strict=True):
        if abs((pos - start) * 30 - i) > 0.5:
            raise ValueError("帧定位失败")
        cells = visible_cells(f)
        inferred = tracker.push(i, cells, purchases.get(i))
        details.append(
            dict(
                frame=i,
                pts=round(pos, 6),
                purchase=purchases.get(i),
                visible=cells,
                hypotheses=inferred,
            )
        )
        if i in (2, 11, 23, 44, 71, 84):
            roi = f[248:376, 144:440].copy()
            for k, (x, y) in CENTERS.items():
                if inferred[k]:
                    cv2.rectangle(roi, (x - 164, y - 254), (x - 124, y - 241), (88, 246, 245), 1)
                    cv2.putText(
                        roi, k, (x - 160, y - 236), 0, 0.35, (230, 255, 255), 1, cv2.LINE_AA
                    )
            panel = np.zeros((156, 296, 3), np.uint8)
            panel[28:] = roi
            cv2.putText(
                panel, f"E #{i}     {pos:.3f} s", (10, 19), 0, 0.5, (220, 230, 230), 1, cv2.LINE_AA
            )
            tiles.append(panel)
    # Visual reference points are used only after consuming every frame.
    if [(e["frame"], e["kind"], e.get("name")) for e in tracker.events] != [
        (11, "purchase", "佐伊"),
        (23, "move", "佐伊"),
        (44, "purchase", "伊莉丝"),
        (84, "ambiguous", None),
    ]:
        raise AssertionError(tracker.events)
    if any(tracker.known[k] != "?" for k in ("b3", "b4", "b5")):
        raise AssertionError("遮挡后存在多种排列，不能猜测")
    img(DEST / "positions.png", np.vstack([np.hstack(tiles[i : i + 2]) for i in (0, 2, 4)]))
    save(
        DEST / "positions.json",
        dict(
            clip="E",
            centers=CENTERS,
            events=tracker.events,
            scope="七个手工校准位置。格位内容为推断，? 代表身份未知，false 代表暂未见血条，null 代表遮挡或未稳定。不能用于直接下单。",
            final=tracker.known,
            confirmed=False,
            rows=details,
        ),
    )
    print(tracker.events, tracker.known)


if __name__ == "__main__":
    main()
