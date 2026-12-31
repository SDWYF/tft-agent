"""Hand-curated S19 factual overlay. Community unlock rules are hints, never hard action gates."""
REFERENCES = {
    'riot_patch_19_1':'https://teamfighttactics.leagueoflegends.com/en-us/news/game-updates/teamfight-tactics-patch-19-1/',
    'riot_patch_19_2':'https://teamfighttactics.leagueoflegends.com/en-us/news/game-updates/teamfight-tactics-patch-19-2/',
    'cn_patch_archive':'https://www.d1sq.com/announcements/ann-lol-pc-ba3ff6870352',
    'metabot':'https://metabot.gg/zh_CN/TFT/unlocks',
    'mobalytics':'https://mobalytics.gg/tft/guides/set-19-unlockable-champions',
    'topmeta':'https://topmeta.gg/zh/tables/unlockables/',
    'tftez':'https://tftez.gg/zh/comps/',
    'dd_documentation':'https://developer.riotgames.com/docs/tft'
}
# Indexed by canonical Riot ID, not display name. A missing level is unspecified.
_UNLOCK=[
 ('DA_Kobuko19',None,'装备','吉格斯达到二星并佩戴装备1件。'),
 ('DA_Ashe19',None,'装备','同一海之歌单位装备2件。'),
 ('DA_Lulu19',None,'累计','高能流行激活期间，该羁绊成员累计施法10次。'),
 ('DA_Samira19',None,'装备','给同一名古典乐、非主流或花式射手佩戴2件装备。'),
 ('DA_Seraphine19_Indie',None,'刷新','阶段二选秀开始前完成4次商店刷新。'),
 ('DA_Tristana19',None,'累计','激活高能流行期间记录5次击杀。'),
 ('DA_Evelynn19',None,'单位数','从 K/DA 和非主流成员中凑齐3个不同单位。'),
 ('DA_Tibbers19',None,'装备','安妮达到二星并佩戴装备1件。'),
 ('DA_Alistar19',7,'装备','使术师或射手持有锁子甲。'),
 ('DA_Alune19',7,'单位数','心之钢和天才成员合计4个不同单位。'),
 ('DA_Jinx19',7,'装备','给同一名离子火花或音乐制作人成员装备3件。'),
 ('DA_Kayle19',7,'单位数','凑齐4个不同的五杀乐队或迅击鼓手成员。'),
 ('DA_Thresh19',None,'累计','古典乐令敌方进入沉醉状态的时长累计275秒。'),
 ('DA_Vayne19',7,'星级','摇滚恶魔与花式射手的不同单位合计5星。'),
 ('DA_Wukong19',None,'累计','霞在场期间，己方单位累计输出25000伤害。'),
 ('DA_Yasuo19',7,'星级','中文资料为真实伤害和舞者不同单位共6星。英文攻略另记7星，需核验。'),
 ('DA_Zac19',7,'单位数','海之歌和主宰中凑齐5个不同单位。'),
 ('DA_AkaliKDA19',None,'互斥','不同 K/DA 成员合计12星，且真实伤害阿卡丽未解锁。'),
 ('DA_Akali_TrueDamage19',None,'互斥','真实伤害累计320珠光贵气，且 K/DA 阿卡丽未解锁。'),
 ('DA_Aphelios19',None,'星级','拉露恩或永恩达到二星。'),
 ('DA_Gwen19',None,'累计','离子火花应援累计250次。'),
 ('DA_Janna19',None,'累计','霞在场时获得的利息合计25金。'),
 ('DA_LeeSin19',None,'累计','霞在场期间对玩家造成合计40伤害。'),
 ('DA_Mordekaiser19',None,'星级','不同五杀乐队成员合计9星。'),
 ('DA_Pyke19',7,'经济','战斗结算保有至少85金币。'),
 ('DA_Taliyah19',None,'站位','开战时海之歌格子上的单位要覆盖每个费用。'),
 ('DA_Teemo19',None,'累计','高能流行积累900热度。'),
 ('DA_Vladimir19',8,'站位','己方前两排合计恰有1个单位。'),
 ('DA_BaronNashor19',None,'复合','集齐5个乐团成员，同时最强玛尔扎哈打满60000伤害。'),
 ('DA_Rakan19',8,'连胜连败','达到等级后4连胜、3连败。资料对二选一还是两者都要有分歧，需核验。'),
 ('DA_Smeech19',9,'羁绊数','激活至少9种非独有羁绊，R&B 计入。'),
 ('DA_Sona19',10,'累计','玩家对战里合奏成员的灵光一闪累计20次。')
]
UNLOCKS={k:{'min_level':lv,'category':cat,'condition':rule,
            'status':'conflict' if k in ['DA_Yasuo19','DA_Rakan19'] else 'community',
            'sources':['metabot','mobalytics','topmeta','tftez']+(['riot_patch_19_2'] if k=='DA_Smeech19' else [])}
         for k,lv,cat,rule in _UNLOCK}
UNLOCKS['DA_AkaliKDA19']['exclusive_with']='DA_Akali_TrueDamage19'
UNLOCKS['DA_Akali_TrueDamage19']['exclusive_with']='DA_AkaliKDA19'

# QQ 2026-12-23 continued to show pre-hotfix values.
HOTFIX={'DA_Annie19':('ShieldAP','325/375/525','300/350/475'),
        'DA_Jax19':('APDamage','200/300/480','190/285/450')}

REFERENCES.update({
 'cn_patch_main':'https://www.d1sq.com/announcements/ann-tft-62ed0343e298',
 'true_damage_table':'https://tft.build/traits/true-damage/',
 'true_damage_academy':'https://tftacademy.com/tools/tables/true-damage-cashouts',
 'hp_tibbers':'https://lolchess.gg/champions/set19/tibbers?statistics=items&ui=',
 'hp_locke':'https://lolchess.gg/champions/set19/locke?hl=zh',
 'hp_shyvana':'https://lolchess.gg/champions/set19/shyvana?hl=en&view=guide',
 'hp_sona':'https://lolchess.gg/champions/set19/sona?hl=en&statistics=items&ui=guide',
})
HP_FALLBACK={'DA_Tibbers19':'hp_tibbers','DA_Locke19':'hp_locke','DA_Shyvana19':'hp_shyvana','DA_Sona19':'hp_sona'}
PATCH_NOTES={
 'DA_Heartsteel19':'国服19.2公告注明7档文字已到140%，实际尚未生效。不要直接用140%计战力。',
 'DA_Kayle19':'国服19.2公告注明技能持续时间仍有异常，4.5秒为说明值，待核实实效。',
 'DA_Nidalee19':'国服19.2公告注明三星扑击4000仅更新文本，实效待修复。长矛伤害另计。',
 'DA_SubmitToThePit':'国服19.2公告注明每秒加成2.5%只改文本，实际效果待修复。',
 'DA_19_RenegadeCrown':'国服19.2公告称本应给两个一星奇亚娜，实际误给一个二星，待修复。',
 'DA_19_SwiftstrikerCirclet':'Riot 原文及腾讯资料交叉核对，额外弈子为巴德和二星芸阿娜（Yunara）。',
 'DA_CountingStars':'腾讯说明缺少初始金币及乘数，不能据此计算收益。'
}
TRUE_DAMAGE=[
 {'count':3,'side':'A','prismatic':False,'effect':'A面3人，18%额外真实伤害，每击杀获2珠光贵气，胜利另得15。'},
 {'count':5,'side':'A','prismatic':False,'effect':'A面5人，30%额外真实伤害，每击杀获4珠光贵气，胜利另得20。'},
 {'count':5,'side':'A','prismatic':True,'effect':'A面棱彩，说明另列99%额外真实伤害与双倍珠光贵气，不能同普通档累加。'},
 {'count':3,'side':'B','prismatic':False,'effect':'B面3人，败北得22珠光贵气并按B面连续败场数每场另加4。取胜扣除已有珠光贵气的10%。'},
 {'count':5,'side':'B','prismatic':False,'effect':'B面5人，每回合战斗结束回复2玩家生命并获得2经验。'},
 {'count':5,'side':'B','prismatic':True,'effect':'B面棱彩任务完成后取胜不再扣珠光贵气。棱彩文本另列99%额外真实伤害与击杀掉金。'}
]