"""Exercise standard submission and final visual checks on two recorded frames only."""

import cv2
from unittest.mock import Mock, patch
from . import standard_port as sp


def verify_frame(cap, ts, p, s, view, simulate_d, folder):
    def frame(offset):
        pos = round((ts + offset) * 30)
        cursor = round(cap.get(cv2.CAP_PROP_POS_FRAMES))
        if not 0 <= pos - cursor < 24:
            cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
        else:
            for _ in range(pos - cursor):
                cap.grab()
        ok, f = cap.read()
        assert ok
        return cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)

    p.last_frame = frame(0)
    fresh = frame(0.1)
    fake = Mock()
    fake.w.size = (2048, 1152)
    fake.w.origin = (0, 0)
    fake.w.gui.GetClientRect.return_value = (0, 0, 2048, 1152)
    fake.w.gui.ClientToScreen.return_value = (0, 0)
    fake.w.clicks = [0]
    fake.live.return_value = fresh
    if simulate_d:
        p.jobs.clear()
        p.jobs.append("d")
        p.expect = s["stage"]
        p.expiry = sp.clock() + 2
    try:
        with (
            patch.object(sp, "D", folder),
            patch.object(sp, "emit"),
            patch.object(sp, "TrialWindow", side_effect=AssertionError("禁止打开桌面")),
        ):

            def send(job, base, num):
                assert job["kind"] in ("buy", "roll")
                return sp.Device.send(fake, job, base, num)

            p.device.send.side_effect = send
            p.submit(dict(s, pts=sp.clock()), view)
            if not p.pending:
                return "未提交"
            p.pending["future"].result(timeout=1)
            return "通过" if fake.w.click.called else "无按下"
    except RuntimeError as exc:
        return str(exc)
    finally:
        p.pending = None
        p.trade_count = 0
        p.jobs.clear()
