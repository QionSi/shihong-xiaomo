"""后台线程：流式话术、释义生成、连接测试。

UI 绝不在主线程里等网络，所有网络动作都放进 QThread，
通过信号回传结果。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import QThread, Signal

from .api_client import ApiClient, ApiError, ApiResponseError, ProbeOutcome
from .config import AppConfig

#: 正在运行的线程集合。QThread 对象一旦被 Python 回收，
#: 线程还在跑就会崩溃，所以统一挂在这里直到 finished。
_ACTIVE_WORKERS: set = set()


def _track(worker: QThread) -> None:
    _ACTIVE_WORKERS.add(worker)
    worker.finished.connect(lambda: _ACTIVE_WORKERS.discard(worker))


class StreamChatWorker(QThread):
    """流式话术工作线程：收到一块就发一块。"""

    chunk_received = Signal(str)
    finished_ok = Signal()
    failed = Signal(str)

    def __init__(
        self,
        api_client: ApiClient,
        messages: List[Dict[str, str]],
        parent: Optional[object] = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._api = api_client
        self._messages = list(messages)
        self._cancelled = False
        _track(self)

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:  # noqa: D401 - QThread 约定
        received = False
        try:
            for chunk in self._api.chat_stream_messages(self._messages):
                if self._cancelled:
                    return
                if not chunk:
                    continue
                received = True
                self.chunk_received.emit(chunk)
        except ApiError as exc:
            if not self._cancelled:
                self.failed.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - 线程里绝不能让异常冒出去
            if not self._cancelled:
                self.failed.emit(f"未知错误：{type(exc).__name__}")
            return

        if self._cancelled:
            return
        if not received:
            self.failed.emit("服务没有返回内容")
            return
        self.finished_ok.emit()


class GlossWorker(QThread):
    """释义生成线程（题型 B 用，非流式）。"""

    done = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        api_client: ApiClient,
        poem_line: str,
        grade: int,
        poem_line_id: int,
        parent: Optional[object] = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._api = api_client
        self._poem_line = poem_line
        self._grade = grade
        self._poem_line_id = poem_line_id
        _track(self)

    def run(self) -> None:  # noqa: D401 - QThread 约定
        try:
            text = self._api.generate_gloss(
                self._poem_line, self._grade, poem_line_id=self._poem_line_id
            )
        except ApiError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"未知错误：{type(exc).__name__}")
            return
        if not text:
            self.failed.emit(ApiResponseError("释义生成结果为空").__str__())
            return
        self.done.emit(text)


class ConnectionTestWorker(QThread):
    """设置对话框里的"测试连接"，成功失败都用信号回传。"""

    result = Signal(bool, str)

    def __init__(
        self,
        api_client: ApiClient,
        cfg: AppConfig,
        parent: Optional[object] = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._api = api_client
        self._cfg = cfg
        _track(self)

    def run(self) -> None:  # noqa: D401 - QThread 约定
        try:
            ok, message = self._api.test_connection(self._cfg)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, f"连接失败：{type(exc).__name__}"
        self.result.emit(bool(ok), str(message))


class ModelListWorker(QThread):
    """拉取当前接口地址下可用的模型名。"""

    done = Signal(list)
    failed = Signal(str)

    def __init__(
        self,
        api_client: ApiClient,
        api_key: str,
        base_url: str,
        parent: Optional[object] = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._api = api_client
        self._key = api_key
        self._url = base_url
        _track(self)

    def run(self) -> None:  # noqa: D401 - QThread 约定
        try:
            models = self._api.list_models(api_key=self._key, base_url=self._url)
        except ApiError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"未知错误：{type(exc).__name__}")
            return
        self.done.emit(list(models))


class ProviderProbeWorker(QThread):
    """用密钥逐家试探，认出是哪家服务商。"""

    progress = Signal(str)
    done = Signal(object)

    def __init__(
        self,
        api_client: ApiClient,
        api_key: str,
        parent: Optional[object] = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._api = api_client
        self._key = api_key
        _track(self)

    def run(self) -> None:  # noqa: D401 - QThread 约定
        try:
            outcome = self._api.probe_providers(
                self._key, progress=self.progress.emit
            )
        except Exception as exc:  # noqa: BLE001
            outcome = ProbeOutcome(error=f"识别失败：{type(exc).__name__}")
        self.done.emit(outcome)
