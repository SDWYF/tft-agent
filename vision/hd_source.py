"""Fetch only video-only representations of the four approved VODs.

The user signs in on the official site in a disposable, dedicated Edge window.
The browser itself makes the authenticated requests. No browser profile is read,
cookies exported, credential stored, or CDN URL recorded.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

from .frames import DIR, ROOT, SOURCES, read, save
from .source import HEAD

BASE = DIR / "hd"
TEMP = ROOT / "work" / "hd5"
CODES = "EBAC"


def api(ctx, path, params):
    res = ctx.request.get(
        "https://api.bilibili.com/x/" + path,
        params=params,
        headers={"Origin": HEAD["Origin"], "Referer": HEAD["Referer"]},
        timeout=16000,
    )
    try:
        if not res.ok:
            raise RuntimeError("API status " + str(res.status))
        obj = res.json()
        if obj.get("code") != 0:
            raise RuntimeError("API code " + str(obj.get("code")))
        return obj["data"]
    finally:
        res.dispose()


def prepare(ctx, c):
    stem = SOURCES[c]
    m = read(DIR / "sources" / (stem + ".json"))
    q = api(ctx, "web-interface/view", {"bvid": m["bvid"]})
    rights = q["rights"]
    if rights.get("download") != 1 or any(
        rights.get(k) for k in ("movie", "pay", "ugc_pay", "arc_pay")
    ):
        raise ValueError("No download permission")
    if q["pages"][m["page"] - 1]["cid"] != m["cid"]:
        raise ValueError("Source changed")
    play = api(ctx, "player/playurl", dict(bvid=m["bvid"], cid=m["cid"], qn=80, fnval=16, fourk=1))
    if abs(float(play["dash"]["duration"]) - m["duration"]) > 4:
        raise ValueError("Duration mismatch")
    streams = [
        v
        for v in play["dash"]["video"]
        if v.get("mimeType") == "video/mp4"
        and v.get("codecs", "").startswith(("avc", "hev", "hvc", "av01"))
    ]
    print(c, "video variants", sorted(set((s["width"], s["height"]) for s in streams)), flush=True)
    options = [v for v in streams if 720 <= v["height"] <= 1080]
    if not options:
        return None
    v = max(options, key=lambda v: (v["height"], v["codecs"].startswith("avc"), v["bandwidth"]))
    return m, v


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cache(c, source):
    m, v = source
    stem = SOURCES[c] + "_" + str(v["height"]) + "p"
    out = BASE / (stem + ".mp4")
    meta = BASE / (stem + ".json")
    tmp = TEMP / (stem + "_" + str(v["id"]) + ".partial")
    if out.is_file() and meta.is_file():
        if digest(out) == read(meta)["sha256"]:
            return "cached"
        raise ValueError("Existing file mismatch")
    urls = [v["baseUrl"]] + (v.get("backupUrl") or [])
    urls = [u for u in urls if urlparse(u).scheme == "https" and urlparse(u).hostname]
    if not urls:
        raise RuntimeError("No secure CDN")
    start = time.monotonic()
    offset = tmp.stat().st_size if tmp.exists() else 0
    last = 0
    done = out.exists()
    total = None
    # This unauthenticated client receives only the signed video path, never session data.
    with requests.Session() as s:
        s.trust_env = False
        s.headers.update(HEAD)
        for i in range(8):
            if done:
                break
            cursor = tmp.stat().st_size if tmp.exists() else 0
            try:
                with s.get(
                    urls[i % len(urls)],
                    headers={"Range": f"bytes={cursor}-"},
                    stream=True,
                    timeout=(7, 24),
                ) as r:
                    matched = re.fullmatch(
                        r"bytes (\d+)-(\d+)/(\d+)", r.headers.get("Content-Range", "")
                    )
                    if r.status_code != 206 or not matched or int(matched[1]) != cursor:
                        print(c, "HTTP", r.status_code, flush=True)
                        time.sleep(1.5)
                        continue
                    if total and total != int(matched[3]):
                        raise ValueError("Size mismatch")
                    total = int(matched[3])
                    if total - cursor > shutil.disk_usage(BASE).free - 4_000_000_000:
                        raise ValueError("Disk space")
                    with tmp.open("ab") as handle:
                        for b in r.iter_content(256 * 1024):
                            handle.write(b)
                            size = handle.tell()
                            now = time.monotonic()
                            if now - last > 13 or size == total:
                                rate = (size - offset) / max(0.1, now - start)
                                print(
                                    c,
                                    "%.1f%% %.2f MiB/s ETA %ds"
                                    % (
                                        size * 100 / total,
                                        rate / 1048576,
                                        (total - size) / max(1, rate),
                                    ),
                                    flush=True,
                                )
                                last = now
                            time.sleep(
                                max(0, min(0.12, (size - offset) / 7_340_032 - (now - start)))
                            )
                done = tmp.stat().st_size == total
            except requests.RequestException as exc:
                print(c, type(exc).__name__, flush=True)
                time.sleep(1.5)
    if not done:
        raise RuntimeError("CDN incomplete")
    path = out if out.exists() else tmp
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height,avg_frame_rate",
            "-of",
            "json",
            str(path),
        ],
        stderr=subprocess.DEVNULL,
    )
    ff = json.loads(raw.decode("utf-8"))
    if (
        len(ff["streams"]) != 1
        or ff["streams"][0]["codec_type"] != "video"
        or ff["streams"][0]["height"] != v["height"]
        or abs(float(ff["format"]["duration"]) - m["duration"]) > 4
    ):
        raise ValueError("Media validation failed")
    data = {
        k: m[k] for k in ("bvid", "page", "cid", "url", "title", "part", "uploader", "duration")
    }
    data.update(media=ff, sha256=digest(path), representation=v["id"], download=1)
    if not out.exists():
        tmp.rename(out)
    save(meta, data)
    print(c, ff["streams"][0]["width"], ff["streams"][0]["height"], "verified", flush=True)
    return "verified"


def main():
    BASE.mkdir(exist_ok=True)
    TEMP.mkdir(exist_ok=True, parents=True)
    for key in ["TMP", "TEMP", "TMPDIR"]:
        os.environ[key] = str(TEMP)
    import tempfile

    from playwright.sync_api import sync_playwright

    tempfile.tempdir = str(TEMP)
    queue = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="msedge",
            headless=False,
            args=["--mute-audio", "--no-first-run", "--no-default-browser-check"],
            timeout=30000,
        )
        try:
            ctx = browser.new_context(accept_downloads=False, locale="zh-CN")
            page = ctx.new_page()
            page.goto(
                "https://passport.bilibili.com/login", wait_until="domcontentloaded", timeout=35000
            )
            print("READY login on official site", flush=True)
            for i in range(200):
                if page.is_closed():
                    raise RuntimeError("Window closed")
                try:
                    if api(ctx, "web-interface/nav", {}).get("isLogin"):
                        break
                except Exception:
                    pass
                page.wait_for_timeout(3000)
            else:
                raise RuntimeError("Login timeout")
            print("Signed in. Checking video formats.", flush=True)
            for c in CODES:
                for n in range(3):
                    try:
                        got = prepare(ctx, c)
                        if got:
                            queue[c] = got
                        break
                    except Exception as exc:
                        print(c, "format check", type(exc).__name__, flush=True)
                        time.sleep(2)
        finally:
            if browser.is_connected():
                browser.close()
    if not queue:
        raise RuntimeError("No supported HD video")
    with ThreadPoolExecutor(max_workers=2) as pool:
        work = {c: pool.submit(cache, c, q) for c, q in queue.items()}
        status = {}
        for c, job in work.items():
            try:
                status[c] = job.result()
            except Exception as exc:
                status[c] = type(exc).__name__
        print("Results", status, flush=True)
        if len(status) != len(CODES) or not all(
            s in {"cached", "verified"} for s in status.values()
        ):
            raise RuntimeError("Missing media")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Stopped", type(exc).__name__, flush=True)
        raise SystemExit(1)
