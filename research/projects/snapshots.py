"""核验或按固定提交补齐选读资料。默认离线，在线仅下载缺少的清单文件。"""
import argparse
import concurrent.futures
import hashlib
import json
import re
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCK = ROOT / "snapshots.lock.json"
LOCAL = threading.local()


def review(record, item):
    """上游代码作为 .txt 文本存档，不加入模块搜索路径。"""
    source = item["source"]
    name = record["repo"].split("/")[1]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", record["repo"]):
        raise ValueError("仓库标识有误")
    if not re.fullmatch(r"[a-f0-9]{40}", record["sha"]):
        raise ValueError("提交标识有误")
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", source) or any(
        s in {"", ".", ".."} for s in source.split("/") + [name]
    ):
        raise ValueError("文件名有误")
    dest = ROOT / "snapshots" / name / (source + ".txt")
    if (dest.resolve() != dest or not dest.resolve().is_relative_to(ROOT)
            or dest.relative_to(ROOT).as_posix() != item["local"]):
        raise ValueError("路径包含链接")
    raw = f"https://raw.githubusercontent.com/{record['repo']}/{record['sha']}/{source}"
    return dest, raw


def check_bytes(data, item):
    if len(data) != item["bytes"]:
        raise ValueError("文件长度有误")
    obj = b"blob " + str(len(data)).encode("ascii") + b"\x00" + data
    if hashlib.sha1(obj).hexdigest() != item["git_blob_sha1"]:
        raise ValueError("Git blob 与锁定清单不符")
    if hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("SHA-256 与锁定清单不符")
    text = data.decode("utf-8", errors="strict")
    if text.startswith("\ufeff") or "\x00" in text or "\ufffd" in text:
        raise ValueError("有 BOM、NUL 或替换字符")
    if text.lstrip().lower().startswith(("<!doctype html", "<html", "version https://git-lfs")):
        raise ValueError("网页或 LFS 指针")


def download(raw, item):
    import requests
    if not hasattr(LOCAL, "session"):
        LOCAL.session = requests.Session()
        LOCAL.session.headers.update({"User-Agent": "TFT-Research-Snapshots/1.0"})
    for attempt in range(3):
        try:
            with LOCAL.session.get(raw, timeout=(10, 25), stream=True, allow_redirects=False) as resp:
                if resp.status_code != 200 or "text/html" in resp.headers.get("content-type", ""):
                    raise ValueError(f"HTTP {resp.status_code} 或 HTML 响应")
                data = bytearray()
                for part in resp.iter_content(16384):
                    data.extend(part)
                    if len(data) > item["bytes"]:
                        raise ValueError("响应超出清单大小")
                check_bytes(bytes(data), item)
                return data
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def verify(record, item, restore):
    dest, raw = review(record, item)
    if not dest.is_file() and restore:
        data = download(raw, item)
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as target:
            target.write(data)
    check_bytes(dest.read_bytes(), item)
    return item["bytes"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true", help="仅补齐缺少的文件，需 requests，已有文件不覆盖")
    parser.add_argument("--repository", help="仅核验指定仓库短名，如 tft_rl")
    args = parser.parse_args()
    repos = json.loads(LOCK.read_text(encoding="utf-8"))["repositories"]
    if args.repository:
        repos = [r for r in repos if r["repo"].split("/")[1] == args.repository]
    if not repos:
        parser.error("清单中没有该项目")
    failed, count, size = 0, 0, 0
    for record in repos:
        if bool(record["license"]) != bool(record["files"]):
            raise ValueError("项目许可与文件数量不匹配")
        if not record["license"]:
            print(record["repo"], "只存索引")
            continue
        files = record["files"]
        accepted = 0
        if not files[0]["source"].lower().startswith("license"):
            raise ValueError("首项必须为许可文本")
        # 先核验许可，再并行读取其他资料。
        for batch in (files[:1], files[1:]):
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                tasks = {pool.submit(verify, record, item, args.restore): item for item in batch}
                for task, item in tasks.items():
                    try:
                        size += task.result()
                        count += 1
                        accepted += 1
                    except Exception as exc:
                        print("失败", record["repo"], item["source"], type(exc).__name__,
                              str(exc) if isinstance(exc, ValueError) else "", flush=True)
                        failed += 1
            if not accepted:
                break
        print(record["repo"], f"{accepted}/{len(files)}", flush=True)
    print(f"通过 {count} 个文件，共 {size} 字节，失败 {failed} 个")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
