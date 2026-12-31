"""Check UTF-8 IPC, latest-only replies and cancellation against the local process."""

from __future__ import annotations

from contextlib import contextmanager
import json
import subprocess
import sys
from time import perf_counter
from .verify_latency import exercise, replay_inputs
from .verify_offline import OUT, ROOT, dump


@contextmanager
def service():
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", "-B", "-m", "orders.stream", "--serve"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=ROOT,
    ) as p:

        def call(cmd, **args):
            wire = (
                json.dumps(
                    dict(cmd=cmd, **args), ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode("utf-8")
            p.stdin.write(wire)
            p.stdin.flush()
            raw = p.stdout.readline()
            received = json.loads(raw.decode("utf-8"))
            if not received.get("ok"):
                raise ValueError(received)
            return received.get("result"), len(raw)

        try:
            yield call
        finally:
            if p.poll() is None:
                call("shutdown")
                p.wait(timeout=10)


def main():
    states = [s for _, s in exercise(replay_inputs())]
    assert 0 < len(states) <= 128
    with service() as call:

        def review(rows, **kw):
            return call("review", game_id="offline", states=rows, **kw)

        q, _ = review([states[0], states[0]])
        answer = dict(id=q["review_request"]["id"], text="复核装备栏")
        ok, _ = call("review_reply", game_id="offline", answer=answer)
        assert (
            ok["accepted"] and review([states[0]])[0]["note"]["text"] == answer["text"]
        )
        call("reset")
        serial_bytes = 0
        t = perf_counter()
        for s in states:
            last, size = review([s])
            serial_bytes += size
        serial = perf_counter() - t
        call("reset")
        t = perf_counter()
        batch, size = review(states)
        multi = perf_counter() - t
        assert batch["queue"] == last["queue"]
        assert batch["read_only"] and batch["count"] == len(states)
        call("reset")
        q, _ = review([states[0]])
        call("cancel")
        old, _ = call(
            "review_reply",
            game_id="offline",
            answer=dict(answer, id=q["review_request"]["id"]),
        )
        assert not old["accepted"]
        report = dict(
            observations=len(states),
            single_ms=round(1000 * serial, 3),
            batch_ms=round(1000 * multi, 3),
            single_output_bytes=serial_bytes,
            batch_output_bytes=size,
            events=batch["events"],
            same_last_queue=True,
            cancel_discards_reply=True,
            scope="同一离线进程依次处理相同观测。批量只回最后候选和计数。包括本机管道通信，不含模型生成、截图和键鼠。",
        )
        OUT.mkdir(parents=True, exist_ok=True)
        dump(OUT / "常驻接口.json", report)
        print(report)


if __name__ == "__main__":
    main()
