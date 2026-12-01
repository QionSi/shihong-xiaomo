"""模型设置对话框（只选不填的设计）。

默认界面上**没有一个需要手动输入的地址或模型**，只有三步：

1. 选服务商（下拉，地址和模型自动填好）；
2. 粘贴密钥（并给出「去哪创建」的可点击链接）；
3. 点保存。

需要自己指定地址、换模型、调参数或让程序用密钥试探识别时，
才展开底部的「高级设置」。
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..api_client import ApiClient, ProbeOutcome
from ..config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_TOKENS_RANGE,
    TEMPERATURE_RANGE,
    TIMEOUT_RANGE,
    AppConfig,
    ConfigManager,
)
from ..providers import (
    AUTO,
    CUSTOM,
    all_presets,
    detect_order,
    key_hint,
    preset_by_key,
    preset_for_base_url,
    recommend_model,
)
from ..workers import ConnectionTestWorker, ModelListWorker, ProviderProbeWorker

_COLLAPSED_HEIGHT = 640
_EXPANDED_HEIGHT = 880


class SettingsDialog(QDialog):
    """配置「用哪个模型来说话」以及回复风格。"""

    config_saved = Signal(object)  # AppConfig

    def __init__(
        self,
        cfg: AppConfig,
        manager: ConfigManager,
        api_client: Optional[ApiClient] = None,
        *,
        first_run: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._manager = manager
        self._api = api_client
        self._cfg = cfg
        self._first_run = first_run
        self._syncing = False
        self._max_height = _EXPANDED_HEIGHT
        self._test_worker: Optional[ConnectionTestWorker] = None
        self._probe_worker: Optional[ProviderProbeWorker] = None
        self._model_worker: Optional[ModelListWorker] = None

        self.setWindowTitle("模型设置 — 诗童小墨")
        self.setModal(True)
        self.setMinimumWidth(680)
        self._build_ui(cfg)
        self._restore_selection(cfg)
        self._refresh_status_line()
        self._fit_to_screen()

    # ------------------------------------------------------------------ UI
    def _build_ui(self, cfg: AppConfig) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 14)
        outer.setSpacing(9)

        title = QLabel("模型设置", self)
        title.setStyleSheet("font-size: 18px; font-weight: 600; color: #2F6B4B;")
        outer.addWidget(title)

        intro = QLabel(
            "三步搞定：选服务商 → 粘贴密钥 → 点保存。"
            "地址和模型都会自动填好，不用自己敲。",
            self,
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#7C7264;")
        outer.addWidget(intro)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(240)
        scroll.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 2, 8, 2)
        body_layout.setSpacing(10)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self._scroll = scroll

        # ------------------------------------------------------- ① 选服务商
        body_layout.addWidget(self._step_title("① 选服务商"))

        self._provider_combo = QComboBox(body)
        self._provider_combo.addItem("我的服务商不在这里（自定义）", CUSTOM)
        for preset in all_presets():
            self._provider_combo.addItem(preset.name, preset.key)
            index = self._provider_combo.count() - 1
            if preset.note:
                self._provider_combo.setItemData(
                    index, preset.note, Qt.ItemDataRole.ToolTipRole
                )
        self._provider_combo.addItem("我不知道是哪家（高级里可自动识别）", AUTO)
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        body_layout.addWidget(self._provider_combo)

        self._provider_note = QLabel("", body)
        self._provider_note.setObjectName("providerNote")
        self._provider_note.setWordWrap(True)
        body_layout.addWidget(self._provider_note)

        self._url_preview = QLabel("", body)
        self._url_preview.setObjectName("fieldHint")
        self._url_preview.setWordWrap(True)
        body_layout.addWidget(self._url_preview)

        # --------------------------------------------------------- ② 密钥
        body_layout.addWidget(self._step_title("② 粘贴密钥"))

        key_row = QWidget(body)
        key_layout = QHBoxLayout(key_row)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(6)
        self._key_edit = QLineEdit(cfg.api_key, key_row)
        self._key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_edit.setPlaceholderText("在这里粘贴密钥（Ctrl+V）")
        self._key_edit.setClearButtonEnabled(True)
        self._toggle_key_button = QToolButton(key_row)
        self._toggle_key_button.setText("显示")
        self._toggle_key_button.setCheckable(True)
        self._toggle_key_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_key_button.toggled.connect(self._on_toggle_key_visibility)
        key_layout.addWidget(self._key_edit, 1)
        key_layout.addWidget(self._toggle_key_button, 0)
        body_layout.addWidget(key_row)

        self._key_help = QLabel("", body)
        self._key_help.setObjectName("fieldHint")
        self._key_help.setWordWrap(True)
        self._key_help.setTextFormat(Qt.TextFormat.RichText)
        self._key_help.setOpenExternalLinks(True)
        body_layout.addWidget(self._key_help)

        # -------------------------------------------------------- 使用模型
        model_row = QWidget(body)
        model_layout = QHBoxLayout(model_row)
        model_layout.setContentsMargins(0, 4, 0, 0)
        model_layout.setSpacing(8)
        model_label = QLabel("使用模型", model_row)
        model_label.setObjectName("formLabel")
        self._model_combo = QComboBox(model_row)
        self._model_combo.setMinimumWidth(240)
        self._model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._model_combo.setToolTip("默认就是这家推荐的模型；想换可以从下拉里选。")
        if cfg.model:
            self._model_combo.addItem(cfg.model)
            self._model_combo.setCurrentText(cfg.model)
        model_layout.addWidget(model_label, 0)
        model_layout.addWidget(self._model_combo, 1)
        body_layout.addWidget(model_row)

        model_hint = QLabel("一般不用改；下拉里都是这家能用的模型。", body)
        model_hint.setObjectName("fieldHint")
        model_hint.setWordWrap(True)
        body_layout.addWidget(model_hint)

        # ------------------------------------------------------- ③ 保存
        body_layout.addWidget(self._step_title("③ 点「保存」开始玩"))
        finish_hint = QLabel(
            "不确定能不能用？先点左下角「测试连接」，通过再保存。",
            body,
        )
        finish_hint.setObjectName("fieldHint")
        finish_hint.setWordWrap(True)
        body_layout.addWidget(finish_hint)

        # ---------------------------------------------------- 高级设置
        self._advanced_toggle = QToolButton(body)
        self._advanced_toggle.setObjectName("advancedToggle")
        self._advanced_toggle.setText("高级设置：自己填地址 / 换模型 / 调参数")
        self._advanced_toggle.setCheckable(True)
        self._advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self._advanced_toggle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self._advanced_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._advanced_toggle.clicked.connect(self._on_toggle_advanced)
        body_layout.addWidget(self._advanced_toggle)

        self._advanced = QWidget(body)
        advanced_layout = QVBoxLayout(self._advanced)
        advanced_layout.setContentsMargins(0, 2, 0, 0)
        advanced_layout.setSpacing(8)
        self._advanced.setVisible(False)

        self._url_edit = QLineEdit(cfg.base_url, self._advanced)
        self._url_edit.setPlaceholderText("https://你的服务地址")
        self._url_edit.setClearButtonEnabled(True)
        self._url_edit.textChanged.connect(self._on_url_changed)
        self._add_labeled(
            advanced_layout,
            "接口地址",
            "Base URL",
            self._url_edit,
            "选服务商后自动填；用中转服务就照它给的地址抄。",
        )

        fetch_row = QWidget(self._advanced)
        fetch_layout = QHBoxLayout(fetch_row)
        fetch_layout.setContentsMargins(0, 0, 0, 0)
        fetch_layout.setSpacing(8)
        self._list_button = QPushButton("获取模型列表", fetch_row)
        self._list_button.setToolTip("问一下这个地址到底提供哪些模型")
        self._list_button.clicked.connect(self._on_fetch_models)
        self._probe_button = QPushButton("用密钥自动识别服务商", fetch_row)
        self._probe_button.setToolTip("拿密钥挨家试一次，认出后自动填好地址和模型")
        self._probe_button.clicked.connect(self._on_probe_clicked)
        fetch_layout.addWidget(self._list_button)
        fetch_layout.addWidget(self._probe_button)
        fetch_layout.addStretch(1)
        advanced_layout.addWidget(fetch_row)

        probe_hint = QLabel(
            "「自动识别」会把密钥依次发给内置的几家服务商各试一次，"
            "点之前会让你确认。不想这样就用上面的下拉直接选。",
            self._advanced,
        )
        probe_hint.setObjectName("fieldHint")
        probe_hint.setWordWrap(True)
        advanced_layout.addWidget(probe_hint)

        optional_box = QFrame(self._advanced)
        optional_box.setObjectName("optionalBox")
        grid = QGridLayout(optional_box)
        grid.setContentsMargins(14, 10, 14, 12)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)

        self._temperature_spin = QDoubleSpinBox(optional_box)
        self._temperature_spin.setRange(*TEMPERATURE_RANGE)
        self._temperature_spin.setDecimals(2)
        self._temperature_spin.setSingleStep(0.05)
        self._temperature_spin.setValue(cfg.temperature or DEFAULT_TEMPERATURE)
        self._temperature_spin.setToolTip("越大说话越活泼，越小越稳；0.7 适合小学生。")

        self._max_tokens_spin = QSpinBox(optional_box)
        self._max_tokens_spin.setRange(*MAX_TOKENS_RANGE)
        self._max_tokens_spin.setSingleStep(8)
        self._max_tokens_spin.setValue(cfg.max_tokens or DEFAULT_MAX_TOKENS)
        self._max_tokens_spin.setToolTip("一次最多回多少内容。小墨只说一两句话，120 够用。")

        self._timeout_spin = QDoubleSpinBox(optional_box)
        self._timeout_spin.setRange(*TIMEOUT_RANGE)
        self._timeout_spin.setDecimals(1)
        self._timeout_spin.setSingleStep(0.5)
        self._timeout_spin.setValue(cfg.timeout_seconds or DEFAULT_TIMEOUT_SECONDS)
        self._timeout_spin.setToolTip("等多久还没回应就算超时；网络慢可以调到 8 秒。")

        grid.addWidget(self._pair_label("随机程度", "Temperature"), 0, 0)
        grid.addWidget(self._pair_label("最长回复", "Max Tokens"), 0, 1)
        grid.addWidget(self._pair_label("等待上限", "Timeout"), 0, 2)
        grid.addWidget(self._temperature_spin, 1, 0)
        grid.addWidget(self._max_tokens_spin, 1, 1)
        grid.addWidget(self._timeout_spin, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)

        self._stream_check = QCheckBox("像打字一样，一个字一个字显示", optional_box)
        self._stream_check.setChecked(bool(cfg.stream))
        self._stream_check.setToolTip("勾上后小墨的话会逐字出现，等待感更小。")
        grid.addWidget(self._stream_check, 2, 0, 1, 3)

        advanced_layout.addWidget(optional_box)
        body_layout.addWidget(self._advanced)
        body_layout.addStretch(1)

        # ---------------------------------------------------------- 隐私提示
        privacy = QLabel(
            "密钥只保存在本机 config.json，不会上传；请勿分享这个文件。",
            self,
        )
        privacy.setObjectName("privacyNote")
        privacy.setWordWrap(True)
        outer.addWidget(privacy)

        # ------------------------------------------------------------ 状态行
        self._status_label = QLabel("", self)
        self._status_label.setWordWrap(True)
        self._status_label.setMinimumHeight(34)
        self._status_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._status_label.setStyleSheet("color:#7C7264;")
        outer.addWidget(self._status_label)

        line = QFrame(self)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color:#EDE3D3;")
        outer.addWidget(line)

        # -------------------------------------------------------------- 按钮
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self._test_button = QPushButton("测试连接", self)
        self._test_button.setToolTip("用上面选好的服务商和密钥发一次最小请求")
        self._test_button.clicked.connect(self._on_test_connection)
        self._clear_button = QPushButton("清除配置", self)
        self._clear_button.setObjectName("dangerButton")
        self._clear_button.setToolTip("清空密钥等设置，回到纯离线模式")
        self._clear_button.clicked.connect(self._on_clear_config)
        buttons.addWidget(self._test_button)
        buttons.addWidget(self._clear_button)
        buttons.addStretch(1)

        if self._first_run:
            self._skip_button = QPushButton("跳过，进入离线模式", self)
            self._skip_button.setToolTip("不填也能玩：出题、判题、计分都在本机完成")
            self._skip_button.clicked.connect(self._on_skip)
            buttons.addWidget(self._skip_button)

        self._cancel_button = QPushButton("取消", self)
        self._cancel_button.clicked.connect(self.reject)
        self._save_button = QPushButton("保存", self)
        self._save_button.setObjectName("primaryButton")
        self._save_button.setDefault(True)
        self._save_button.clicked.connect(self._on_save)
        buttons.addWidget(self._cancel_button)
        buttons.addWidget(self._save_button)

        outer.addLayout(buttons)

    # -------------------------------------------------------------- 小组件
    def _step_title(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setObjectName("stepTitle")
        return label

    def _pair_label(self, title: str, english: str) -> QLabel:
        label = QLabel(
            f'<span style="font-size:13px;color:#4A4439">{title}</span>'
            f'&nbsp;<span style="font-size:11px;color:#A79E90">{english}</span>',
            self,
        )
        label.setTextFormat(Qt.TextFormat.RichText)
        return label

    def _add_labeled(
        self,
        layout: QVBoxLayout,
        title: str,
        english: str,
        widget: QWidget,
        hint: str,
    ) -> None:
        block = QWidget(self)
        inner = QVBoxLayout(block)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(4)
        inner.addWidget(self._pair_label(title, english))
        inner.addWidget(widget)
        hint_label = QLabel(hint, block)
        hint_label.setObjectName("fieldHint")
        hint_label.setWordWrap(True)
        inner.addWidget(hint_label)
        layout.addWidget(block)

    def _fit_to_screen(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(720, _COLLAPSED_HEIGHT)
            return
        available = screen.availableGeometry()
        width = min(740, max(680, available.width() - 120))
        self._max_height = min(_EXPANDED_HEIGHT, max(560, available.height() - 80))
        collapsed = min(_COLLAPSED_HEIGHT, self._max_height)
        height = self._max_height if self._advanced.isVisible() else collapsed
        self.setMinimumSize(640, 460)
        self.resize(width, height)

    # ------------------------------------------------------------ 服务商联动
    def _restore_selection(self, cfg: AppConfig) -> None:
        if cfg.base_url:
            preset = preset_for_base_url(cfg.base_url)
            self._select_provider_item(preset.key if preset else CUSTOM)
        else:
            self._select_provider_item(all_presets()[0].key)
        self._sync_provider_visuals()
        if self._current_preset() is None and cfg.base_url:
            # 自定义地址：直接把高级设置摊开，省得用户找不到输入框
            self._set_advanced_visible(True)

    def _select_provider_item(self, key: str) -> None:
        index = self._provider_combo.findData(key)
        if index < 0:
            return
        previous = self._syncing
        self._syncing = True
        self._provider_combo.setCurrentIndex(index)
        self._syncing = previous

    def _current_preset(self):
        data = self._provider_combo.currentData()
        return preset_by_key(data) if isinstance(data, str) else None

    def _sync_provider_visuals(self) -> None:
        """按当前服务商刷新说明文字、密钥链接与模型候选。"""

        preset = self._current_preset()
        data = self._provider_combo.currentData()

        if preset is not None:
            self._provider_note.setText(preset.note or "地址和模型已自动填好")
            self._url_preview.setText(f"接口地址已自动填好：{preset.base_url}")
            self._key_help.setText(self._key_help_text(preset))
            previous = self._syncing
            self._syncing = True
            self._url_edit.setText(preset.base_url)
            self._fill_models([preset.model, *preset.alt_models], preset.model)
            self._model_combo.setEditable(False)
            self._syncing = previous
            return

        if data == AUTO:
            self._provider_note.setText(
                "先展开下面的「高级设置」，点「用密钥自动识别服务商」。"
            )
            self._url_preview.setText("接口地址：尚未确定")
            self._key_help.setText(
                "在服务商后台创建密钥后粘贴到这里；不确定是哪家时用自动识别。"
            )
        else:  # CUSTOM
            self._provider_note.setText(
                "自定义：请在「高级设置」里填接口地址，并选一个模型。"
            )
            self._url_preview.setText("接口地址：请展开「高级设置」填写")
            self._key_help.setText("在服务商后台创建密钥后粘贴到这里。")
        self._model_combo.setEditable(True)
        self._model_combo.lineEdit().setPlaceholderText("模型代号，如 deepseek-chat")

    def _key_help_text(self, preset) -> str:
        parts = []
        if preset.key_hint:
            parts.append(preset.key_hint)
        if preset.key_url:
            short = preset.key_url.split("//")[-1]
            parts.append(
                f'<a href="{preset.key_url}">去 {short} 创建密钥 ↗</a>'
            )
        return "<br/>".join(parts) if parts else "在服务商后台创建密钥后粘贴到这里。"

    def _fill_models(self, models: List[str], current: str = "") -> None:
        unique: List[str] = []
        for model in models:
            if model and model not in unique:
                unique.append(model)
        self._model_combo.clear()
        if unique:
            self._model_combo.addItems(unique)
        if current:
            self._model_combo.setCurrentText(current)
        elif unique:
            self._model_combo.setCurrentIndex(0)

    def _on_provider_changed(self, _index: int) -> None:
        if self._syncing:
            return
        self._sync_provider_visuals()
        data = self._provider_combo.currentData()
        if data == CUSTOM:
            self._set_advanced_visible(True)
        self._refresh_status_line()

    def _on_url_changed(self, text: str) -> None:
        if self._syncing:
            return
        stripped = text.strip()
        if not stripped:
            return
        preset = preset_for_base_url(stripped)
        if preset is None:
            return
        if self._provider_combo.currentData() != preset.key:
            self._select_provider_item(preset.key)
            previous = self._syncing
            self._syncing = True
            self._fill_models([preset.model, *preset.alt_models], preset.model)
            self._syncing = previous
            self._sync_provider_visuals()

    # ---------------------------------------------------------- 高级设置开关
    def _on_toggle_advanced(self, checked: bool) -> None:
        self._set_advanced_visible(checked)

    def _set_advanced_visible(self, visible: bool) -> None:
        self._advanced_toggle.setChecked(visible)
        self._advanced_toggle.setArrowType(
            Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow
        )
        self._advanced.setVisible(visible)
        target = self._max_height if visible else min(_COLLAPSED_HEIGHT, self._max_height)
        self.resize(self.width(), target)
        if visible:
            # 只保证开关本身在视野里，别把「① 选服务商」滚没了
            QTimer.singleShot(
                0, lambda: self._scroll.ensureWidgetVisible(self._advanced_toggle)
            )

    def _expand_advanced(self) -> None:
        if not self._advanced.isVisible():
            self._set_advanced_visible(True)

    # ---------------------------------------------------------- 自动识别
    def _on_probe_clicked(self) -> None:
        key = self._key_edit.text().strip()
        if not key:
            self._set_status("先把密钥粘贴进来，再点自动识别。", level="error")
            return
        if self._api is None:
            self._set_status("组件不完整，暂时无法识别。", level="error")
            return

        hint = key_hint(key)
        if hint:
            self._set_status(hint, level="info")

        names = "、".join(preset.name for preset in detect_order(key))
        box = QMessageBox(self)
        box.setWindowTitle("用密钥自动识别服务商")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            "识别会把这串密钥依次发送给下面这些服务商，各做一次只读查询：\n\n"
            f"{names}\n\n"
            "认出后会自动填好接口地址和模型。是否继续？"
        )
        yes_button = box.addButton("继续识别", QMessageBox.ButtonRole.AcceptRole)
        no_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no_button)
        box.exec()
        if box.clickedButton() is not yes_button:
            return

        self._set_busy(True)
        self._set_status("正在识别，可能会花几十秒……", level="info")
        worker = ProviderProbeWorker(self._api, key, self)
        worker.progress.connect(self._on_probe_progress)
        worker.done.connect(self._on_probe_done)
        worker.finished.connect(worker.deleteLater)
        self._probe_worker = worker
        worker.start()

    def _on_probe_progress(self, provider_name: str) -> None:
        self._set_status(f"正在尝试：{provider_name}…", level="info")

    def _on_probe_done(self, outcome: object) -> None:
        self._probe_worker = None
        self._set_busy(False)
        if not isinstance(outcome, ProbeOutcome):
            self._set_status("识别没有返回结果，请手动选择服务商。", level="error")
            return
        if outcome.ok and outcome.preset is not None:
            previous = self._syncing
            self._syncing = True
            self._select_provider_item(outcome.preset.key)
            self._sync_provider_visuals()  # 先按预设铺好说明与地址
            self._fill_models(outcome.models, outcome.model)  # 再用探测结果覆盖
            self._syncing = previous
            self._set_status(
                f"认出来了：{outcome.preset.name}，模型「{outcome.model}」可用。"
                "点「保存」即可。",
                level="ok",
            )
            return
        self._set_status(
            f"{outcome.error} 可以在「① 选服务商」里挑一个接近的。", level="error"
        )

    # -------------------------------------------------------- 获取模型列表
    def _on_fetch_models(self) -> None:
        key = self._key_edit.text().strip()
        url = self._url_edit.text().strip()
        if not key:
            self._set_status("请先粘贴密钥，才能问服务商有哪些模型。", level="error")
            return
        if not url:
            self._set_status("请先选服务商（或在高级设置里填接口地址）。", level="error")
            return
        if self._api is None:
            self._set_status("组件不完整，暂时无法获取模型列表。", level="error")
            return

        self._set_busy(True)
        self._set_status("正在获取模型列表……", level="info")
        worker = ModelListWorker(self._api, key, url, self)
        worker.done.connect(self._on_models_loaded)
        worker.failed.connect(self._on_models_failed)
        worker.finished.connect(worker.deleteLater)
        self._model_worker = worker
        worker.start()

    def _on_models_loaded(self, models: object) -> None:
        self._model_worker = None
        self._set_busy(False)
        model_ids = [str(item) for item in (models or [])]
        if not model_ids:
            self._set_status("服务没有返回模型，手动填一个吧。", level="error")
            return
        preset = preset_for_base_url(self._url_edit.text())
        suggested = recommend_model(preset, model_ids)
        previous = self._syncing
        self._syncing = True
        self._fill_models(model_ids, suggested)
        self._model_combo.setEditable(False)
        self._syncing = previous
        self._set_status(
            f"拿到 {len(model_ids)} 个模型，默认选了「{suggested}」，可以在上面换。",
            level="ok",
        )

    def _on_models_failed(self, message: str) -> None:
        self._model_worker = None
        self._set_busy(False)
        self._set_status(f"没拿到模型列表：{message}", level="error")

    def _set_busy(self, busy: bool) -> None:
        for button in (
            self._test_button,
            self._probe_button,
            self._list_button,
            self._save_button,
        ):
            button.setEnabled(not busy)

    # ---------------------------------------------------------------- 交互
    def _on_toggle_key_visibility(self, checked: bool) -> None:
        self._key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self._toggle_key_button.setText("隐藏" if checked else "显示")

    def _collect(self) -> AppConfig:
        return AppConfig(
            api_key=self._key_edit.text().strip(),
            base_url=self._url_edit.text().strip(),
            model=self._model_combo.currentText().strip(),
            temperature=self._temperature_spin.value(),
            max_tokens=self._max_tokens_spin.value(),
            timeout_seconds=self._timeout_spin.value(),
            stream=self._stream_check.isChecked(),
            offline_mode=False,
        )

    def _set_status(self, message: str, *, level: str = "info") -> None:
        colors = {"info": "#7C7264", "ok": "#2F6B4B", "error": "#B4423A"}
        self._status_label.setStyleSheet(f"color:{colors.get(level, '#7C7264')};")
        self._status_label.setText(message)

    def _refresh_status_line(self) -> None:
        cfg = self._collect()
        if cfg.is_complete:
            provider = self._current_preset()
            name = provider.name if provider else "自定义服务"
            self._set_status(
                f"已选：{name} · 模型 {cfg.model}。粘贴密钥后点「保存」即可。",
                level="info",
            )
            return
        missing = []
        if not cfg.api_key:
            missing.append("密钥")
        if not cfg.model:
            missing.append("模型")
        if not cfg.base_url:
            missing.append("接口地址")
        self._set_status(
            "还缺：" + "、".join(missing) + "。不填也能玩，点「跳过，进入离线模式」。",
            level="info",
        )

    # ---------------------------------------------------------------- 动作
    def _on_test_connection(self) -> None:
        cfg = self._collect()
        if not cfg.is_complete:
            self._set_status(
                "请先把服务商、密钥、模型选好，再测试连接。", level="error"
            )
            return
        if self._api is None:
            self._set_status("组件不完整，暂时无法测试连接。", level="error")
            return

        self._set_busy(True)
        self._set_status("正在测试连接，请稍等几秒…", level="info")
        worker = ConnectionTestWorker(self._api, cfg, self)
        worker.result.connect(self._on_test_finished)
        worker.finished.connect(worker.deleteLater)
        self._test_worker = worker
        worker.start()

    def _on_test_finished(self, ok: bool, message: str) -> None:
        self._test_worker = None
        self._set_busy(False)
        self._set_status(message, level="ok" if ok else "error")

    def _on_save(self) -> None:
        cfg = self._collect()
        saved = self._manager.save(cfg)
        self._apply_saved(saved)
        if saved.is_complete and not saved.offline_mode:
            self._set_status("已保存，立即生效。", level="ok")
        else:
            self._set_status(
                "已保存。信息不全，当前用离线模式，出题判题照常。", level="info"
            )
        self.accept()

    def _on_clear_config(self) -> None:
        previous = self._syncing
        self._syncing = True
        self._key_edit.clear()
        self._url_edit.clear()
        self._model_combo.clear()
        self._select_provider_item(all_presets()[0].key)
        self._syncing = previous
        self._sync_provider_visuals()
        saved = self._manager.clear_api()
        self._apply_saved(saved)
        self._set_status("已清空密钥等信息，现在是离线模式。", level="info")

    def _on_skip(self) -> None:
        cfg = self._collect()
        cfg.offline_mode = True
        saved = self._manager.save(cfg)
        self._apply_saved(saved)
        self.accept()

    def _apply_saved(self, saved: AppConfig) -> None:
        self._cfg = saved
        if self._api is not None:
            self._api.update_config(saved)
        self.config_saved.emit(saved)

    # -------------------------------------------------------------- 生命周期
    def saved_config(self) -> AppConfig:
        return self._cfg
