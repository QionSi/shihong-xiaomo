"""OpenAI 兼容 API 客户端。

只做两件事：话术生成（流式）与释义生成（带缓存）。
判题绝不依赖这里，所以 API 不可用时应用仍能完整运行。

安全约定：任何异常信息在向上抛之前都会把 api_key 替换成 ``***``，
日志和界面永远不会看到完整密钥。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .config import TEST_TIMEOUT_SECONDS, AppConfig
from .db import Database
from .prompts import SYSTEM_PROMPT, build_gloss_prompt
from .providers import ProviderPreset, detect_order, recommend_model

try:  # openai 是可选依赖：缺失时自动进入离线模式
    import openai
    from openai import OpenAI

    _OPENAI_AVAILABLE = True
except Exception:  # pragma: no cover - 仅在依赖缺失时触发
    openai = None  # type: ignore[assignment]
    OpenAI = None  # type: ignore[assignment]
    _OPENAI_AVAILABLE = False

#: 释义文本长度上限，防止模型话太多撑破气泡。
MAX_GLOSS_CHARS = 80
_QUOTE_STRIP_RE = re.compile(r"^[\s\"'“”‘’「」『』:：]+|[\s\"'“”‘’「」『』]+$")

#: 「获取模型列表」和「识别服务商」的超时，比日常对话宽松一些。
MODEL_LIST_TIMEOUT = 8.0
PROBE_TIMEOUT = 4.0


class ApiError(RuntimeError):
    """API 调用失败的统一异常，``kind`` 供 UI 决定降级策略。"""

    kind = "error"

    def __init__(self, message: str, *, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ApiConfigError(ApiError):
    kind = "config"


class ApiAuthError(ApiError):
    kind = "auth"


class ApiRateLimitError(ApiError):
    kind = "rate_limit"


class ApiTimeoutError(ApiError):
    kind = "timeout"


class ApiConnectionError(ApiError):
    kind = "connection"


class ApiResponseError(ApiError):
    kind = "response"


#: openai 异常类名 -> (自定义异常, 中文摘要)。顺序重要：子类先于父类。
_ERROR_MAP: Tuple[Tuple[str, type, str], ...] = (
    ("AuthenticationError", ApiAuthError, "密钥无效或已过期（401）"),
    ("PermissionDeniedError", ApiAuthError, "这个密钥不能使用该模型（403）"),
    ("RateLimitError", ApiRateLimitError, "请求太频繁或额度用完了（429）"),
    ("APITimeoutError", ApiTimeoutError, "等待超时"),
    ("APIConnectionError", ApiConnectionError, "连不上接口地址"),
    ("NotFoundError", ApiResponseError, "模型名称或接口地址不存在（404）"),
    ("BadRequestError", ApiResponseError, "服务端不接受这次请求（400）"),
    ("UnprocessableEntityError", ApiResponseError, "请求内容无法处理（422）"),
    ("APIStatusError", ApiResponseError, "服务返回了错误状态"),
)


def _to_api_error(exc: BaseException, *, secret: str = "") -> ApiError:
    """把底层异常翻译成带中文摘要的 :class:`ApiError`。"""

    if isinstance(exc, ApiError):
        return exc

    detail = _sanitize(str(exc).strip(), secret)
    if len(detail) > 200:
        detail = detail[:200] + "…"

    for name, error_cls, summary in _ERROR_MAP:
        target = getattr(openai, name, None) if openai is not None else None
        if target is not None and isinstance(exc, target):
            status = getattr(exc, "status_code", None)
            message = f"{summary}：{detail}" if detail else summary
            return error_cls(_sanitize(message, secret), status_code=status)

    base = f"{type(exc).__name__}：{detail}" if detail else type(exc).__name__
    return ApiError(_sanitize(f"调用失败（{base}）", secret))


def _sanitize(text: str, secret: str = "") -> str:
    """抹掉文本里可能出现的密钥。"""

    value = text or ""
    if secret:
        value = value.replace(secret, "***")
    return value


def _clean_gloss(text: str) -> str:
    cleaned = _QUOTE_STRIP_RE.sub("", (text or "").strip())
    cleaned = re.sub(r"^(释义|解释|译文)[:：]\s*", "", cleaned)
    cleaned = cleaned.replace("\n", " ").strip()
    if len(cleaned) > MAX_GLOSS_CHARS:
        cleaned = cleaned[:MAX_GLOSS_CHARS].rstrip() + "…"
    return cleaned


@dataclass
class ProbeOutcome:
    """「用密钥自动识别」的结果。"""

    preset: Optional[ProviderPreset] = None
    model: str = ""
    models: List[str] = field(default_factory=list)
    tried: List[str] = field(default_factory=list)
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.preset is not None


class ApiClient:
    """封装 OpenAI 兼容接口，配置变更后立即生效。"""

    def __init__(self, cfg: AppConfig, db: Optional[Database] = None) -> None:
        self.cfg = cfg
        self.db = db
        self._client: Any = None

    # ---------------------------------------------------------------- 状态
    @property
    def library_available(self) -> bool:
        return _OPENAI_AVAILABLE

    @property
    def is_ready(self) -> bool:
        return bool(_OPENAI_AVAILABLE and self.cfg.is_complete and not self.cfg.offline_mode)

    def update_config(self, cfg: AppConfig) -> None:
        """设置对话框保存后调用，无需重启。"""

        self.cfg = cfg
        self._client = None

    def _ensure_client(self) -> Any:
        if not _OPENAI_AVAILABLE:
            raise ApiConfigError("缺少 openai 组件，已进入离线模式")
        if not self.cfg.is_complete:
            raise ApiConfigError("三项设置没填全，已进入离线模式")
        if self._client is None:
            self._client = OpenAI(  # type: ignore[misc]
                api_key=self.cfg.api_key,
                base_url=self.cfg.base_url,
                timeout=self.cfg.timeout_seconds,
                max_retries=0,
            )
        return self._client

    @staticmethod
    def _build_messages(system_prompt: str, user_prompt: str) -> List[Dict[str, str]]:
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    # ---------------------------------------------------------------- 话术
    def chat_stream(
        self, system_prompt: str, user_prompt: str
    ) -> Iterator[str]:
        """流式生成一句话术，逐块 yield 文本增量。"""

        yield from self.chat_stream_messages(
            self._build_messages(system_prompt, user_prompt)
        )

    def chat_stream_messages(
        self, messages: List[Dict[str, str]]
    ) -> Iterator[str]:
        """按完整 messages（含多轮历史）流式生成，自由聊天模式用。"""

        client = self._ensure_client()
        try:
            stream = client.chat.completions.create(
                model=self.cfg.model,
                messages=list(messages),
                temperature=self.cfg.temperature,
                max_tokens=self.cfg.max_tokens,
                stream=True,
                timeout=self.cfg.timeout_seconds,
            )
            for chunk in stream:
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                content = getattr(delta, "content", None) if delta is not None else None
                if content:
                    yield str(content)
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - 统一翻译成 ApiError
            raise _to_api_error(exc, secret=self.cfg.api_key) from exc

    def chat_once(
        self, system_prompt: str, user_prompt: str, *, max_tokens: Optional[int] = None
    ) -> str:
        """非流式请求，用于释义这类短文本。"""

        client = self._ensure_client()
        try:
            response = client.chat.completions.create(
                model=self.cfg.model,
                messages=self._build_messages(system_prompt, user_prompt),
                temperature=self.cfg.temperature,
                max_tokens=int(max_tokens or self.cfg.max_tokens),
                stream=False,
                timeout=self.cfg.timeout_seconds,
            )
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _to_api_error(exc, secret=self.cfg.api_key) from exc

        choices = getattr(response, "choices", None) or []
        if not choices:
            raise ApiResponseError("服务返回内容为空")
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None) if message is not None else None
        return _clean_gloss(str(content or ""))

    # ---------------------------------------------------------------- 释义
    def generate_gloss(
        self, poem_line: str, grade: int, *, poem_line_id: Optional[int] = None
    ) -> str:
        """生成画面化释义；有缓存先读缓存，成功后再写缓存。"""

        if poem_line_id is not None and self.db is not None:
            cached = self.db.get_gloss(poem_line_id)
            if cached:
                return cached

        text = self.chat_once(SYSTEM_PROMPT, build_gloss_prompt(poem_line, grade))
        if not text:
            raise ApiResponseError("释义生成结果为空")

        if poem_line_id is not None and self.db is not None:
            self.db.save_gloss(poem_line_id, grade, text)
        return text

    # ------------------------------------------------------------ 连接测试
    def test_connection(self, cfg: AppConfig) -> Tuple[bool, str]:
        """用当前输入做一次最小请求，失败也只返回错误摘要。"""

        if not _OPENAI_AVAILABLE:
            return False, "缺少 openai 组件，无法测试连接"
        if not cfg.is_complete:
            return False, "请先填写密钥、接口地址和模型名称"
        try:
            client = OpenAI(  # type: ignore[misc]
                api_key=cfg.api_key,
                base_url=cfg.base_url,
                timeout=TEST_TIMEOUT_SECONDS,
                max_retries=0,
            )
            client.chat.completions.create(
                model=cfg.model,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=1,
                timeout=TEST_TIMEOUT_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001 - 任何失败都要变成提示
            error = _to_api_error(exc, secret=cfg.api_key)
            return False, f"连接失败：{error}"
        return True, f"连接成功：模型 {cfg.model} 可用"

    # -------------------------------------------------------- 模型列表 / 识别
    def _client_for(self, api_key: str, base_url: str, timeout: float) -> Any:
        if not _OPENAI_AVAILABLE:
            raise ApiConfigError("缺少 openai 组件，无法联网")
        return OpenAI(  # type: ignore[misc]
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
        )

    def list_models(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = MODEL_LIST_TIMEOUT,
    ) -> List[str]:
        """拉取某个地址下可用的模型名，供界面下拉选择。"""

        key = (api_key if api_key is not None else self.cfg.api_key).strip()
        base = (base_url if base_url is not None else self.cfg.base_url).strip()
        if not key:
            raise ApiConfigError("请先填写密钥")
        if not base:
            raise ApiConfigError("请先填写接口地址")

        client = self._client_for(key, base, timeout)
        try:
            response = client.models.list()
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _to_api_error(exc, secret=key) from exc

        ids: List[str] = []
        for item in getattr(response, "data", None) or []:
            model_id = str(getattr(item, "id", "") or "").strip()
            if model_id and model_id not in ids:
                ids.append(model_id)
        if not ids:
            raise ApiResponseError("服务没有返回可用模型")
        ids.sort()
        return ids

    def probe_providers(
        self,
        api_key: str,
        presets: Optional[List[ProviderPreset]] = None,
        *,
        timeout: float = PROBE_TIMEOUT,
        progress: Optional[Callable[[str], None]] = None,
    ) -> ProbeOutcome:
        """拿密钥挨家试一遍：先列出模型，再发一句最小请求确认能对话。

        认出来立刻返回，不会继续打扰后面的服务商。
        """

        key = (api_key or "").strip()
        outcome = ProbeOutcome()
        if not _OPENAI_AVAILABLE:
            outcome.error = "缺少 openai 组件，无法联网"
            return outcome
        if not key:
            outcome.error = "请先填写密钥"
            return outcome

        candidates = list(presets) if presets is not None else detect_order(key)
        for preset in candidates:
            outcome.tried.append(preset.name)
            if progress is not None:
                try:
                    progress(preset.name)
                except Exception:  # noqa: BLE001 - 回调出错不影响识别
                    pass
            try:
                client = self._client_for(key, preset.base_url, timeout)
                models = [
                    str(getattr(item, "id", "") or "").strip()
                    for item in (getattr(client.models.list(), "data", None) or [])
                ]
            except Exception:  # noqa: BLE001 - 认不出这家就换下一家
                continue

            models = [model for model in models if model]
            if not models:
                continue

            model = recommend_model(preset, models)
            try:
                client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": "ping"}],
                    max_tokens=1,
                    timeout=timeout,
                )
            except Exception:  # noqa: BLE001 - 能列模型但不能对话，也换下一家
                continue

            outcome.preset = preset
            outcome.model = model
            outcome.models = sorted(models)
            return outcome

        outcome.error = "没能识别出服务商：密钥可能无效，或者是私有的中转服务。"
        return outcome
