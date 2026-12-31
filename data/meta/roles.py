"""Optional role index for the Chinese featured lineup cards. Default is offline validation."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parent
SITE="https://tftnotes.com/"


def parse(html, boards):
    from bs4 import BeautifulSoup
    s=BeautifulSoup(html, "html.parser")
    index={x["id"]:x for x in boards["boards"]}
    stamp=re.search(r"体系更新 (\d+/\d+ \d+:\d+) · 钻石以上",s.get_text(" ",strip=True)).group(1)
    cards=[]
    for a in s.select("a.home-patch-card-link[data-home-board]"):
        idx=a["data-home-board"]
        current=index[idx]
        title=a.select_one(".home-patch-title")
        strategy=title.select_one(".home-patch-strategy")
        style=strategy.get_text(strip=True) if strategy else None
        if strategy:
            strategy.decompose()
        tier=a.select_one("[data-tier]")
        metrics=a.parent.select_one("button.home-patch-mean")["title"]
        match=re.fullmatch(r"(?:体系均名|平均排名) ([\d.]+) · 前四 ([\d.]+)% · 夺冠率 ([\d.]+)% · (少样本 · )?"
                           r"([\d.]+[KM]?) 场 · Ranked (19\.\d+[a-z]?) · (.+)", metrics, flags=re.I)
        if not match or match[6]!=boards["patch"]:
            raise ValueError("实际数据版次或页面字段不一致")
        roles=[{"role":u["data-core"],"unit":u.select_one("img")["title"]}for u in a.select("[data-core]")]
        cards.append(dict(board_id=idx,url=current["url"],name=title.get_text(" ",strip=True),
                          tier=tier["data-tier"] if tier else None,style=style,roles=roles,
                          carries=[u["unit"]for u in roles if u["role"]=="主C"],
                          loadout_unit=a.select_one(".rec-loadout small").get_text(strip=True).removesuffix("出装"),
                          loadout=[i["title"]for i in a.select(".rec-loadout span[title]")],
                          avg_place=float(match[1]),top4_pct=float(match[2]),win_pct=float(match[3]),
                          small_sample=bool(match[4]),sample_display=match[5],scope=match[7]))
    return dict(set=19,patch=boards["patch"],source=SITE,source_updated=stamp,ranks="钻石以上",
                observed_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),cards=cards)


def check(data, boards):
    if boards["patch"]!=data["patch"] or not data["cards"]:
        raise ValueError("补丁不一致或推荐卡为空")
    index={x["id"]:x for x in boards["boards"]}
    if len({c["board_id"]for c in data["cards"]})!=len(data["cards"]):
        raise ValueError("棋盘重复")
    for c in data["cards"]:
        target=index[c["board_id"]]
        if c["url"]!=target["url"] or not (1<=c["avg_place"]<=8 and 0<=c["win_pct"]<=c["top4_pct"]<=100):
            raise ValueError(c["name"])
        if not c["carries"] or len(c["loadout"])!=3:
            raise ValueError("角色或装配不完整 "+c["name"])
        if not set(q["unit"] for q in c["roles"]) <= set(target["units"]):
            raise ValueError("角色不在该棋盘中 "+c["name"])
    return len(data["cards"])


def update(folder, cached=None):
    path=folder/"roles.json"
    if path.exists():
        raise FileExistsError("保留现有版本。请在新采集的快照目录中运行。")
    boards=json.loads((folder/"boards.json").read_text(encoding="utf-8"))
    if cached:
        text=cached.read_text(encoding="utf-8")
    else:
        import requests
        response=requests.get(SITE,timeout=(8,20))
        response.raise_for_status()
        text=response.content.decode("utf-8")
    d=parse(text,boards)
    check(d,boards)
    path.write_bytes((json.dumps(d,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,default=ROOT)
    parser.add_argument("--refresh",action="store_true")
    args=parser.parse_args()
    if args.refresh:
        update(args.snapshot)
    def load(name):
        return json.loads((args.snapshot/name).read_text(encoding="utf-8"))
    print("已匹配棋盘的角色卡",check(load("roles.json"),load("boards.json")))
