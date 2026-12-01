"""主窗口：左侧对话区，右侧状态区。

在项目书规格之上新增了四件事：

* 教师菜单：自定义题目 / 导入诗词；
* 题型可选（自动轮换 / 接龙 / 猜句 / 飞花令 / 诗词创作）；
* 「自由聊天」模式：多轮对话，不再是问答；
* 离线时聊天降级为本地话术。

本模块不含任何家长旁听 / 家长统计入口，也没有语音功能。
"""

from __future__ import annotations

import logging
import uuid
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..api_client import ApiClient
from ..config import AppConfig, ConfigManager
from ..db import Database
from ..fallback import local_chat_reply
from ..judge import JudgeEngine, JudgeResult
from ..models import (
    LABEL_INVALID,
    LABEL_NEAR,
    LABEL_WRONG,
    POSITIVE_LABELS,
    QUESTION_CREATE,
    QUESTION_GUESS,
    QUESTION_TYPE_LABELS,
    QUESTION_TYPES,
    SOURCE_CREATIVE,
    SOURCE_CUSTOM,
)
from ..prompts import (
    SYSTEM_PROMPT,
    build_chat_messages,
    build_chat_user_prompt,
    build_create_user_prompt,
)
from ..scheduler import QuestionScheduler
from ..workers import GlossWorker, StreamChatWorker
from .chat_view import ChatView
from .custom_questions_dialog import CustomQuestionsDialog
from .import_dialog import ImportPoemsDialog
from .settings_dialog import SettingsDialog as _SettingsDialog
from .widgets import ApiStatusBadge, ChatBubble, SectionTitle, StatCard

LOGGER = logging.getLogger(__name__)

_WELCOME = (
    "你好，我是小墨，陪你玩古诗的伙伴。\n"
    "玩法有四种：诗句接龙、释义猜句、飞花令、诗词创作。点「新回合」随时换一题。"
)

_CHAT_WELCOME = (
    "现在开始自由聊天啦。\n"
    "可以问小墨诗里的画面、诗人的故事，也可以说「帮我看看我写的这句」。"
)

_HINT_LEVEL_BY_LABEL = {LABEL_INVALID: 0, LABEL_NEAR: 1, LABEL_WRONG: 2}

#: 出题方式下拉项（界面显示，内部值）
_MODE_CHOICES = [
    ("auto", "自动轮换"),
    (QUESTION_TYPES[0], QUESTION_TYPE_LABELS[QUESTION_TYPES[0]]),
    (QUESTION_TYPES[1], QUESTION_TYPE_LABELS[QUESTION_TYPES[1]]),
    (QUESTION_TYPES[2], QUESTION_TYPE_LABELS[QUESTION_TYPES[2]]),
    (QUESTION_CREATE, QUESTION_TYPE_LABELS[QUESTION_CREATE]),
]


class MainWindow(QMainWindow):
    """诗童小墨主窗口。"""

    def __init__(
        self,
        manager: ConfigManager,
        cfg: AppConfig,
        db: Database,
        api_client: ApiClient,
        judge: Optional[JudgeEngine] = None,
        scheduler: Optional[QuestionScheduler] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._manager = manager
        self._cfg = cfg
        self._db = db
        self._api = api_client
        self._judge = judge or JudgeEngine(db)
        self._scheduler = scheduler or QuestionScheduler(db, self._judge)

        self._question: Optional[Dict] = None
        self._round_id: str = uuid.uuid4().hex
        self._attempt: int = 1
        self._awaiting_answer: bool = False
        self._last_judge: Optional[JudgeResult] = None
        self._degraded: bool = False
        self._mode: str = "practice"  # practice / chat
        self._chat_history: List[Dict[str, str]] = []

        self._question_bubble: Optional[ChatBubble] = None
        self._stream_bubble: Optional[ChatBubble] = None
        self._stream_worker: Optional[StreamChatWorker] = None
        self._gloss_worker: Optional[GlossWorker] = None
        self._gloss_line_id: int = 0
        self._gloss_requested: List[int] = []

        self._build_ui()
        self._refresh_api_badge()
        self._refresh_stats()
        self._greet()

        # 启动后自动出一题，用户也可以随时点「新回合」。
        QTimer.singleShot(200, self._on_new_round)

    # ---------------------------------------------------------------- 构建
    def _build_ui(self) -> None:
        self.setWindowTitle("诗童小墨 · 陪小学生玩古诗")
        self.resize(1100, 720)
        self.setMinimumSize(940, 620)

        central = QWidget(self)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_chat_panel(central), 1)
        root.addWidget(self._build_status_panel(central), 0)
        self.setCentralWidget(central)

        self.statusBar().showMessage("准备好了，随时可以开始。")
        self._build_menu()

    def _build_chat_panel(self, parent: QWidget) -> QWidget:
        panel = QWidget(parent)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("诗童小墨", panel)
        title.setObjectName("appTitle")
        subtitle = QLabel(
            "和一年级到六年级的古诗做朋友：接诗句、猜画面、玩飞花令、自己写一句。",
            panel,
        )
        subtitle.setObjectName("appSubtitle")
        subtitle.setWordWrap(True)
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        self._practice_button = QPushButton("出题练习", panel)
        self._practice_button.setObjectName("modeButton")
        self._practice_button.setCheckable(True)
        self._practice_button.setChecked(True)
        self._practice_button.clicked.connect(lambda: self._switch_mode("practice"))
        self._chat_button = QPushButton("自由聊天", panel)
        self._chat_button.setObjectName("modeButton")
        self._chat_button.setCheckable(True)
        self._chat_button.clicked.connect(lambda: self._switch_mode("chat"))
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self._practice_button)
        self._mode_group.addButton(self._chat_button)
        mode_row.addWidget(self._practice_button)
        mode_row.addWidget(self._chat_button)
        header.addLayout(mode_row, 0)
        layout.addLayout(header)

        self.chat_view = ChatView(panel)
        layout.addWidget(self.chat_view, 1)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self.input_edit = QLineEdit(panel)
        self.input_edit.setObjectName("answerInput")
        self.input_edit.setPlaceholderText("输入你的答案，按回车发送")
        self.input_edit.returnPressed.connect(self._on_input_return)
        self.send_button = QPushButton("发送", panel)
        self.send_button.setObjectName("primaryButton")
        self.send_button.setMinimumWidth(88)
        self.send_button.clicked.connect(self._on_input_return)
        input_row.addWidget(self.input_edit, 1)
        input_row.addWidget(self.send_button, 0)
        layout.addLayout(input_row)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        self.new_round_button = QPushButton("新回合", panel)
        self.new_round_button.clicked.connect(self._on_new_round)
        self.hint_button = QPushButton("提示", panel)
        self.hint_button.clicked.connect(self._on_hint)
        self.hint_button.setEnabled(False)
        self.clear_chat_button = QPushButton("清空对话", panel)
        self.clear_chat_button.clicked.connect(self._on_clear_chat)
        self.clear_chat_button.setVisible(False)
        button_row.addWidget(self.new_round_button, 0)
        button_row.addWidget(self.hint_button, 0)
        button_row.addWidget(self.clear_chat_button, 0)
        button_row.addStretch(1)
        tip = QLabel("对错由本机规则判定，小墨只负责鼓励和提示。", panel)
        tip.setObjectName("appSubtitle")
        button_row.addWidget(tip, 0)
        layout.addLayout(button_row)
        return panel

    def _build_status_panel(self, parent: QWidget) -> QWidget:
        panel = QFrame(parent)
        panel.setObjectName("sidePanel")
        panel.setFixedWidth(300)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        layout.addWidget(SectionTitle("状态区", panel))

        grade_row = QHBoxLayout()
        grade_label = QLabel("当前年级", panel)
        grade_label.setObjectName("formLabel")
        self.grade_combo = QComboBox(panel)
        for grade in range(1, 7):
            self.grade_combo.addItem(f"{grade} 年级", grade)
        self.grade_combo.setCurrentIndex(0)
        self.grade_combo.currentIndexChanged.connect(self._on_grade_changed)
        grade_row.addWidget(grade_label, 0)
        grade_row.addStretch(1)
        grade_row.addWidget(self.grade_combo, 0)
        layout.addLayout(grade_row)

        mode_row = QHBoxLayout()
        mode_label = QLabel("出题方式", panel)
        mode_label.setObjectName("formLabel")
        self.practice_combo = QComboBox(panel)
        for value, label in _MODE_CHOICES:
            self.practice_combo.addItem(label, value)
        self.practice_combo.currentIndexChanged.connect(self._on_practice_mode_changed)
        mode_row.addWidget(mode_label, 0)
        mode_row.addStretch(1)
        mode_row.addWidget(self.practice_combo, 0)
        layout.addLayout(mode_row)

        self.power_card = StatCard("诗力值", "0 点", panel)
        self.streak_card = StatCard("连对次数", "0 连对", panel)
        self.type_card = StatCard("当前题型", "—", panel)
        self.poem_card = StatCard("本句出处", "—", panel)
        layout.addWidget(self.power_card)
        layout.addWidget(self.streak_card)
        layout.addWidget(self.type_card)
        layout.addWidget(self.poem_card)

        api_label = QLabel("模型连接", panel)
        api_label.setObjectName("statTitle")
        self.api_badge = ApiStatusBadge(panel)
        layout.addWidget(api_label)
        layout.addWidget(self.api_badge)

        self.settings_button = QPushButton("设置", panel)
        self.settings_button.clicked.connect(self._on_open_settings)
        layout.addWidget(self.settings_button)

        layout.addStretch(1)
        note = QLabel(
            "离线也能出题、判题，只是话术换成小墨的本地模板。",
            panel,
        )
        note.setWordWrap(True)
        note.setObjectName("appSubtitle")
        layout.addWidget(note)
        return panel

    def _build_menu(self) -> None:
        menubar = self.menuBar()

        game_menu = menubar.addMenu("游戏")
        new_action = QAction("新回合", self)
        new_action.setShortcut(QKeySequence("Ctrl+N"))
        new_action.triggered.connect(self._on_new_round)
        game_menu.addAction(new_action)

        hint_action = QAction("提示", self)
        hint_action.setShortcut(QKeySequence("Ctrl+H"))
        hint_action.triggered.connect(self._on_hint)
        game_menu.addAction(hint_action)

        game_menu.addSeparator()
        quit_action = QAction("退出", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.close)
        game_menu.addAction(quit_action)

        teacher_menu = menubar.addMenu("教师")
        custom_action = QAction("自定义题目…", self)
        custom_action.setShortcut(QKeySequence("Ctrl+T"))
        custom_action.triggered.connect(self._on_open_custom_questions)
        teacher_menu.addAction(custom_action)

        import_action = QAction("导入诗词…", self)
        import_action.setShortcut(QKeySequence("Ctrl+I"))
        import_action.triggered.connect(self._on_open_import_poems)
        teacher_menu.addAction(import_action)

        settings_menu = menubar.addMenu("设置")
        api_action = QAction("模型设置…", self)
        api_action.setShortcut(QKeySequence("Ctrl+,"))
        api_action.triggered.connect(self._on_open_settings)
        settings_menu.addAction(api_action)

    # ------------------------------------------------------------ 欢迎与状态
    def _greet(self) -> None:
        self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, _WELCOME)
        self._set_input_enabled(False)

    def _refresh_api_badge(self) -> None:
        if not self._api.is_ready:
            state = ApiStatusBadge.STATE_OFFLINE
        elif self._degraded:
            state = ApiStatusBadge.STATE_DEGRADED
        else:
            state = ApiStatusBadge.STATE_ONLINE
        self.api_badge.set_state(state)

    def _refresh_stats(self) -> None:
        stats = self._db.session_stats()
        self.power_card.set_value(f"{stats.power} 点")
        self.streak_card.set_value(f"{stats.streak} 连对")
        self.streak_card.setToolTip(f"最佳连对：{stats.best_streak} 次")
        self._stats = stats

    def _current_grade(self) -> int:
        data = self.grade_combo.currentData()
        return int(data) if data else 1

    def _practice_mode(self) -> str:
        data = self.practice_combo.currentData()
        return str(data) if data else "auto"

    def _set_input_enabled(self, enabled: bool) -> None:
        self.input_edit.setEnabled(enabled)
        self.send_button.setEnabled(enabled)
        if enabled:
            self.input_edit.setFocus()

    # ---------------------------------------------------------------- 模式
    def _switch_mode(self, mode: str) -> None:
        if mode == self._mode:
            return
        self._stop_streaming()
        self._mode = mode
        self.chat_view.clear_messages()

        is_chat = mode == "chat"
        self._practice_button.setChecked(not is_chat)
        self._chat_button.setChecked(is_chat)
        self.new_round_button.setVisible(not is_chat)
        self.hint_button.setVisible(not is_chat)
        self.clear_chat_button.setVisible(is_chat)
        self.practice_combo.setEnabled(not is_chat)
        self.chat_view.add_bubble(
            ChatBubble.ROLE_ASSISTANT, _CHAT_WELCOME if is_chat else _WELCOME
        )

        if is_chat:
            self._question = None
            self._awaiting_answer = False
            self._chat_history.clear()
            self.type_card.set_value("自由聊天")
            self.poem_card.set_value("—")
            self.input_edit.setPlaceholderText("想和小墨聊什么？回车发送")
            self._set_input_enabled(True)
            self.statusBar().showMessage("自由聊天：想聊什么都可以，小墨陪你。")
        else:
            self.input_edit.setPlaceholderText("输入你的答案，按回车发送")
            self.statusBar().showMessage("回到出题练习。")
            self._on_new_round()

    def _on_input_return(self) -> None:
        if self._mode == "chat":
            self._on_chat_send()
        else:
            self._on_send()

    # ---------------------------------------------------------------- 出题
    def _on_new_round(self) -> None:
        if self._mode == "chat":
            return
        self._stop_streaming()
        grade = self._current_grade()
        last_type = self._question["question_type"] if self._question else None
        question = self._scheduler.next_question(
            grade, last_type, mode=self._practice_mode()
        )

        self._question = question
        self._round_id = uuid.uuid4().hex
        self._attempt = 1
        self._awaiting_answer = True
        self._last_judge = None

        type_label = QUESTION_TYPE_LABELS.get(question["question_type"], "古诗")
        self.type_card.set_value(type_label)
        source = question.get("source")
        if source in (SOURCE_CUSTOM, SOURCE_CREATIVE):
            self.poem_card.set_value(question.get("title") or "老师出题")
        else:
            title = question.get("title") or ""
            author = question.get("author") or ""
            self.poem_card.set_value(f"《{title}》{author}" if title else "—")

        self._question_bubble = self.chat_view.add_bubble(
            ChatBubble.ROLE_ASSISTANT, question["prompt_text"]
        )
        self._set_input_enabled(True)
        self.hint_button.setEnabled(True)
        self.input_edit.clear()
        self.statusBar().showMessage(
            f"{type_label}开始了，输入答案后按回车。"
            if question["canonical"] or question["question_type"] == QUESTION_CREATE
            else "诗库还没有内容，请检查种子数据。"
        )

        # 题型 B：本地释义兜底时，若 API 可用则异步换成模型生成并缓存。
        if (
            question["question_type"] == QUESTION_GUESS
            and question.get("gloss_source") == "local"
            and self._api.is_ready
        ):
            self._request_gloss(question)

    # ---------------------------------------------------------------- 作答
    def _on_send(self) -> None:
        if self._question is None or (
            not self._question.get("canonical")
            and self._question.get("question_type") != QUESTION_CREATE
        ):
            self.statusBar().showMessage("先点「新回合」开始一题吧。")
            return
        if not self._awaiting_answer:
            self.statusBar().showMessage("这一题答完啦，点「新回合」继续。")
            return
        if self._stream_worker is not None:
            return

        answer = self.input_edit.text().strip()
        self.input_edit.clear()
        self.chat_view.add_bubble(
            ChatBubble.ROLE_USER, answer if answer else "（没有输入）"
        )

        question = self._question
        if question.get("source") in (SOURCE_CUSTOM, SOURCE_CREATIVE):
            result = self._judge.judge_custom(question, answer)
        else:
            result = self._judge.judge(
                question["question_type"],
                int(question["poem_line_id"]),
                answer,
                keyword=question.get("keyword") or None,
                canonical=question.get("canonical") or None,
            )
        self._last_judge = result

        poem_line_id = int(question.get("poem_line_id") or 0)
        self._db.add_session_log(
            round_id=self._round_id,
            question_type=question["question_type"],
            judge_label=result.label,
            attempt_count=self._attempt,
            poem_line_id=poem_line_id or None,
            custom_question_id=int(question.get("custom_id") or 0) or None,
        )
        self._refresh_stats()

        if result.label in POSITIVE_LABELS:
            self._awaiting_answer = False
            self.hint_button.setEnabled(False)
        else:
            self._awaiting_answer = True
            self._attempt += 1
        question["attempt"] = self._attempt

        self._set_input_enabled(False)
        self._respond(result, answer)

    def _respond(self, result: JudgeResult, answer: str) -> None:
        question = self._question or {}
        if not self._api.is_ready:
            self._show_fallback(result)
            return

        if question.get("question_type") == QUESTION_CREATE:
            summary = self._judge.requirement_summary(question)
            user_prompt = build_create_user_prompt(
                prompt_text=str(question.get("prompt_text") or ""),
                requirement=summary,
                student_answer=answer,
                judge_label=result.label,
            )
        else:
            hint_level = self._prompt_hint_level(result)
            user_prompt = build_chat_user_prompt(
                question_type=QUESTION_TYPE_LABELS.get(
                    question.get("question_type", ""), "古诗"
                ),
                judge_label=result.label,
                canonical=result.canonical,
                student_answer=answer,
                hint_level=hint_level,
            )

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        bubble = self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, "")
        self._stream_bubble = bubble
        self.statusBar().showMessage("小墨正在想怎么回你…")

        worker = StreamChatWorker(self._api, messages, self)
        worker.chunk_received.connect(self._on_stream_chunk)
        worker.finished_ok.connect(self._on_stream_finished)
        worker.failed.connect(self._on_stream_failed)
        worker.finished.connect(worker.deleteLater)
        self._stream_worker = worker
        worker.start()

    def _prompt_hint_level(self, result: JudgeResult) -> int:
        base = _HINT_LEVEL_BY_LABEL.get(result.label, 1)
        return max(0, min(4, base + max(0, self._attempt - 2)))

    # ------------------------------------------------------------ 自由聊天
    def _on_chat_send(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            return
        if self._stream_worker is not None:
            return
        self.input_edit.clear()
        self.chat_view.add_bubble(ChatBubble.ROLE_USER, text)
        self._chat_history.append({"role": "user", "content": text})

        if not self._api.is_ready:
            reply = local_chat_reply(text)
            self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, reply)
            self.statusBar().showMessage("离线模式：小墨只能陪你说话，判题和出题照常。")
            return

        bubble = self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, "")
        self._stream_bubble = bubble
        self._set_input_enabled(False)
        self.statusBar().showMessage("小墨正在想…")

        messages = build_chat_messages(self._chat_history)
        worker = StreamChatWorker(self._api, messages, self)
        worker.chunk_received.connect(self._on_stream_chunk)
        worker.finished_ok.connect(self._on_stream_finished)
        worker.failed.connect(self._on_stream_failed)
        worker.finished.connect(worker.deleteLater)
        self._stream_worker = worker
        worker.start()

    def _on_clear_chat(self) -> None:
        self._stop_streaming()
        self._chat_history.clear()
        self.chat_view.clear_messages()
        self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, _CHAT_WELCOME)
        self._set_input_enabled(True)
        self.statusBar().showMessage("对话清空啦，重新开始聊。")

    # ------------------------------------------------------------ 流式回调
    def _on_stream_chunk(self, chunk: str) -> None:
        if self._stream_bubble is None:
            return
        self.chat_view.append_chunk(self._stream_bubble, chunk)

    def _on_stream_finished(self) -> None:
        bubble = self._stream_bubble
        self._stream_bubble = None
        self._stream_worker = None
        text = bubble.text().strip() if bubble is not None else ""

        if self._mode == "chat":
            if text:
                self._chat_history.append({"role": "assistant", "content": text})
            elif bubble is not None:
                bubble.set_text("小墨刚才走神了，你再说一次好吗？")
            self._set_input_enabled(True)
            return

        if bubble is not None and not text:
            self._show_fallback(self._last_judge, into=bubble)
            return
        self._after_response()

    def _on_stream_failed(self, message: str) -> None:
        LOGGER.warning("话术生成失败，降级为本地模板：%s", message)
        bubble = self._stream_bubble
        self._stream_bubble = None
        self._stream_worker = None
        self._degraded = True
        self._refresh_api_badge()

        if self._mode == "chat":
            last_user = ""
            for entry in reversed(self._chat_history):
                if entry.get("role") == "user":
                    last_user = str(entry.get("content") or "")
                    break
            reply = local_chat_reply(last_user)
            if bubble is not None:
                bubble.set_text(reply)
            else:
                self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, reply)
            self._set_input_enabled(True)
            self.statusBar().showMessage(
                "模型连不上，先用小墨的本地话陪你聊（判题不受影响）。"
            )
            return

        if self._last_judge is not None:
            self._show_fallback(self._last_judge, into=bubble)
        self.statusBar().showMessage(
            "模型连接异常，已改用本地话术，这一回合照常继续。"
        )

    def _stop_streaming(self) -> None:
        if self._stream_worker is not None:
            try:
                self._stream_worker.cancel()
            except RuntimeError:
                pass
            self._stream_worker = None
        self._stream_bubble = None

    # ---------------------------------------------------------------- 兜底
    def _show_fallback(
        self, result: Optional[JudgeResult], into: Optional[ChatBubble] = None
    ) -> None:
        if result is None or self._question is None:
            text = "小墨在的，点「新回合」我们再来一题。"
        else:
            text = self._scheduler.offline_feedback(result, self._question)
        if into is None:
            self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, text)
        else:
            into.set_text(text)
        self._after_response()

    def _after_response(self) -> None:
        if self._awaiting_answer:
            self._set_input_enabled(True)
            self.statusBar().showMessage("可以再试一次，也可以点「提示」要个线索。")
        else:
            self._set_input_enabled(False)
            self.hint_button.setEnabled(False)
            self.statusBar().showMessage("答对啦！点「新回合」再来一题。")

    # ---------------------------------------------------------------- 提示
    def _on_hint(self) -> None:
        if self._mode == "chat":
            return
        if self._question is None:
            self.statusBar().showMessage("先点「新回合」开始一题吧。")
            return
        judge = self._last_judge
        if judge is None:
            judge = JudgeResult(
                label=LABEL_NEAR,
                canonical=self._question.get("canonical", ""),
                message_key="near.keyword",
            )
        text = self._scheduler.hint_for(self._question, judge)
        self.chat_view.add_bubble(ChatBubble.ROLE_ASSISTANT, text, hint=True)
        self._question["hint_level"] = int(self._question.get("hint_level", 0)) + 1
        if self._awaiting_answer:
            self._set_input_enabled(True)
        self.statusBar().showMessage("小墨给了一个提示。")

    # ---------------------------------------------------------------- 释义
    def _request_gloss(self, question: Dict) -> None:
        line_id = int(question.get("poem_line_id") or 0)
        if line_id <= 0 or line_id in self._gloss_requested:
            return
        self._gloss_requested.append(line_id)
        self._gloss_line_id = line_id

        worker = GlossWorker(
            self._api,
            question.get("canonical", ""),
            int(question.get("grade") or self._current_grade()),
            line_id,
            self,
        )
        worker.done.connect(self._on_gloss_done)
        worker.failed.connect(self._on_gloss_failed)
        worker.finished.connect(worker.deleteLater)
        self._gloss_worker = worker
        worker.start()

    def _on_gloss_done(self, text: str) -> None:
        self._gloss_worker = None
        question = self._question
        if (
            not question
            or int(question.get("poem_line_id") or 0) != self._gloss_line_id
            or question.get("question_type") != QUESTION_GUESS
        ):
            return
        question["gloss"] = text
        question["gloss_source"] = "cache"
        prompt = self._scheduler.guess_prompt(text)
        if int(question.get("hint_level") or 0) > 0 and question.get("hint"):
            prompt += f"\n（小提示：{question['hint']}）"
        question["prompt_text"] = prompt
        if self._question_bubble is not None:
            self._question_bubble.set_text(prompt)
        self.statusBar().showMessage("小墨把画面说清楚啦，猜猜是哪一句。")

    def _on_gloss_failed(self, message: str) -> None:
        self._gloss_worker = None
        LOGGER.info("释义生成失败，继续使用本地提示：%s", message)
        self._degraded = True
        self._refresh_api_badge()
        self.statusBar().showMessage("这次没拿到新释义，先用本地提示继续。")

    # ---------------------------------------------------------------- 教师
    def _on_open_custom_questions(self) -> None:
        dialog = CustomQuestionsDialog(self._db, self)
        dialog.questions_changed.connect(self._on_custom_questions_changed)
        dialog.exec()

    def _on_custom_questions_changed(self) -> None:
        total = self._db.count_custom_questions()
        self.statusBar().showMessage(
            f"自定义题目已更新，共 {total} 道；下一题就可能抽到。"
        )

    def _on_open_import_poems(self) -> None:
        dialog = ImportPoemsDialog(self._db, self)
        dialog.poems_imported.connect(self._on_poems_imported)
        dialog.exec()

    def _on_poems_imported(self, lines: int) -> None:
        self.statusBar().showMessage(
            f"诗词导入完成，新增 {lines} 句；点「新回合」就能用上。"
        )

    # ---------------------------------------------------------------- 配置
    def _on_open_settings(self) -> None:
        dialog = _SettingsDialog(
            self._cfg, self._manager, self._api, first_run=False, parent=self
        )
        dialog.config_saved.connect(self._on_config_saved)
        dialog.exec()

    def _on_config_saved(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        self._api.update_config(cfg)
        self._degraded = False
        self._refresh_api_badge()
        if self._api.is_ready:
            self.statusBar().showMessage("模型设置已更新，立即生效。")
        else:
            self.statusBar().showMessage("当前为离线模式，出题和判题照常可用。")

    def _on_grade_changed(self, _index: int) -> None:
        grade = self._current_grade()
        self.statusBar().showMessage(f"已切到 {grade} 年级，点「新回合」出对应难度的题。")
        if self._question is None and self._mode == "practice":
            self._on_new_round()

    def _on_practice_mode_changed(self, _index: int) -> None:
        label = self.practice_combo.currentText()
        self.statusBar().showMessage(f"出题方式：{label}。点「新回合」出下一题。")

    # ------------------------------------------------------------ 生命周期
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt 约定
        self._stop_streaming()
        if self._gloss_worker is not None:
            self._gloss_worker.wait(100)
        event.accept()
