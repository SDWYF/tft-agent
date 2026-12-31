"""Popup created by the player only. No app-wide keyboard hook or forced focus return."""

from .human_channel import TOPICS, post
from .trial_status import read_json


def dialog(parent, folder, W, C):
    box = W.QDialog(None, C.Qt.Tool | C.Qt.WindowStaysOnTopHint)
    box.setWindowTitle("给主控发提醒")
    box.setFixedWidth(462)
    box.setStyleSheet(
        """
    QDialog {background:#091b2a}
    QLabel,QPushButton,QLineEdit,QComboBox {font: 15px 'Microsoft YaHei';color:#eaf5ff}
    QLineEdit,QPushButton,QComboBox {background:#17334a;border:1px solid #385670;border-radius:6px;padding:8px}
    QPushButton:default {background:#63e5c7;color:#092038;font-weight:bold}
    QComboBox QAbstractItemView {background:#17334a;color:white}
    """
    )
    form = W.QVBoxLayout(box)
    form.setContentsMargins(18, 16, 18, 16)
    topic = W.QComboBox()
    topic.addItems(TOPICS)
    edit = W.QLineEdit()
    edit.setMaxLength(120)
    edit.setPlaceholderText("例如：主坦换成约里克，肉装优先给他")
    status = W.QLabel("输入时暂停游戏操作。回车发送，Esc 取消。")
    status.setWordWrap(True)
    send = W.QPushButton("发给主控")
    send.setDefault(True)
    cancel = W.QPushButton("取消")
    cancel.setAutoDefault(False)
    bar = W.QHBoxLayout()
    bar.addWidget(topic)
    bar.addStretch()
    bar.addWidget(cancel)
    bar.addWidget(send)
    form.addWidget(edit)
    form.addWidget(status)
    form.addLayout(bar)

    def submit():
        try:
            post(
                folder,
                topic.currentText(),
                edit.text(),
                box.session,
                read_json(folder / "commentary.json").get("stage"),
            )
        except (OSError, ValueError) as exc:
            status.setText(str(exc))
            return
        edit.clear()
        box.accept()

    cancel.clicked.connect(box.reject)
    send.clicked.connect(submit)

    def present():
        if box.isVisible():
            return
        cfg = read_json(folder / "game.json")
        if not cfg.get("start") or cfg.get("closed"):
            return
        box.session = cfg["start"]
        status.setText("输入时暂停游戏操作。回车发送，Esc 取消。")
        edit.clear()
        box.move(parent.x(), parent.y() + parent.height() + 4)
        box.show()
        box.activateWindow()
        edit.setFocus()

    box.present = present
    return box
