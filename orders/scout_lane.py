"""One short idle trip at a time. Only the ordinary input worker may send a click."""

from concurrent.futures import ThreadPoolExecutor
import cv2
from standings.reader import read_scoreboard, strip, y_at
from standings.session import identity, similarity
from standings.scout import scan, library
from .combat_window import carousel, overlay
from .match_hud import read_round
from .board_vision import detect, layout
from .trial_status import atomic, read_json
import json


def scale(frame):
    if frame.shape[:2] == (1080, 1920):
        return frame
    return cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)


def button(f):
    crop = cv2.cvtColor(scale(f)[933:1020, 914:1006], cv2.COLOR_BGR2GRAY)
    return bool(
        max(cv2.matchTemplate(crop, r, 5).max() for r in library()["buttons"]) >= 0.83
    )


def same_face(frame, board, target, ref):
    if not board.get("rank") or target == board["rank"] or not 1 <= target <= 8:
        return False
    row = board["rows"][target - 1]
    if row.get("health") == 0:
        return False
    now = identity(strip(frame), target - 1, board["rank"] - 1, row["viewed"])
    name, diff = similarity(now, ref)
    return bool(name > 0.70 or diff < 14 and name > 0.30)


def anchor(rank, me):
    return [
        round(1880 * 2048 / 1920),
        round((140 + y_at(rank - 1, me - 1)) * 1152 / 1080),
    ]


def click_guard(f, job):
    """Derive the point from a new reading. Never apply a stale row after a reorder."""
    from .field_session import selection

    if selection(f) or (not job["back"] and read_round(f) != job["stage"]):
        return
    board = read_scoreboard(f)
    if not board["rank"] or not board["health"]:
        return
    if job["back"]:
        if board["scout_rank"] and button(f):
            return anchor(board["rank"], board["rank"])
        return
    target = job["rank"]
    if board["rank"] != job["me"] or board["scout_rank"] or button(f):
        return
    if not same_face(f, board, target, job["ref"]) or not (
        job.get("observed_alive") or board["rows"][target - 1].get("health")
    ):
        return
    return anchor(target, board["rank"])


def analyze(pair, enemy, ms):
    a, b = [scan(f, enemy) for f in pair]
    if a and b and a["traits"] and a["traits"] == b["traits"]:
        return dict(id=enemy["id"], ms=ms, traits=a["traits"])
    return None


def safe_idle(p, s, now):
    if not s or s.get("mode") != "normal" or "scout" not in p.enabled:
        return False
    stage = s.get("stage") or ""
    return bool(
        stage[:1] in ("2", "3", "4", "5", "6", "7")
        and not stage.endswith("-7")
        and not carousel(stage)
        and s.get("phase") == "prepare"
        and s.get("own_board") is True
        and s.get("geometry_verified")
        and s.get("roster_verified")
        and len(s.get("loc") or {}) >= 3
        and 0 <= now - s["pts"] < 0.26
        and (s.get("seconds_left") or 0) >= 13
        and (s.get("health") or 0) > 25
        and (s.get("alive_count") or 0) >= 3
        and not overlay(s)
        and not any(
            s.get(k)
            for k in (
                "drops",
                "conflicts",
                "pending_read",
                "uncertain",
                "dragging",
                "selected",
                "offers",
                "pending_merge",
                "review_due",
                "blocked",
                "at_risk_of_repeat_loss",
            )
        )
        and not any(
            (
                p.pending,
                p.hint,
                p.jobs,
                p.intent.remaining,
                p.arrivals,
                p.distribution.pending,
                p.probe.active,
                p.promoting,
                p.deploy_next,
                p.walk_job,
                p.anvils,
                p.planning_busy,
            )
        )
        and p.stable >= 3
        and not p.avatar.motion
    )


class ScoutLane:
    def __init__(self, folder):
        self.folder = folder
        self.cpu = ThreadPoolExecutor(1, thread_name_prefix="scout-analysis")
        self.pending = None
        self.active = False
        self.idle = None
        self.last = -1e9
        self.visited = {}
        self.stage = None
        self.trips = 0
        self.last_report = None
        # Preserve a monotonically increasing ticket within this match only.
        # Do not carry over rival identities or an in-flight pointer gesture.
        previous = read_json(self.folder / "scout_report.json")
        self.token = int(previous.get("visits") or 0)
        self.completed = int(previous.get("returned") or 0)
        self.halt = False
        self.state = "等待空闲"

    def close(self):
        self.cpu.shutdown(wait=True, cancel_futures=True)

    def poll(self, feed, t):
        if self.pending and self.pending.done():
            task, self.pending = self.pending, None
            try:
                obs = task.result()
            except Exception as exc:
                self.state = "分析异常 " + type(exc).__name__
                return
            if obs and 0 <= t * 1000 - obs["ms"] <= 90000:
                prior = feed.session.profiles.get(obs["id"])
                if prior is None or prior["ms"] < obs["ms"]:
                    feed.session.profiles[obs["id"]] = dict(
                        ms=obs["ms"], traits=obs["traits"]
                    )
                self.state = "已交给同行分析"
            else:
                self.state = "样本不足，保持未知"

    def report(self, feed, t):
        c = feed.competition or {}
        rivals = c.get("rivals", [])
        key = (
            self.state,
            tuple(
                (
                    r["id"],
                    r["rank"],
                    r["health"],
                    tuple(r["traits"].items()),
                    tuple(r["shared_main"]),
                    tuple(r["possible_overlap"]),
                )
                for r in rivals
            ),
            tuple(c.get("unseen_ranks", [])),
            int(t // 5),
        )
        if self.last_report == key:
            return
        self.last_report = key
        summary = dict(
            status=self.state,
            observed_ms=round(t * 1000),
            stage=self.stage,
            visits=self.token,
            returned=self.completed,
            **c,
        )
        atomic(self.folder / "scout_report.json", summary)
        if self.token:
            with (self.folder / "scout_log.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(summary, ensure_ascii=False) + "\n")

    def send(self, port, t, back):
        j = dict(
            kind="scout",
            rank=self.rank,
            me=self.me,
            stage=self.stage,
            ref=self.ref,
            back=back,
            observed_alive=True,
        )
        self.motion = port.worker.submit(
            port.device.send,
            j,
            dict(pts=t),
            "scout-" + str(self.token) + ("-back" if back else "-out"),
        )
        self.sent = t
        if back:
            self.returns += 1

    def offer(self, port, feed, f, t, now):
        if self.active or self.halt or "scout" not in port.enabled:
            return
        s = port.last
        if (
            self.pending
            or not safe_idle(
                port,
                dict(
                    s,
                    alive_count=s.get("alive_count")
                    or sum((r.get("health") or 0) > 0 for r in feed.rows),
                ),
                now,
            )
            or (self.folder / "pause.flag").exists()
        ):
            self.idle = None
            return
        if self.stage != s["stage"]:
            self.stage = s["stage"]
            self.trips = 0
            self.idle = None
        if self.trips >= 2 or t - self.last < 2.5:
            return
        if self.idle is None or t - getattr(self, "last_idle_frame", t) > 0.45:
            self.idle = t
        self.last_idle_frame = t
        if (
            t - self.idle < 0.85
            or not feed.rows
            or not feed.last
            or not 0 <= 1000 * t - feed.last < 130
        ):
            return
        candidates = [
            r
            for r in feed.rows
            if r.get("id")
            and not r["is_self"]
            and not r["viewed"]
            and (r["health"] or 0) > 0
            and t - self.visited.get(r["id"], -1e9) > 25
        ]
        if not candidates or feed.away:
            return
        row = min(
            candidates, key=lambda r: (self.visited.get(r["id"], -1e9), r["rank"])
        )
        self.me = feed.patch.get("rank")
        if not self.me:
            return
        self.rank = row["rank"]
        self.ref = identity(strip(f), self.rank - 1, self.me - 1, False)
        self.pid = row["id"]
        self.home = set(s["loc"])
        self.home_tile = cv2.resize(
            scale(f)[952:1050, 500:1450], (160, 24), interpolation=cv2.INTER_AREA
        )
        self.start = t
        self.home_hits = 0
        self.returns = 0
        self.pair = []
        self.interrupt = False
        self.trips += 1
        self.token += 1
        self.idle = None
        self.state = "侦察第" + str(self.rank) + "名"
        self.active = True
        self.send(port, t, False)
        return True

    def advance(self, port, feed, f, t, *, urgent=False, paused=False):
        """Consume all foreign and transition frames before any own-board reader."""
        if not self.active:
            return False
        self.interrupt |= urgent
        if paused:
            self.interrupt = True
            return True
        if self.motion:
            if not self.motion.done():
                return True
            try:
                sent = self.motion.result()
                if t <= sent:
                    return True
            except Exception:
                self.interrupt = True
            self.motion = None
        b = read_scoreboard(f)
        viewed = b.get("scout_rank")
        foreign = button(f)
        if b.get("health") == 0 and b.get("rank"):
            self.halt = True
            self.active = False
            self.state = "已淘汰，停止侦察"
            self.pair = []
            return False
        if viewed or foreign:
            self.home_hits = 0
            if (
                not self.returns
                and not self.interrupt
                and viewed == self.rank
                and foreign
                and same_face(f, b, self.rank, self.ref)
            ):
                if not self.pair or t - self.pair[-1][0] >= 0.075:
                    self.pair.append((t, f.copy()))
                if len(self.pair) == 2:
                    enemy = dict(b["rows"][viewed - 1], id=self.pid)
                    if t - self.pair[0][0] <= 0.45:
                        self.pending = self.cpu.submit(
                            analyze, [z for _, z in self.pair], enemy, round(1000 * t)
                        )
                        self.visited[self.pid] = t
                    self.interrupt = True
            if (
                (
                    self.interrupt
                    or t - self.start >= 0.55
                    or viewed
                    and viewed != self.rank
                )
                and foreign
                and viewed
                and (not self.returns or t - self.sent > 0.48)
                and self.returns < 2
            ):
                self.state = "返回己方"
                self.send(port, t, True)
        elif b.get("rank") and b.get("health") and t - self.start > 0.25:
            loc = detect(layout(f))[0]
            crop = cv2.resize(
                scale(f)[952:1050, 500:1450], (160, 24), interpolation=cv2.INTER_AREA
            )
            same_shop = cv2.matchTemplate(crop, self.home_tile, 5)[0, 0] > 0.88
            same_field = len(self.home) >= 3 and len(set(loc) & self.home) >= max(
                3, len(self.home) - 1
            )
            # Never accept an absent arrow alone. The original shop and lineup are independent proofs.
            if self.halt and not same_shop:
                from .hud_2400 import _level

                normalized = cv2.resize(f, (2048, 1152), interpolation=cv2.INTER_AREA)
                same_shop = bool(
                    _level(normalized)
                    and read_round(normalized)
                    and crop.std() > 27
                    and same_field
                )
            self.home_hits = self.home_hits + 1 if same_shop and same_field else 0
            if self.home_hits >= 2 and (self.returns or t - self.start >= 0.70):
                self.active = False
                self.pair = []
                self.last = t
                if self.returns:
                    self.completed += 1
                self.state = "己方已确认"
                return False
        else:
            self.home_hits = 0
        if t - self.start > 2.2:
            self.halt = True
            self.state = "回程证据不足，挂起输入"
        return True
