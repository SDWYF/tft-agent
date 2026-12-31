"""Offline S19 entity join and safeguards against sample and tier mix-ups."""
from pathlib import Path
import copy
import json

import collect
import roles

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def main():
    data = read("comps.json")
    boards = read("boards.json")
    cards = read("roles.json")
    collect.verify(data,boards)
    roles.check(cards,boards)
    champions = {x["id"]:x["name"] for x in read("../season/normalized/champions.json")}
    names = set(champions.values())
    items = {x["name"] for x in read("../season/normalized/items.json")}
    seen_comp, seen_board, gear = set(),set(),set()
    for x in data["comps"]:
        for k,v in zip(x["unit_ids"],x["units"]):
            collect.require(champions.get(k)==v, f"阵容单位与赛季库不一致 {k} {v}")
            seen_comp.add(k)
        collect.require(set(x.get("early_units",[])) <= names, "过渡单位未识别")
        gear.update(i for arr in x["items"].values() for i in arr)
    for x in boards["boards"]:
        seen_board.update(x["units"])
        gear.update(i for p in x["positions"] for i in p["items"])
    for x in cards["cards"]:
        gear.update(x["loadout"])
        collect.require(x["loadout_unit"] in names,"推荐装备持有人未识别")
    collect.require(seen_board<=names, f"未知棋盘弈子 {seen_board-names}")
    collect.require(gear<=items, f"未知装备 {gear-items}")
    # Test broken fixtures in memory only.
    for failure in ("wrong_patch","bad_count","bad_rank","bad_position"):
        d=copy.deepcopy(data)
        b=copy.deepcopy(boards)
        if failure=="wrong_patch":
            b["patch"]="18.7"
        elif failure=="bad_count":
            d["comps"][0]["sample_count"]+=1
        elif failure=="bad_rank":
            next(x for x in d["comps"] if x["source"]=="academy")["avg_place"]=1.00
        elif failure=="bad_position":
            b["boards"][0]["positions"][0]["row"]=8
        try:
            collect.verify(d,b)
        except ValueError:
            pass
        else:
            raise AssertionError(failure)
    print(json.dumps(dict(set=data["set"],patch=data["patch"],unique_champions=len(seen_comp),
                          unique_board_units=len(seen_board),distinct_items=len(gear),missing=0,
                          role_cards=len(cards["cards"]),invalid_fixtures_rejected=4),ensure_ascii=False))


if __name__=="__main__":
    main()
