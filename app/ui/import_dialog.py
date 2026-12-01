"""教师导入诗词对话框。

支持两种内容：

* 「标题：」文本格式（推荐给老师手写 / 从 Word 里粘）；
* 种子 JSON 格式（``{"poems": [...]}`` 或裸数组）。

导入前先「预览」，看清楚识别到了什么再写库；
重复导入不会产生脏数据（按 ``title + line_index`` 判重）。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..db import Database
from ..importer import (
    ParseResult,
    import_from_text,
    parse_poem_text,
    read_text_file,
)

_FORMAT_SAMPLE = """标题：春游
作者：王维
年级：3
诗句：春风吹又生
诗句：野火烧不尽

（多首诗之间空一行；「诗句：」也可以不写，直接一行一句）
以 [ 或 { 开头时会按 JSON 解析。"""


class ImportPoemsDialog(QDialog):
    """粘贴或选文件，导入老师自己的诗词。"""

    poems_imported = Signal(int)  # 本次新增的句数

    def __init__(self, db: Database, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._db = db

        self.setWindowTitle("导入诗词 — 诗童小墨")
        self.setModal(True)
        self.setMinimumSize(760, 640)
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(8)

        title = QLabel("导入诗词", self)
        title.setStyleSheet("font-size: 17px; font-weight: 600; color: #2F6B4B;")
        outer.addWidget(title)

        intro = QLabel(
            "把要教的诗粘进来（或选一个 .txt / .json 文件），先「预览」确认，再「导入」。"
            "同一首诗重复导入不会重复添加。",
            self,
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#7C7264;")
        outer.addWidget(intro)

        sample = QLabel(self)
        sample.setTextFormat(Qt.TextFormat.PlainText)
        sample.setText(_FORMAT_SAMPLE)
        sample.setObjectName("privacyNote")
        sample.setWordWrap(True)
        outer.addWidget(sample)

        self._editor = QPlainTextEdit(self)
        self._editor.setPlaceholderText("在这里粘贴诗词内容……")
        outer.addWidget(self._editor, 1)

        buttons = QHBoxLayout()
        self._file_button = QPushButton("选择文件…", self)
        self._file_button.clicked.connect(self._on_pick_file)
        self._preview_button = QPushButton("预览", self)
        self._preview_button.clicked.connect(self._on_preview)
        self._import_button = QPushButton("导入", self)
        self._import_button.setObjectName("primaryButton")
        self._import_button.clicked.connect(self._on_import)
        buttons.addWidget(self._file_button)
        buttons.addWidget(self._preview_button)
        buttons.addWidget(self._import_button)
        buttons.addStretch(1)
        close_button = QPushButton("关闭", self)
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        outer.addLayout(buttons)

        self._status_label = QLabel("", self)
        self._status_label.setWordWrap(True)
        self._status_label.setStyleSheet("color:#7C7264;")
        outer.addWidget(self._status_label)

        self._result = QPlainTextEdit(self)
        self._result.setReadOnly(True)
        self._result.setFixedHeight(120)
        self._result.setPlaceholderText("点「预览」看看识别结果")
        outer.addWidget(self._result)

    # ---------------------------------------------------------------- 动作
    def _on_pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择诗词文件",
            "",
            "诗词文件 (*.txt *.json);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            text = read_text_file(path)
        except OSError as exc:
            self._set_status(f"读不了这个文件：{exc}")
            return
        self._editor.setPlainText(text)
        self._set_status(f"已载入：{path}")
        self._on_preview()

    def _on_preview(self) -> bool:
        parsed = parse_poem_text(self._editor.toPlainText())
        self._show_parsed(parsed)
        return parsed.ok

    def _on_import(self) -> None:
        parsed, report = import_from_text(self._db, self._editor.toPlainText())
        if not parsed.poems:
            self._show_parsed(parsed)
            return
        self._show_parsed(parsed)
        summary = (
            f"导入完成：新增 {report.poems_inserted} 首 / 新增 {report.lines_inserted} 句；"
            f"已存在 {report.lines_existing} 句。"
        )
        self._set_status(summary, ok=True)
        if report.lines_inserted:
            self.poems_imported.emit(int(report.lines_inserted))

    # ---------------------------------------------------------------- 展示
    def _set_status(self, message: str, *, ok: bool = False) -> None:
        color = "#2F6B4B" if ok else "#7C7264"
        self._status_label.setStyleSheet(f"color:{color};")
        self._status_label.setText(message)

    def _show_parsed(self, parsed: ParseResult) -> None:
        lines = [parsed.summary]
        if parsed.errors:
            lines.append("")
            lines.append("⚠ 有问题：")
            lines.extend(f"· {item}" for item in parsed.errors)
        if parsed.warnings:
            lines.append("")
            lines.append("提示：")
            lines.extend(f"· {item}" for item in parsed.warnings)
        if parsed.poems:
            lines.append("")
            lines.append("将要导入：")
            for index, poem in enumerate(parsed.poems[:20], start=1):
                grade = int(poem.get("grade") or 0)
                body = " / ".join(poem.get("lines") or [])
                lines.append(
                    f"{index}. 《{poem.get('title')}》{poem.get('author') or ''}"
                    f" · {grade} 年级 · {len(poem.get('lines') or [])} 句"
                )
                lines.append(f"   {body[:60]}")
            if len(parsed.poems) > 20:
                lines.append(f"…… 还有 {len(parsed.poems) - 20} 首")
        self._result.setPlainText("\n".join(lines))
        if parsed.errors:
            self._set_status("有内容没能识别，先按上面的提示改一改。", ok=False)
        elif parsed.poems:
            self._set_status(parsed.summary + "，可以点「导入」了。", ok=True)
        else:
            self._set_status("没识别到诗词，检查一下格式。", ok=False)
