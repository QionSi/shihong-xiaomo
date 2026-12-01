"""可复用控件与全局样式表。"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

#: 全局样式：暖白底 + 墨绿点缀，适合小学生长时间阅读。
GLOBAL_QSS = """
QMainWindow, QDialog {
    background: #FDF8F1;
}
QWidget {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif;
    font-size: 14px;
    color: #2B2B2B;
}
QLabel#appTitle {
    font-size: 22px;
    font-weight: 600;
    color: #2F6B4B;
}
QLabel#appSubtitle {
    font-size: 12px;
    color: #8A8072;
}
QLabel#sectionTitle {
    font-size: 13px;
    font-weight: 600;
    color: #3B5B46;
}
QLabel#fieldHint {
    font-size: 11px;
    color: #A0968A;
    background: transparent;
}
QLabel#stepTitle {
    font-size: 14px;
    font-weight: 600;
    color: #2F6B4B;
    padding-top: 6px;
}
QLabel#providerNote {
    font-size: 12px;
    color: #7C7264;
    background: transparent;
}
QLabel#privacyNote {
    background: #FFF6E0;
    border: 1px solid #F3E1B0;
    border-radius: 8px;
    padding: 8px 10px;
    color: #8A6D2F;
    font-size: 12px;
}
QFrame#optionalBox {
    background: #FBF7EF;
    border: 1px solid #EDE3D3;
    border-radius: 10px;
}
QLabel#sideTitle {
    font-size: 15px;
    font-weight: 600;
    color: #3B5B46;
}
QLabel#formLabel {
    color: #5C5347;
}
QFrame#sidePanel {
    background: #FAF5EC;
    border-left: 1px solid #EDE3D3;
    border-radius: 0px;
}
QFrame#statCard {
    background: #FFFFFF;
    border: 1px solid #EEE5D8;
    border-radius: 10px;
}
QLabel#statTitle {
    font-size: 12px;
    color: #8A8072;
}
QLabel#statValue {
    font-size: 18px;
    font-weight: 600;
    color: #2F6B4B;
}
QLabel#bubbleText {
    font-size: 14px;
    line-height: 150%;
    color: #2B2B2B;
    background: transparent;
    border: none;
}
QLabel#bubbleName {
    font-size: 11px;
    color: #9C9384;
    background: transparent;
    border: none;
}
QLabel#avatarAssistant {
    background: #3E8E63;
    color: #FFFFFF;
    border-radius: 16px;
    font-weight: 600;
    font-size: 14px;
}
QLabel#avatarUser {
    background: #D3A862;
    color: #FFFFFF;
    border-radius: 16px;
    font-weight: 600;
    font-size: 14px;
}
QFrame#bubbleAssistant {
    background: #FFFFFF;
    border: 1px solid #ECE3D5;
    border-radius: 14px;
}
QFrame#bubbleUser {
    background: #DFF3E4;
    border: 1px solid #CBE8D3;
    border-radius: 14px;
}
QFrame#bubbleHint {
    background: #FFF6E0;
    border: 1px solid #F3E1B0;
    border-radius: 14px;
}
QPushButton {
    background: #FFFFFF;
    border: 1px solid #DCD2C2;
    border-radius: 8px;
    padding: 7px 16px;
    color: #4A4439;
}
QPushButton:hover {
    background: #F6EFE3;
}
QPushButton:pressed {
    background: #EFE5D5;
}
QPushButton:disabled {
    color: #B3AA9C;
    background: #F3EEE5;
}
QPushButton#primaryButton {
    background: #3E8E63;
    border: 1px solid #357A54;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#primaryButton:hover {
    background: #357A54;
}
QPushButton#primaryButton:disabled {
    background: #A8C6B5;
    border-color: #A8C6B5;
}
QPushButton#dangerButton {
    color: #B4423A;
    border-color: #E5C9C5;
}
QPushButton#modeButton {
    background: #FFFFFF;
    border: 1px solid #DCD2C2;
    border-radius: 15px;
    padding: 5px 14px;
    color: #4A4439;
}
QPushButton#modeButton:hover {
    background: #F6EFE3;
}
QPushButton#modeButton:checked {
    background: #3E8E63;
    border-color: #357A54;
    color: #FFFFFF;
    font-weight: 600;
}
QToolButton {
    background: #FFFFFF;
    border: 1px solid #DCD2C2;
    border-radius: 8px;
    padding: 6px 12px;
    color: #4A4439;
}
QToolButton:hover {
    background: #F6EFE3;
}
QToolButton:checked {
    background: #EFE5D5;
    border-color: #D9CDB9;
}
QToolButton#advancedToggle {
    background: transparent;
    border: none;
    padding: 4px 2px;
    color: #3B5B46;
    font-weight: 600;
    text-align: left;
}
QToolButton#advancedToggle:hover {
    color: #2F6B4B;
}
QToolButton#advancedToggle:checked {
    background: transparent;
    color: #2F6B4B;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #FFFFFF;
    border: 1px solid #DCD2C2;
    border-radius: 8px;
    padding: 6px 10px;
    selection-background-color: #BFE3CC;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #6FAE8B;
}
QLineEdit#answerInput {
    padding: 10px 12px;
    font-size: 15px;
}
QScrollArea {
    border: none;
    background: transparent;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #D9CFBF;
    border-radius: 5px;
    min-height: 30px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QStatusBar {
    background: #F7F1E6;
    color: #7C7264;
    border-top: 1px solid #EDE3D3;
}
QToolTip {
    background: #FFFFFF;
    border: 1px solid #DCD2C2;
    color: #2B2B2B;
}
"""

BUBBLE_MAX_WIDTH = 560
BUBBLE_MIN_WIDTH_ASSISTANT = 300
BUBBLE_MIN_WIDTH_USER = 140


class ChatBubble(QFrame):
    """一条对话气泡：小墨靠左，学生靠右，支持流式追加。"""

    ROLE_ASSISTANT = "assistant"
    ROLE_USER = "user"

    def __init__(
        self, role: str, text: str = "", parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self._role = role if role in (self.ROLE_ASSISTANT, self.ROLE_USER) else self.ROLE_ASSISTANT
        self._build(text)

    def _build(self, text: str) -> None:
        is_assistant = self._role == self.ROLE_ASSISTANT
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(10)

        avatar = QLabel("墨" if is_assistant else "我", self)
        avatar.setObjectName("avatarAssistant" if is_assistant else "avatarUser")
        avatar.setFixedSize(32, 32)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        bubble = QFrame(self)
        bubble.setObjectName("bubbleAssistant" if is_assistant else "bubbleUser")
        bubble.setMaximumWidth(BUBBLE_MAX_WIDTH)
        bubble.setMinimumWidth(
            BUBBLE_MIN_WIDTH_ASSISTANT if is_assistant else BUBBLE_MIN_WIDTH_USER
        )
        bubble.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

        inner = QVBoxLayout(bubble)
        inner.setContentsMargins(14, 9, 14, 11)
        inner.setSpacing(3)

        name = QLabel("小墨" if is_assistant else "我", bubble)
        name.setObjectName("bubbleName")

        body = QLabel(text, bubble)
        body.setObjectName("bubbleText")
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

        inner.addWidget(name)
        inner.addWidget(body)

        if is_assistant:
            outer.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
            outer.addWidget(bubble, 0)
            outer.addStretch(1)
        else:
            outer.addStretch(1)
            outer.addWidget(bubble, 0)
            outer.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)

        self._body = body
        self._bubble = bubble

    # ------------------------------------------------------------------ 内容
    @property
    def role(self) -> str:
        return self._role

    def text(self) -> str:
        return self._body.text()

    def set_text(self, text: str) -> None:
        self._body.setText(text or "")
        self._refresh_geometry()

    def append_text(self, chunk: str) -> None:
        if not chunk:
            return
        self._body.setText(self._body.text() + chunk)
        self._refresh_geometry()

    def set_hint_style(self, enabled: bool = True) -> None:
        """提示类气泡换一个浅黄色底，便于眼睛区分。"""

        self._bubble.setObjectName("bubbleHint" if enabled else "bubbleAssistant")
        self._bubble.style().unpolish(self._bubble)
        self._bubble.style().polish(self._bubble)

    def _refresh_geometry(self) -> None:
        self._body.adjustSize()
        self._body.updateGeometry()
        self.updateGeometry()


class ApiStatusBadge(QLabel):
    """右侧状态区的 API 状态徽标。"""

    STATE_ONLINE = "online"
    STATE_OFFLINE = "offline"
    STATE_DEGRADED = "degraded"

    _TEXT = {
        STATE_ONLINE: "● 已连接模型",
        STATE_OFFLINE: "● 离线模式",
        STATE_DEGRADED: "● 连接异常，用本地话术",
    }
    _STYLE = {
        STATE_ONLINE: "background:#E4F3E8; color:#2F6B4B; border:1px solid #C6E3D0;",
        STATE_OFFLINE: "background:#EEEAE2; color:#6F6555; border:1px solid #DFD7C9;",
        STATE_DEGRADED: "background:#FDEDE0; color:#B4551F; border:1px solid #F5D2B8;",
    }

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_state(self.STATE_OFFLINE)

    def set_state(self, state: str) -> None:
        if state not in self._TEXT:
            state = self.STATE_OFFLINE
        self._state = state
        self.setText(self._TEXT[state])
        self.setStyleSheet(
            "border-radius: 9px; padding: 6px 10px; font-size: 12px; "
            + self._STYLE[state]
        )

    @property
    def state(self) -> str:
        return getattr(self, "_state", self.STATE_OFFLINE)


class StatCard(QFrame):
    """右侧状态区的小卡片：一个标题 + 一个数值。"""

    def __init__(
        self, title: str, value: str = "—", parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("statCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 10)
        layout.setSpacing(2)

        self._title = QLabel(title, self)
        self._title.setObjectName("statTitle")
        self._value = QLabel(value, self)
        self._value.setObjectName("statValue")

        layout.addWidget(self._title)
        layout.addWidget(self._value)

    def set_value(self, value: str) -> None:
        self._value.setText(value or "—")

    def value(self) -> str:
        return self._value.text()


class SectionTitle(QLabel):
    def __init__(self, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("sideTitle")
