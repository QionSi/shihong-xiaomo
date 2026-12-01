"""本地配置管理。

配置文件默认位于 ``~/.shihong_xiaomo/config.json``，数据库位于同目录的
``app.db``。可以通过环境变量 ``SHIHONG_DATA_DIR``（或
``SHIHONG_XIAOMO_HOME``）把运行目录指向别处，方便做便携版与自动化测试。

设计约定：

* 源码中不含任何真实 API Key，也不会把 Key 写进日志；
* 读取失败 / 文件损坏时不抛异常，退回默认配置并进入离线模式；
* Key、Base URL、模型名任一为空即视为"未配置"。
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

APP_DIR_NAME = ".shihong_xiaomo"
CONFIG_FILE_NAME = "config.json"
DB_FILE_NAME = "app.db"
LOG_FILE_NAME = "app.log"

ENV_DATA_DIR = "SHIHONG_DATA_DIR"
ENV_HOME_DIR = "SHIHONG_XIAOMO_HOME"

DEFAULT_TEMPERATURE = 0.7
DEFAULT_MAX_TOKENS = 120
DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_STREAM = True

TEMPERATURE_RANGE = (0.0, 1.5)
MAX_TOKENS_RANGE = (32, 500)
TIMEOUT_RANGE = (1.0, 30.0)

#: 连接测试固定使用 5 秒超时（见项目书 4.2）。
TEST_TIMEOUT_SECONDS = 5.0


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(low, min(high, number))


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "on", "y"}:
            return True
        if text in {"0", "false", "no", "off", "n", ""}:
            return False
    return default


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def default_base_dir() -> Path:
    """返回运行数据目录（配置 / 数据库 / 日志都放在一起）。"""

    override = os.environ.get(ENV_DATA_DIR) or os.environ.get(ENV_HOME_DIR)
    if override:
        return Path(override).expanduser()
    return Path.home() / APP_DIR_NAME


def mask_secret(secret: str, *, keep: int = 2) -> str:
    """把密钥打码后再展示，界面与日志只允许出现打码后的形式。"""

    text = (secret or "").strip()
    if not text:
        return "未配置"
    if len(text) <= keep * 2:
        return "*" * len(text)
    return f"{text[:keep]}{'*' * 6}{text[-keep:]}"


@dataclass
class AppConfig:
    """应用配置，字段与项目书 4.1 一一对应。"""

    api_key: str = ""
    base_url: str = ""
    model: str = ""
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = DEFAULT_MAX_TOKENS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    stream: bool = DEFAULT_STREAM
    offline_mode: bool = False

    def __post_init__(self) -> None:
        self.api_key = _as_text(self.api_key)
        self.base_url = _as_text(self.base_url)
        self.model = _as_text(self.model)
        self.temperature = _clamp_float(
            self.temperature, *TEMPERATURE_RANGE, DEFAULT_TEMPERATURE
        )
        self.max_tokens = _clamp_int(
            self.max_tokens, *MAX_TOKENS_RANGE, DEFAULT_MAX_TOKENS
        )
        self.timeout_seconds = _clamp_float(
            self.timeout_seconds, *TIMEOUT_RANGE, DEFAULT_TIMEOUT_SECONDS
        )
        self.stream = bool(self.stream)
        self.offline_mode = bool(self.offline_mode)
        if not self.is_complete:
            self.offline_mode = True

    @property
    def is_complete(self) -> bool:
        """API Key、Base URL、模型名三者都不为空才算配置完整。"""

        return bool(self.api_key and self.base_url and self.model)

    @property
    def masked_key(self) -> str:
        return mask_secret(self.api_key)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "AppConfig":
        if not isinstance(data, Mapping):
            return cls()
        return cls(
            api_key=_as_text(data.get("api_key")),
            base_url=_as_text(data.get("base_url")),
            model=_as_text(data.get("model")),
            temperature=_clamp_float(
                data.get("temperature"), *TEMPERATURE_RANGE, DEFAULT_TEMPERATURE
            ),
            max_tokens=_clamp_int(
                data.get("max_tokens"), *MAX_TOKENS_RANGE, DEFAULT_MAX_TOKENS
            ),
            timeout_seconds=_clamp_float(
                data.get("timeout_seconds"), *TIMEOUT_RANGE, DEFAULT_TIMEOUT_SECONDS
            ),
            stream=_as_bool(data.get("stream"), DEFAULT_STREAM),
            offline_mode=_as_bool(data.get("offline_mode"), False),
        )


class ConfigManager:
    """读写 ``config.json`` 的唯一入口。"""

    def __init__(self, base_dir: Optional[Path | str] = None) -> None:
        self._base_dir = Path(base_dir).expanduser() if base_dir else default_base_dir()
        self._base_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ 路径
    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    def config_path(self) -> Path:
        return self._base_dir / CONFIG_FILE_NAME

    @property
    def db_path(self) -> Path:
        return self._base_dir / DB_FILE_NAME

    @property
    def log_path(self) -> Path:
        return self._base_dir / LOG_FILE_NAME

    def exists(self) -> bool:
        return self.config_path.exists()

    # ------------------------------------------------------------------ 读写
    def load(self) -> AppConfig:
        """读取配置；文件缺失或损坏时返回默认（离线）配置。"""

        try:
            # utf-8-sig 兼容记事本等工具写出的 BOM。
            raw = self.config_path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return AppConfig()
        except OSError:
            return AppConfig()
        if not raw.strip():
            return AppConfig()
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return AppConfig()
        return AppConfig.from_dict(data)

    def save(self, cfg: AppConfig) -> AppConfig:
        """保存配置并返回规范化后的副本（含 offline_mode 修正）。"""

        normalized = AppConfig.from_dict(cfg.to_dict())
        if not normalized.is_complete:
            normalized.offline_mode = True
        payload = json.dumps(normalized.to_dict(), ensure_ascii=False, indent=2)
        self._base_dir.mkdir(parents=True, exist_ok=True)
        # 先写临时文件再替换，避免半截文件。
        fd, tmp_name = tempfile.mkstemp(
            prefix="config-", suffix=".json", dir=str(self._base_dir)
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, self.config_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        return normalized

    # ------------------------------------------------------------------ 语义
    def is_api_ready(self, cfg: AppConfig) -> bool:
        """配置完整且未被用户跳过，才算 API 可用。"""

        return bool(cfg.is_complete and not cfg.offline_mode)

    def clear_api(self) -> AppConfig:
        """清空 API 相关字段并保存，回到离线模式。"""

        cfg = self.load()
        cfg.api_key = ""
        cfg.base_url = ""
        cfg.model = ""
        cfg.offline_mode = True
        return self.save(cfg)

    def set_offline(self, cfg: AppConfig) -> AppConfig:
        """用户选择"跳过，进入离线模式"时调用，保留已填写的字段。"""

        cfg.offline_mode = True
        return self.save(cfg)
