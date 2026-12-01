"""教师自定义题目对话框。

老师可以按四种题型写自己的题：诗句接龙 / 释义猜句 / 飞花令 / 诗词创作。
写好的题会存进 ``custom_questions`` 表，出题时和内置诗库混合使用
（创作题优先用老师写的）。
"""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..db import Database
from ..models import (
    QUESTION_CREATE,
    QUESTION_TYPE_LABELS,
    QUESTION_TYPES,
)

_GRADE_LABELS = ["全部年级", "一年级", "二年级", "三年级", "四年级", "五年级", "六年级"]


class CustomQuestionsDialog(QDialog):
    """增删改查老师自己的题目。"""

    questions_changed = Signal()

    def __init__(self, db: Database, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._db = db
        self._current_id: Optional[int] = None

        self.setWindowTitle("自定义题目 — 诗童小墨")
        self.setModal(True)
        self.setMinimumSize(840, 580)
        self.resize(900, 700)
        self._build_ui()
        self._reload_list()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(8)

        title = QLabel("自定义题目", self)
        title.setStyleSheet("font-size: 17px; font-weight: 600; color: #2F6B4B;")
        outer.addWidget(title)

        intro = QLabel(
            "给老师用：写好的题会和诗库混着出。创作题可以只写题面和要求，不用给标准答案。",
            self,
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#7C7264;")
        outer.addWidget(intro)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(self._build_list_panel())
        splitter.addWidget(self._build_form_panel())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 560])
        outer.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        self._status_label = QLabel("", self)
        self._status_label.setWordWrap(True)
        self._status_label.setStyleSheet("color:#7C7264;")
        bottom.addWidget(self._status_label, 1)
        close_button = QPushButton("关闭", self)
        close_button.clicked.connect(self.accept)
        bottom.addWidget(close_button)
        outer.addLayout(bottom)

    def _build_list_panel(self) -> QWidget:
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(6)

        self._list = QListWidget(panel)
        self._list.currentItemChanged.connect(self._on_selection_changed)
        layout.addWidget(self._list, 1)

        row = QHBoxLayout()
        new_button = QPushButton("新建", panel)
        new_button.setObjectName("primaryButton")
        new_button.clicked.connect(self._on_new)
        delete_button = QPushButton("删除", panel)
        delete_button.setObjectName("dangerButton")
        delete_button.clicked.connect(self._on_delete)
        row.addWidget(new_button)
        row.addWidget(delete_button)
        layout.addLayout(row)
        return panel

    def _build_form_panel(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(8)
        scroll.setWidget(body)

        top_row = QHBoxLayout()
        self._type_combo = QComboBox(body)
        for question_type in QUESTION_TYPES:
            self._type_combo.addItem(QUESTION_TYPE_LABELS[question_type], question_type)
        self._type_combo.currentIndexChanged.connect(self._on_type_changed)
        self._grade_combo = QComboBox(body)
        for index, label in enumerate(_GRADE_LABELS):
            self._grade_combo.addItem(label, index)
        self._enabled_check = QCheckBox("启用（出题时会被抽到）", body)
        self._enabled_check.setChecked(True)
        top_row.addWidget(QLabel("题型", body))
        top_row.addWidget(self._type_combo, 1)
        top_row.addWidget(QLabel("年级", body))
        top_row.addWidget(self._grade_combo, 1)
        top_row.addWidget(self._enabled_check, 0)
        layout.addLayout(top_row)

        layout.addWidget(self._small_label("题面：学生看到的话"))
        self._prompt_edit = QPlainTextEdit(body)
        self._prompt_edit.setPlaceholderText("例如：我先来上句「白日依山尽」，你接下一句。")
        self._prompt_edit.setFixedHeight(96)
        layout.addWidget(self._prompt_edit)

        self._answer_label = self._small_label("参考答案")
        layout.addWidget(self._answer_label)
        self._answer_edit = QLineEdit(body)
        self._answer_edit.setPlaceholderText("学生要答出的那句诗；创作题可以留空")
        layout.addWidget(self._answer_edit)

        self._accepts_label = self._small_label("可接受说法（每行一个，可留空）")
        layout.addWidget(self._accepts_label)
        self._accepts_edit = QPlainTextEdit(body)
        self._accepts_edit.setFixedHeight(64)
        self._accepts_edit.setPlaceholderText("例如：\n白日依山尽\n白日依山近")
        layout.addWidget(self._accepts_edit)

        layout.addWidget(
            self._small_label("关键词 / 令字（逗号分隔，用来判定「接近」和给提示）")
        )
        self._keywords_edit = QLineEdit(body)
        self._keywords_edit.setPlaceholderText("例如：白日, 依山")
        layout.addWidget(self._keywords_edit)

        layout.addWidget(self._small_label("提示（可留空，学生点「提示」时给）"))
        self._hint_edit = QLineEdit(body)
        self._hint_edit.setPlaceholderText("例如：想一想太阳落山的样子")
        layout.addWidget(self._hint_edit)

        self._requirement_box = QFrame(body)
        self._requirement_box.setObjectName("optionalBox")
        req_layout = QVBoxLayout(self._requirement_box)
        req_layout.setContentsMargins(12, 10, 12, 10)
        req_layout.setSpacing(6)
        req_layout.addWidget(self._small_label("创作要求（只对「诗词创作」生效）"))
        req_row = QHBoxLayout()
        req_row.addWidget(QLabel("最少字数", self._requirement_box))
        self._min_chars_spin = QSpinBox(self._requirement_box)
        self._min_chars_spin.setRange(0, 60)
        self._min_chars_spin.setValue(5)
        req_row.addWidget(self._min_chars_spin)
        self._avoid_copy_check = QCheckBox("不能照抄示例句", self._requirement_box)
        self._avoid_copy_check.setChecked(True)
        req_row.addWidget(self._avoid_copy_check)
        req_row.addStretch(1)
        req_layout.addLayout(req_row)
        layout.addWidget(self._requirement_box)
        layout.addStretch(1)

        # 保存按钮固定在底部，不随表单滚动，永远点得到
        panel = QWidget(self)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(6)
        panel_layout.addWidget(scroll, 1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        self._save_button = QPushButton("保存这道题", panel)
        self._save_button.setObjectName("primaryButton")
        self._save_button.setMinimumWidth(140)
        self._save_button.clicked.connect(self._on_save)
        footer.addWidget(self._save_button)
        panel_layout.addLayout(footer)

        self._on_type_changed()
        return panel

    def _small_label(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setObjectName("formLabel")
        return label

    # ---------------------------------------------------------------- 数据
    def _reload_list(self, select_id: Optional[int] = None) -> None:
        self._list.blockSignals(True)
        self._list.clear()
        questions = self._db.list_custom_questions()
        for question in questions:
            grade_text = (
                _GRADE_LABELS[question.grade] if 1 <= question.grade <= 6 else "全部年级"
            )
            prefix = "" if question.enabled else "（已停用）"
            text = (
                f"{prefix}[{QUESTION_TYPE_LABELS.get(question.question_type, '题目')}] "
                f"{question.prompt_text.strip().splitlines()[0][:24]}"
            )
            item = QListWidgetItem(f"{text}  ·  {grade_text}")
            item.setData(Qt.ItemDataRole.UserRole, question.id)
            self._list.addItem(item)
            if select_id is not None and question.id == select_id:
                self._list.setCurrentItem(item)
        self._list.blockSignals(False)
        if self._list.count() == 0:
            self._status_label.setText("还没有自定义题目，点「新建」写第一道吧。")
        elif select_id is None:
            self._status_label.setText(f"共 {len(questions)} 道自定义题目。")

    def _on_selection_changed(self, current, _previous) -> None:
        if current is None:
            return
        question_id = int(current.data(Qt.ItemDataRole.UserRole) or 0)
        question = self._db.get_custom_question(question_id)
        if question is None:
            return
        self._current_id = question.id
        index = self._type_combo.findData(question.question_type)
        if index >= 0:
            self._type_combo.setCurrentIndex(index)
        self._grade_combo.setCurrentIndex(max(0, min(6, question.grade)))
        self._enabled_check.setChecked(question.enabled)
        self._prompt_edit.setPlainText(question.prompt_text)
        self._answer_edit.setText(question.answer)
        self._accepts_edit.setPlainText("\n".join(question.accepts))
        self._keywords_edit.setText(", ".join(question.keywords))
        self._hint_edit.setText(question.hint)
        requirement = dict(question.requirement or {})
        try:
            self._min_chars_spin.setValue(int(requirement.get("min_chars") or 5))
        except (TypeError, ValueError):
            self._min_chars_spin.setValue(5)
        self._avoid_copy_check.setChecked(bool(requirement.get("avoid_copy", True)))
        self._status_label.setText("改完记得点「保存这道题」。")

    def _on_type_changed(self, *_args) -> None:
        is_create = self._type_combo.currentData() == QUESTION_CREATE
        self._requirement_box.setVisible(is_create)
        self._accepts_label.setVisible(not is_create)
        self._accepts_edit.setVisible(not is_create)
        if is_create:
            self._answer_label.setText("示例句（可选，给学生看个样子）")
        else:
            self._answer_label.setText("参考答案")

    def _collect(self) -> Dict[str, object]:
        accepts = [
            line.strip()
            for line in self._accepts_edit.toPlainText().splitlines()
            if line.strip()
        ]
        keywords = [
            word.strip()
            for word in self._keywords_edit.text().replace("，", ",").split(",")
            if word.strip()
        ]
        requirement = {}
        if self._type_combo.currentData() == QUESTION_CREATE:
            requirement = {
                "min_chars": int(self._min_chars_spin.value()),
                "avoid_copy": bool(self._avoid_copy_check.isChecked()),
                "must_contain": keywords,
            }
        return {
            "question_type": self._type_combo.currentData(),
            "grade": int(self._grade_combo.currentData() or 0),
            "prompt_text": self._prompt_edit.toPlainText().strip(),
            "answer": self._answer_edit.text().strip(),
            "accepts": accepts,
            "keywords": keywords,
            "hint": self._hint_edit.text().strip(),
            "requirement": requirement,
            "enabled": self._enabled_check.isChecked(),
        }

    # ---------------------------------------------------------------- 动作
    def _on_new(self) -> None:
        self._current_id = None
        self._prompt_edit.clear()
        self._answer_edit.clear()
        self._accepts_edit.clear()
        self._keywords_edit.clear()
        self._hint_edit.clear()
        self._enabled_check.setChecked(True)
        self._min_chars_spin.setValue(5)
        self._avoid_copy_check.setChecked(True)
        self._list.clearSelection()
        self._prompt_edit.setFocus()
        self._status_label.setText("新题目：填好题面后点「保存这道题」。")

    def _on_save(self) -> None:
        data = self._collect()
        if not data["prompt_text"]:
            self._status_label.setText("题面不能为空。")
            return
        if data["question_type"] != QUESTION_CREATE and not data["answer"]:
            self._status_label.setText("非创作题需要一个参考答案。")
            return

        if self._current_id is None:
            question_id = self._db.add_custom_question(
                question_type=str(data["question_type"]),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                accepts=data["accepts"],
                keywords=data["keywords"],
                hint=str(data["hint"]),
                grade=int(data["grade"]),
                requirement=data["requirement"],
                enabled=bool(data["enabled"]),
            )
        else:
            question_id = self._current_id
            self._db.update_custom_question(
                question_id,
                question_type=str(data["question_type"]),
                prompt_text=str(data["prompt_text"]),
                answer=str(data["answer"]),
                accepts=data["accepts"],
                keywords=data["keywords"],
                hint=str(data["hint"]),
                grade=int(data["grade"]),
                requirement=data["requirement"],
                enabled=bool(data["enabled"]),
            )

        self._current_id = question_id
        self._reload_list(select_id=question_id)
        self._status_label.setText("已保存，出题时就会用上。")
        self.questions_changed.emit()

    def _on_delete(self) -> None:
        if self._current_id is None:
            self._status_label.setText("先在左边选一道题。")
            return
        box = QMessageBox(self)
        box.setWindowTitle("删除题目")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("确定删掉这道自定义题目吗？删除后不能恢复。")
        yes_button = box.addButton("删除", QMessageBox.ButtonRole.DestructiveRole)
        no_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no_button)
        box.exec()
        if box.clickedButton() is not yes_button:
            return
        self._db.delete_custom_question(self._current_id)
        self._current_id = None
        self._on_new()
        self._reload_list()
        self._status_label.setText("已删除。")
        self.questions_changed.emit()
