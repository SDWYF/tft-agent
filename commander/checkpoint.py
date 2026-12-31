"""Save only confirmed facts and pending tickets. Never replay a previous action."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
import os
from time import sleep

from .core import Commander


class Checkpoint:
    def __init__(self, folder, start):
        self.run = [folder.name, start]
        self.path = folder / "commander_state.json"
        self.writer = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="strategy-save"
        )
        self.error = None
        self.saved = None

    def load(self):
        try:
            with self.path.open("rb") as f:
                raw = f.read(262145)
            if len(raw) > 262144:
                raise ValueError("oversize")
            obj = json.loads(raw.decode("utf-8"))
            data = obj["data"]
            if (
                not isinstance(data, str)
                or sha256(data.encode("utf-8")).hexdigest() != obj["checksum"]
            ):
                raise ValueError("incomplete")
            state = json.loads(data)
            if state["version"] != 1 or state["run"] != self.run:
                return None
            c = Commander(state["game"])
            c.history = state["history"]
            c.triggers = state["triggers"]
            c.plan = state["plan"]
            c.used = set(state["used"])
            c.waiting = state["waiting"]
            c.last = state["last"]
            c.stage = c.last["stage"] if c.last else None
            self.saved = self.key(c)
            return c, state["request"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            self.error = type(exc).__name__

    @staticmethod
    def key(c):
        return (len(c.history), c.waiting, len(c.events), c.stage, bool(c.plan))

    def update(self, c, request):
        key = self.key(c)
        if self.saved == key or not c.last:
            return
        state = deepcopy(
            dict(
                run=self.run,
                version=1,
                game=c.game,
                history=c.history,
                triggers=c.triggers,
                used=sorted(c.used),
                plan=c.plan,
                last=c.last,
                waiting=c.waiting,
                request=request if c.plan else None,
            )
        )
        self.writer.submit(self.write, state)
        self.saved = key

    def write(self, state):
        temp = self.path.with_suffix(f".{os.getpid()}.tmp")
        try:
            data = json.dumps(state, ensure_ascii=False, allow_nan=False)
            payload = dict(data=data, checksum=sha256(data.encode("utf-8")).hexdigest())
            temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            for attempt in range(4):
                try:
                    temp.replace(self.path)
                    break
                except PermissionError:
                    if attempt == 3:
                        raise
                    sleep(0.01)
            self.error = None
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            self.error = type(exc).__name__
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    def close(self):
        self.writer.shutdown(wait=True)
