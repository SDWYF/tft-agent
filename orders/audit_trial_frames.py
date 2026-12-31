"""Offline two-sample revisit, including delayed feedback and the resize interruption."""


def main():
    from .audit_trial_port import D, OUT, lines, read
    import numpy as np
    import json
    import cv2
    from orders.game_gear import inventory
    from orders.equip_target import icon_presence
    from orders.board_vision import layout
    from vision.frames import img

    cv2.setNumThreads(2)
    rows = lines("device.jsonl")
    entries = []
    for row in rows:
        if row["event"] == "begin":
            j = row["job"]
        if row["event"] == "press" and row["op"] == "equip":
            entries.append((row["batch"], row["at"] - read("test.json")["start"], j))
    cap = cv2.VideoCapture(
        str(D / "test.mkv"), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 3]
    )
    if not cap.isOpened():
        cap = cv2.VideoCapture(str(D / "test.mkv"))

    def get(t):
        n = round(t * 30)
        if n < int(cap.get(1)) or n > int(cap.get(1)) + 88:
            cap.set(1, n)
        while int(cap.get(1)) < n:
            assert cap.grab()
        ok, f = cap.read()
        assert ok
        return f

    audit = []
    sheets = []
    for k, t, j in entries:
        st = j.get("strip", False)
        before = get(t - 0.11)
        a = get(t + (3.0 if k == "D1" else 1.20 if st else 0.69 if k == "C5" else 0.58))
        b = get(t + (4.5 if k == "D1" else 1.34 if st else 0.77 if k == "C5" else 0.68))
        prior = inventory(layout(before))
        after = inventory(layout(b))
        slot = j["slots"][0]
        z = (
            icon_presence(
                b,
                len(after),
                j["pos"],
                [before, a],
                confirmed_item=j["expected_gear"][0],
            )
            if st
            else icon_presence(
                before, slot, j["pos"], [a, b], confirmed_item=j["use"][0]
            )
        )
        audit.append(
            dict(
                id=k,
                step=j["batch_step"] + 1,
                time=t,
                old=prior,
                new=after,
                target=j["name"],
                pos=j["pos"],
                tool=st,
                source=j["use"][0],
                check=z,
            )
        )
        if k in ("D1", "D3", "C3", "C4") and st or k == "C1":
            from orders.trial_run import GRID

            x, y = [int(c * 0.9375) for c in GRID[j["pos"]]]

            def crop(f):
                return np.hstack(
                    [f[286:446, :60], f[y - 135 : y + 25, x - 77 : x + 77]]
                )

            grid = np.hstack([crop(before), crop(b)])
            cv2.putText(
                grid, k, (181, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.67, (30, 230, 240), 2
            )
            sheets.append(grid)
    cap.release()
    (OUT / "录像抽查.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    img(OUT / "异常拖动复核.jpg", np.vstack(sheets))
    print(
        len(audit),
        sum(r["check"].get("supported", False) for r in audit if not r["tool"]),
    )


if __name__ == "__main__":
    main()
