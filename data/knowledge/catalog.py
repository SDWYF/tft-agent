"""Research notes, no third-party code."""

NEW = [
    (
        "nkhoit/tftkit",
        "4af8f63900bd186b91d537793964dacade5b61cf",
        "羁绊、选阵",
        "先按必选单位和羁绊门槛过滤，再检查没到档的羁绊。常用搜索可预计算。",
        "单人专属羁绊不应把拼多多分数抬高。预计算结果不能替代持牌与星级核验。",
    ),
    (
        "ThiTobal/tft-smeech-unlocker",
        "b2799e4ae93ee50adf9c5e0480686a63500942c7",
        "史密奇、解锁",
        "把场上、备战席、纹章、合奏作为不同输入，优先给缺牌少的棋盘，标注哪些卡还需解锁。",
        "原工具有最多补四张的搜索边界。查无结果不能推断不可解锁，也不能推断战力。",
    ),
    (
        "iknalos/TFT-Analysis",
        "ee8da52143261c273964f41f03fde81889885e3d",
        "装备、转交",
        "用角色、伤害类型、法力、射程和装备效果判断过渡持有人。可对照本地 gear_rotation。",
        "机制匹配是启发式。涉及英雄强化或技能转化先重查职责，不能当作战绩。",
    ),
]
PRODUCTS = [
    (
        "WeGame",
        "https://www.wegame.com.cn/helper/lol/setting/setting.html",
        "阵容、主控",
        "阵容推荐关联攻略和小队规划器。主控传同一条路线 ID 给各分工。",
        "说明页没有可复核的本次阵容数据接口。",
    ),
    (
        "MetaTFT",
        "https://www.metatft.com/download",
        "侦察、复盘",
        "把阵容、对局回顾、对手观察拆开。静态库只存带口径的历史证据。",
        "未接入对手跟踪与胜率模型。TFTNotes 的部分数据来自该站，不能重复算样本。",
    ),
    (
        "Mobalytics",
        "https://mobalytics.gg/tft-overlay/",
        "运营、装备",
        "前中后期阵容、配装和自选路线分开查。",
        "阵容页请求返回 403，未导入该站攻略。",
    ),
    (
        "TFTNotes",
        "https://tftnotes.com/ai/guides.json",
        "站位、变体",
        "按攻略组、人口和变体取棋盘、装备、灵活格和道具，角色卡按精确棋盘 ID 查。",
        "钻石以上，结算人口存在筛选偏差。",
    ),
    (
        "TFT Academy",
        "https://tftacademy.com/tierlist/comps",
        "过渡、强化、选秀",
        "提取公开早期和成型持装、替代装备、选秀、强化、上限换人。",
        "作者推荐，未提供实战样本。单列重点强化并不等于强制选择。",
    ),
    (
        "PivotTFT",
        "https://www.pivottft.com/comps/",
        "过渡、站位、强化、装备",
        "逐级阵型、弈子进出、出装顺序、三件套和强化关联。",
        "作者评级和翡翠以上整套战绩分开。三件套子样本的具体分区未独立核实。",
    ),
    (
        "TFTez",
        "https://tftez.gg/about/",
        "排名、转阵",
        "按前四、登顶等目标分别比较成型表现，再查保留弈子和同人同装。",
        "页面默认铂金以上近三天，地区未确认。",
    ),
    (
        "Tactics.tools",
        "https://tactics.tools/team-compositions",
        "统计、对照",
        "限定来源和段位，区分阵容组战绩与具体变体样本。",
        "旧快照仅首屏五组，不能充当完整榜单。",
    ),
    (
        "CommunityDragon",
        "https://www.communitydragon.org/docs/games/tft",
        "赛季、装备、羁绊",
        "同赛季按 ID 关联中文名、英文名、技能及装备效果，保留差异。",
        "固定补丁，引用本地赛季快照，不自动使用 latest。",
    ),
    (
        "Riot Data Dragon",
        "https://developer.riotgames.com/docs/tft",
        "赛季、回合",
        "版本化弈子表和标准回合节点供资料核对。",
        "产品使用须另核适用条款，端游标准对局资料与试炼分开。",
    ),
]


def cards(old):
    for p in old:
        yield dict(
            kind="项目",
            **{
                k: p[k]
                for k in ("id", "role", "version", "method", "limit", "url", "license")
            },
        )
    for repo, sha, role, method, limit in NEW:
        yield dict(
            kind="项目",
            id=repo.split("/")[1],
            role=role,
            method=method,
            limit=limit,
            url=f"https://github.com/{repo}/tree/{sha}",
            license=None,
        )
    for key, url, role, method, limit in PRODUCTS:
        yield dict(
            kind="产品或数据源", id=key, role=role, method=method, limit=limit, url=url
        )
