import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PyQt5 import QtCore as C, QtWidgets as W
from PyQt5.QtTest import QTest
from orders.coach_dialog import dialog
from orders.human_channel import Mailbox,publish_review,reply
from orders.trial_status import atomic,read_json
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import time,statistics
base=Path("outputs/单看板")
app=W.QApplication([])
from PyQt5 import QtGui
QtGui.QFontDatabase.addApplicationFont(__import__('os').getenv('WINDIR','.')+"/Fonts/msyh.ttc")
with TemporaryDirectory(dir="work/coach22") as d:
 d=Path(d);t0=time.perf_counter()-50
 atomic(d/"game.json",dict(start=t0,closed=False))
 atomic(d/"commentary.json",dict(stage="3-2"))
 mailbox=Mailbox(d,t0).start()
 parent=W.QWidget()
 w=dialog(parent,d,W,C)
 owner=SimpleNamespace(mailbox=mailbox)
 w.present()
 w.findChild(W.QComboBox).setCurrentIndex(1)
 edit=w.findChild(W.QLineEdit)
 edit.setText("主坦换成约里克，肉装优先给他")
 app.processEvents()
 w.grab().save(str(base/"输入提醒.png"))
 QTest.keyClick(edit,C.Qt.Key_Escape)
 assert not (d/"coach_messages.jsonl").exists()
 timing=[]
 for i in range(12):
  w.present()
  edit.setText("优先补主坦装备 "+str(i))
  t=time.perf_counter()
  QTest.keyClick(edit,C.Qt.Key_Return)
  assert not w.isVisible()
  while time.perf_counter()-t<1:
   data=mailbox.poll()
   if data and data[-1]["text"].endswith(" "+str(i)):break
   time.sleep(.005)
  publish_review(owner,d,{},data,"3-2")
  assert read_json(d/"brief.json")["human"][-1]["text"].endswith(" "+str(i))
  timing.append(round((time.perf_counter()-t)*1000,1))
 reply(d,data[-1]["id"],"先留石像鬼")
 time.sleep(.12)
 assert mailbox.poll()[-1]["reply"]=="先留石像鬼"
 mailbox.close()
 assert len((d/"coach_messages.jsonl").read_text(encoding="utf8").splitlines())==12
 print(timing,statistics.median(timing))
 atomic(base/"消息通道实测.json",dict(ms=timing,median=statistics.median(timing),poll_ms=5,window="offscreen"))
