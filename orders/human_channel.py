"""Advisory-only in-game notes. No calls into the input device or model."""

from __future__ import annotations
import json
import time
from pathlib import Path
from queue import SimpleQueue, Empty
from threading import Event, Thread
from uuid import uuid4
from .trial_status import read_json, atomic

TOPICS = ("阵容", "装备", "经济", "站位", "其他")
TTL = 90
SHORTCUT = "Ctrl + Alt + M"


def clean(text):
    if not isinstance(text, str):
        raise ValueError("需要文字")
    value = " ".join(text.split())
    if not value or len(value) > 120 or not value.isprintable():
        raise ValueError("请输入 1 至 120 个可见字符")
    return value


def post(folder, topic, text, session, stage=None):
    cfg = read_json(folder / "game.json")
    if (
        not session
        or cfg.get("start") != session
        or cfg.get("closed")
        or (folder / "notes.stop").exists()
    ):
        raise ValueError("对局已变化，请重新打开")
    if topic not in TOPICS:
        raise ValueError("未知提醒类别")
    row = dict(
        id=uuid4().hex,
        session=session,
        t=time.perf_counter(),
        stage=stage,
        topic=topic,
        text=clean(text),
    )
    with (folder / "coach_messages.jsonl").open(
        "a", encoding="utf-8", newline="\n"
    ) as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def reply(folder, message_id, text):
    """A reply is explicit, never inferred from a later purchase or a local forecast."""
    cfg = read_json(folder / "game.json")
    current = read_json(folder / "brief.json").get("human") or []
    if (
        cfg.get("closed")
        or not cfg.get("start")
        or not any(
            n["id"] == message_id
            and n.get("session") == cfg["start"]
            and time.perf_counter() - n["t"] <= TTL
            for n in current
        )
    ):
        raise ValueError("消息已过期或不属于本局")
    row = dict(
        id=message_id, session=cfg["start"], t=time.perf_counter(), text=clean(text)
    )
    with (folder / "coach_replies.jsonl").open(
        "a", encoding="utf-8", newline="\n"
    ) as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


class Mailbox:
    """A separate reader tails two tiny append-only streams. The frame owner never waits for it."""

    def __init__(self, folder, session):
        self.folder = Path(folder)
        self.session = session
        self.stop = Event()
        self.queue = SimpleQueue()
        self.positions = {}
        self.seen = set()
        self.notes = []
        self.replies = {}
        self.thread = Thread(target=self._run, name="coach-inbox", daemon=True)
        self.dumps = SimpleQueue()
        self.error = None

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout=0.4)

    def _read(self, kind):
        path = self.folder / f"coach_{kind}.jsonl"
        if not path.is_file():
            return
        with path.open(encoding="utf-8") as stream:
            stream.seek(self.positions.get(kind, 0))
            for _ in range(32):
                line = stream.readline()
                if not line.endswith("\n"):
                    break
                self.positions[kind] = stream.tell()
                try:
                    item = json.loads(line)
                    if (
                        not isinstance(item, dict)
                        or item.get("session") != self.session
                        or type(item.get("t")) not in (int, float)
                    ):
                        continue
                    uid = item.get("id")
                    if (
                        not isinstance(uid, str)
                        or len(uid) != 32
                        or (kind, uid) in self.seen
                    ):
                        continue
                    row = dict(
                        id=uid,
                        t=item["t"],
                        text=clean(item.get("text")),
                        session=self.session,
                    )
                    if kind == "messages":
                        if item.get("topic") not in TOPICS:
                            continue
                        row.update(
                            topic=item["topic"], stage=str(item.get("stage") or "")[:10]
                        )
                    self.seen.add((kind, uid))
                    self.queue.put((kind, row))
                except (TypeError, ValueError):
                    continue

    def _cycle(self):
        for kind in ("messages", "replies"):
            self._read(kind)
        while not self.dumps.empty():
            with (self.folder / "coach_receipts.jsonl").open(
                "a", encoding="utf-8", newline="\n"
            ) as stream:
                stream.write(
                    json.dumps(self.dumps.get_nowait(), ensure_ascii=False) + "\n"
                )

    def _run(self):
        while True:
            try:
                self._cycle()
                self.error = None
            except (OSError, UnicodeError) as e:
                self.error = type(e).__name__
            if self.stop.is_set():
                return
            self.stop.wait(0.05)

    def poll(self, now=None):
        now = time.perf_counter() if now is None else now
        while True:
            try:
                kind, note = self.queue.get_nowait()
            except Empty:
                break
            if not 0 <= now - note["t"] <= TTL:
                continue
            if kind == "messages":
                self.notes.append(note)
            else:
                self.replies[note["id"]] = note
        self.notes = [n for n in self.notes if 0 <= now - n["t"] <= TTL][-5:]
        return [
            (
                dict(n, reply=self.replies[n["id"]]["text"])
                if n["id"] in self.replies
                else n.copy()
            )
            for n in self.notes
        ]

    def delivered(self, notes, stage):
        for n in notes:
            if not n.get("reply"):
                self.dumps.put(
                    dict(
                        t=time.perf_counter(),
                        session=self.session,
                        id=n["id"],
                        stage=stage,
                        event="brief",
                    )
                )


def publish_review(owner, folder, ticket, notes, stage):
    token = (ticket.get("id"), tuple((n["id"], n.get("reply")) for n in notes))
    if getattr(owner, "last_delivery", None) == token:
        return
    full = dict(ticket)
    short = {
        k: ticket[k]
        for k in ("id", "reason", "issued_ms", "expires_ms", "brief", "advisory_only")
        if k in ticket
    }
    if notes:
        for obj in (full, short):
            obj.update(
                human=notes,
                advisory_only=True,
                attention=any(not n.get("reply") for n in notes),
            )
    atomic(folder / "review_request.json", full)
    atomic(folder / "brief.json", short)
    if getattr(owner, "mailbox", None):
        old = getattr(owner, "last_delivery", (None, ()))[1]
        owner.mailbox.delivered([n for n in notes if n["id"] not in dict(old)], stage)
    owner.last_delivery = token
    owner.last_advice_id = ticket.get("id")


if __name__ == "__main__":
    from .session_paths import D
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--reply", nargs=2, metavar=("ID", "TEXT"))
    parser.add_argument(
        "--wait", type=float, default=0, help="最多等待几秒，未回复提醒到达时立即输出"
    )
    args = parser.parse_args()
    if args.reply:
        reply(D, *args.reply)
    else:
        deadline = time.perf_counter() + max(0, min(args.wait, 3600))
        while True:
            cfg = read_json(D / "game.json")
            notes = [
                n
                for n in read_json(D / "brief.json").get("human", [])
                if n.get("session") == cfg.get("start")
                and 0 <= time.perf_counter() - n["t"] <= TTL
            ]
            if cfg.get("closed") or (D / "notes.stop").exists():
                notes = []
                break
            if (
                any(not n.get("reply") for n in notes)
                or time.perf_counter() >= deadline
            ):
                break
            time.sleep(0.075)
        print(json.dumps(notes, ensure_ascii=False))
