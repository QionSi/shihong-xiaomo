"""滚动对话区：气泡列表 + 自动滚到底部。"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from .widgets import ChatBubble


class ChatView(QScrollArea):
    """左侧的对话流。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QScrollArea.Shape.NoFrame)

        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(10, 12, 10, 12)
        self._layout.setSpacing(6)
        self._layout.addStretch(1)
        self.setWidget(self._container)

        self._bubbles: List[ChatBubble] = []

    # ---------------------------------------------------------------- 气泡
    def add_bubble(
        self, role: str, text: str = "", *, hint: bool = False
    ) -> ChatBubble:
        bubble = ChatBubble(role, text)
        if hint:
            bubble.set_hint_style(True)
        # 插在末尾的 stretch 之前，保持气泡从上往下排列。
        self._layout.insertWidget(self._layout.count() - 1, bubble)
        self._bubbles.append(bubble)
        self.scroll_to_bottom()
        return bubble

    def append_chunk(self, bubble: ChatBubble, chunk: str) -> None:
        bubble.append_text(chunk)
        self.scroll_to_bottom()

    def clear_messages(self) -> None:
        for bubble in self._bubbles:
            self._layout.removeWidget(bubble)
            bubble.setParent(None)
            bubble.deleteLater()
        self._bubbles.clear()

    def bubble_count(self) -> int:
        return len(self._bubbles)

    @property
    def bubbles(self) -> List[ChatBubble]:
        return list(self._bubbles)

    # ---------------------------------------------------------------- 滚动
    def scroll_to_bottom(self) -> None:
        # 布局还没算完就滚动会滚不到位，延后两次更稳。
        QTimer.singleShot(0, self._scroll_now)
        QTimer.singleShot(40, self._scroll_now)

    def _scroll_now(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())
