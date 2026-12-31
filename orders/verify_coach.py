"""One closed-game frame through the actual review and panel writers. No device."""

from pathlib import Path
import time
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import cv2
from . import field_session as fs, standard_port as sp
from .session_paths import BASE, session_path
from .human_channel import post, reply, Mailbox
from .trial_status import atomic, read_json
from .audit_closed_strategy import source_video, samples
from .story_panel import render
from .round_timer import read_seconds


def verify():
    out = BASE.parent / "outputs" / "单看板"
    out.mkdir(exist_ok=True, parents=True)
    label = "normal11"
    folder = session_path(label)
    game = read_json(folder / "game.json")
    if game.get("closed") is not True:
        raise ValueError("只读已结束对局")
    _, s = next((i, x) for i, x in samples(label) if x["stage"] == "4-2")
    t = s["pts"] - game["start"]
    cap = source_video(folder)
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * game["fps"]))
        ok, frame = cap.read()
        assert ok
    finally:
        cap.release()
    img = cv2.resize(frame, (2048, 1152), interpolation=cv2.INTER_AREA)
    with TemporaryDirectory(dir=BASE) as temp, patch.object(
        fs, "D", Path(temp)
    ), patch.object(sp, "D", Path(temp)), patch.object(
        sp, "TrialWindow", side_effect=AssertionError("离线禁止窗口")
    ), patch.object(
        sp, "emit"
    ), fs.Reviewer() as reader:
        d = Path(temp)
        start = time.perf_counter() - t
        atomic(d / "game.json", dict(start=start, closed=False))
        reader.mailbox = Mailbox(d, start)
        device = Mock()
        p = reader.standard = sp.StandardPort(device)
        p.enabled = set()
        try:
            note = post(d, "装备", "先把主坦装备补齐", start, s["stage"])
            for idx in range(2):
                reader.mailbox._cycle()
                when = t + idx * 0.15
                reader.read(
                    img,
                    dict(
                        token=str(round(when * 1000)),
                        observed_ms=when * 1000,
                        native_frame=frame,
                        native_seconds=read_seconds(frame),
                        width=0,
                        set=dict(
                            own_board=True,
                            geometry_verified=True,
                            set=19,
                            roster=s["roster"],
                        ),
                    ),
                )
                panel = read_json(d / "commentary.json")
                brief = read_json(d / "brief.json")
                assert read_json(d / "pilot.json")["human"][0]["id"] == note["id"]
                assert brief["attention"] == (idx == 0)
                assert (
                    panel["single"]
                    and not panel["dual"]
                    and panel["coach"]["id"] == note["id"]
                )
                if not idx:
                    reply(d, note["id"], "收到，先核对主坦持装")
                else:
                    assert panel["coach"]["reply"] == "收到，先核对主坦持装"
                    render(panel).save(out / "回放联调.png")
            device.send.assert_not_called()
            print(
                s["stage"],
                panel["stage"],
                panel["coach"]["topic"],
                panel["coach"]["reply"],
            )
        finally:
            p.close()


if __name__ == "__main__":
    verify()
