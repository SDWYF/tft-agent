"""Compare only observable budget limits, and labelled role-proxy sensitivity cases."""

from collections import Counter
import json
from .mentor_scan import OUT
from .macro_plan import _decision
from .gear_steward import proposals
from .positioning import _objective
from .econ_comp import _xp


def project(e):
    a = e["before"]
    return dict(
        mode="normal",
        set=19,
        normal_coordination=True,
        stage=a["round"],
        level=a["level"],
        gold=a["gold"],
        xp=a["xp"],
        shop=a["shop"],
        items=a["items"],
        roster={},
        phase=a["phase"],
        health=None,
        rank=None,
    )


def profile(s, e, index):
    # No name or star assignments from the future. Stand-in roles only to
    # probe the policy. Never store substitutes in the live roster.
    a = e["before"]
    from itertools import cycle

    names = [
        cycle(q)
        for q in (
            ["布隆", "瑟提", "阿木木", "内瑟斯"],
            ["凯隐", "永恩", "贾克斯"],
            [
                ["卢锡安", "伊泽瑞尔", "韦鲁斯", "烬"],
                ["艾希", "卡莎", "薇恩", "厄斐琉斯"],
                ["辛德拉", "迦娜", "妮蔻"],
            ][index],
        )
    ]
    for k in sorted(a["loc"]):
        if not k.startswith("r"):
            continue
        name = next(names[0 if int(k[1]) <= 2 else 1 if k[1] == "3" else 2])
        s["roster"][k] = dict(
            name=name,
            stars=2 if index == 0 else 1,
            gear=e.get("worn_before", {}).get(k, []),
        )
    return s


def evaluate(e):
    s = project(e)
    a, b = e["before"], e["after"]
    result = dict(
        file=e["source"],
        kind=e["kind"],
        t=a["t"],
        stage=a["round"],
        level=a["level"],
        gold=a["gold"],
        after=b["gold"],
    )
    if e["kind"] in ("level", "roll", "xp"):
        c = _decision(s, {})["control"]
        reserve = min(c["floor"], s["gold"] // 10 * 10)
        cost = _xp(s, True, s["level"])[2]
        result.update(
            ceiling=c["ceiling"],
            paid=c["paid"],
            floor=reserve,
            level_price=cost,
            roll_window=c["paid"] and b["gold"] >= reserve,
            level_window=cost is not None
            and cost > 0
            and s["level"] < c["ceiling"]
            and s["gold"] - cost >= reserve,
            interest_change=min(5, b["gold"] // 10) - min(5, s["gold"] // 10),
            partial_xp=False,
        )
        if "surplus_xp" in c:
            result.update(partial_xp=c["surplus_xp"])
    elif e["kind"] == "gear":
        tests = []
        for i in range(3):
            q = profile(project(e), e, i)
            jobs = proposals(q)[0]
            first = next((j for j in jobs if j["score"] >= 52), None)
            tests.append(
                dict(
                    first=first["name"] if first else None,
                    cell=first["steps"][0]["pos"] if first else None,
                    qualifies=any(
                        j["name"] == e["product"]
                        and j["steps"][0]["pos"] == e["cell"]
                        and j["score"] >= 52
                        for j in jobs
                    ),
                )
            )
        result.update(product=e["product"], cell=e["cell"], branches=tests)
    elif e.get("matched"):
        s = profile(s, e, 0)
        field = s["roster"]
        src, dst = e["src"], e["dst"]
        if src in field and dst not in field:
            field[src]["gear"] = e["icons"]
            old = _objective(field, None, set())
            field[dst] = field.pop(src)
            result.update(
                src=src,
                dst=dst,
                icons=e["icons"],
                gain=old - _objective(field, None, set()),
            )
    return result


def main(tag):
    events = json.loads((OUT / "录像事件.json").read_text(encoding="utf-8"))
    rows = [evaluate(e) for e in events if e["kind"] != "move" or e.get("matched")]
    p = OUT / (tag + ".json")
    with p.open("x", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(
        Counter(
            (
                r["kind"],
                r.get(
                    dict(
                        level="level_window",
                        xp="partial_xp",
                        roll="roll_window",
                        move="gain",
                    ).get(r["kind"], "-")
                ),
            )
            for r in rows
        )
    )
    for r in rows:
        if r["kind"] == "gear":
            print(
                r["product"],
                r["cell"],
                [(i["first"], i["cell"], i["qualifies"]) for i in r["branches"]],
            )


if __name__ == "__main__":
    import sys

    main(sys.argv[1])
