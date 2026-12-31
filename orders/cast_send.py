"""Send a single local batch to an already running solo operator."""

import json
import sys
import time
import os
from .session_paths import D


def get(name):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def send(req):
    op = get("operator.json")
    if "revise" in req:
        if not op.get("busy") or not op.get("id") or not op.get("pid"):
            return dict(queued=False, reason="没有在执行的试炼批次")
        req = dict(
            req,
            instance=op["pid"],
            parent=op["id"],
            sent=time.time(),
            token=str(time.time_ns()),
        )
        tmp = D / ("rev-" + str(os.getpid()) + ".tmp")
        tmp.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
        tmp.replace(D / "revision.json")
        for _ in range(30):
            reply = get("revision_status.json")
            if reply.get("token") == req["token"]:
                return reply
            time.sleep(0.035)
        return dict(queued=None, reason="未取得接收回执，以设备日志为准")
    if not op.get("ready"):
        return op
    key = str(time.time_ns())
    req.update(instance=op["pid"], id=key, sent=time.time())
    tmp = D / ("packet-" + str(os.getpid()) + ".tmp")
    tmp.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
    tmp.replace(D / "request.json")
    if req.get("shutdown"):
        return "stopping"
    for i in range(2300):
        r = get("response.json")
        if r.get("id") == key:
            r.pop("id")
            return {k: v for k, v in r.items() if v is not None and v != []}
        time.sleep(0.05)
    return get("operator.json")


if __name__ == "__main__":
    print(
        json.dumps(
            send(json.load(sys.stdin)), ensure_ascii=False, separators=(",", ":")
        )
    )
