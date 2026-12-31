from orders.story_panel import render
from pathlib import Path
p=dict(single=True,dual=False,stage="4-2",phase_text="准备期",level=8,gold=42,health=68,rank=3,ahead=3,can_message=True,watch="凯尔、约里克、洛克",economy="留 30 金  ·  已刷新 3 / 6 次  ·  八级稳住前排",assistant=dict(owner="装备助手",action="鬼索的狂暴之刃 → 凯尔",status="等待反曲弓穿戴回执，再给无用大棒",route="迅击鼓手凯尔",items="凯尔  鬼索、珠光护手    约里克  石像鬼、狂徒",next_action="约里克上场，替换过渡前排",waiting=True),coach=dict(topic="装备",count=1))
render(p).save(Path("outputs/单看板/看板预览.png"))
