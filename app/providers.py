"""服务商预设与密钥特征识别。

一个现实问题：API Key 本身**不含**服务商信息——DeepSeek、硅基流动、智谱、
Kimi、OpenRouter 全都以 ``sk-`` 开头。所以这里做两件事：

1. 给常用 OpenAI 兼容服务准备好「名字 / 地址 / 推荐模型」预设，
   用户在设置界面选一下，地址和模型就自动填好；
2. 按密钥前缀排出最可能的尝试顺序，供「用密钥自动识别」逐家探测
   （每家只做一次列模型 + 一句最小请求，认出来就停）。

本模块只做纯逻辑，不联网、不读配置，方便单元测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

#: 设置界面里「我不知道，帮我识别」的选项值
AUTO = "auto"
#: 设置界面里「自定义（我自己的中转服务）」的选项值
CUSTOM = "custom"

#: 非聊天类模型的名字特征，挑默认模型时要跳过。
_NON_CHAT_MARKS: Tuple[str, ...] = (
    "embed",
    "rerank",
    "tts",
    "whisper",
    "dall",
    "moderation",
    "transcribe",
    "audio",
    "image",
    "vision-ocr",
    "sd-",
    "flux",
)


@dataclass(frozen=True)
class ProviderPreset:
    """一家 OpenAI 兼容服务商。"""

    key: str
    name: str
    base_url: str
    model: str
    alt_models: Tuple[str, ...] = ()
    note: str = ""
    #: 去这里创建密钥（界面上做成可点击链接）
    key_url: str = ""
    #: 一句"密钥长什么样、在哪一栏"的提示
    key_hint: str = ""


#: 内置服务商。地址都是官方公布的 OpenAI 兼容端点。
PRESETS: Tuple[ProviderPreset, ...] = (
    ProviderPreset(
        key="deepseek",
        name="DeepSeek（深度求索）",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        alt_models=("deepseek-reasoner",),
        note="国内可直连，价格便宜，最常用",
        key_url="https://platform.deepseek.com/api_keys",
        key_hint="登录后在「API keys」页点「创建」，复制以 sk- 开头的那串。",
    ),
    ProviderPreset(
        key="siliconflow",
        name="硅基流动 SiliconFlow",
        base_url="https://api.siliconflow.cn/v1",
        model="Qwen/Qwen2.5-7B-Instruct",
        alt_models=("Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3"),
        note="聚合了很多开源模型，有免费额度",
        key_url="https://cloud.siliconflow.cn/account/ak",
        key_hint="在「API 密钥」页新建一个，复制以 sk- 开头的串。",
    ),
    ProviderPreset(
        key="zhipu",
        name="智谱 AI（GLM）",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        model="glm-4-flash",
        alt_models=("glm-4-air", "glm-4"),
        note="glm-4-flash 免费额度大",
        key_url="https://bigmodel.cn/usercenter/apikeys",
        key_hint="登录后在「API Keys」页复制密钥。",
    ),
    ProviderPreset(
        key="moonshot",
        name="月之暗面 Kimi",
        base_url="https://api.moonshot.cn/v1",
        model="moonshot-v1-8k",
        alt_models=("moonshot-v1-32k",),
        note="长文本见长",
        key_url="https://platform.moonshot.cn/console/api-keys",
        key_hint="在「API Key 管理」页新建，复制密钥。",
    ),
    ProviderPreset(
        key="dashscope",
        name="阿里云百炼（通义千问）",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-turbo",
        alt_models=("qwen-plus", "qwen-max"),
        note="用阿里云账号开通，有免费额度",
        key_url="https://bailian.console.aliyun.com/",
        key_hint="控制台右上角「API-KEY」里创建，复制密钥。",
    ),
    ProviderPreset(
        key="openrouter",
        name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        model="openai/gpt-4o-mini",
        alt_models=("anthropic/claude-3.5-sonnet",),
        note="一个密钥用多家模型，需要能访问境外网络",
        key_url="https://openrouter.ai/keys",
        key_hint="在「Keys」页点「Create Key」，复制以 sk-or- 开头的串。",
    ),
    ProviderPreset(
        key="openai",
        name="OpenAI 官方",
        base_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
        alt_models=("gpt-4o",),
        note="需要能访问境外网络",
        key_url="https://platform.openai.com/api-keys",
        key_hint="在「API keys」页点「Create new secret key」，复制以 sk- 开头的串。",
    ),
)

#: 没有任何线索时的默认尝试顺序（先国内、后境外）。
_DEFAULT_ORDER: Tuple[str, ...] = (
    "deepseek",
    "siliconflow",
    "zhipu",
    "moonshot",
    "dashscope",
    "openrouter",
    "openai",
)

_BY_KEY = {preset.key: preset for preset in PRESETS}


def all_presets() -> Tuple[ProviderPreset, ...]:
    return PRESETS


def preset_by_key(key: str) -> Optional[ProviderPreset]:
    return _BY_KEY.get((key or "").strip())


def _normalize_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def preset_for_base_url(url: str) -> Optional[ProviderPreset]:
    """把用户填的地址反查成服务商；认不出来返回 ``None``。"""

    normalized = _normalize_url(url)
    if not normalized:
        return None
    for preset in PRESETS:
        if normalized == _normalize_url(preset.base_url):
            return preset
    # 允许用户多写或少写结尾的 /v1
    for preset in PRESETS:
        left = _normalize_url(preset.base_url)
        if normalized.startswith(left) or left.startswith(normalized):
            if min(len(left), len(normalized)) >= len("https://api.deepseek.com") - 4:
                return preset
    return None


def detect_order(api_key: str) -> List[ProviderPreset]:
    """按密钥前缀猜一个尝试顺序：最可能的放最前面。"""

    key = (api_key or "").strip().lower()
    hinted: List[str] = []
    if key.startswith(("sk-or-v1-", "sk-or-")):
        hinted.append("openrouter")
    elif key.startswith(("sk-proj-", "sk-svcacct-", "sk-admin-")):
        hinted.append("openai")

    order: List[str] = list(hinted)
    for name in _DEFAULT_ORDER:
        if name not in order:
            order.append(name)
    return [preset for preset in (_BY_KEY.get(name) for name in order) if preset]


def key_hint(api_key: str) -> str:
    """给用户一句关于密钥格式的中文提示；无提示时返回空串。"""

    key = (api_key or "").strip()
    if not key:
        return ""
    lowered = key.lower()
    if lowered.startswith("sk-ant-"):
        return (
            "这看起来是 Anthropic（Claude）的密钥。本应用需要 OpenAI 兼容接口，"
            "请改用支持 /chat/completions 的服务。"
        )
    if key.startswith("AIza"):
        return (
            "这看起来是 Google Gemini 的密钥。要使用时，"
            "接口地址请填 Google 的 OpenAI 兼容地址。"
        )
    if lowered.startswith(("sk-or-v1-", "sk-or-")):
        return "这看起来是 OpenRouter 的密钥，选「OpenRouter」就行。"
    if lowered.startswith(("sk-proj-", "sk-svcacct-", "sk-admin-")):
        return "这看起来是 OpenAI 官方密钥，选「OpenAI 官方」即可。"
    if lowered.startswith("sk-"):
        return (
            "以 sk- 开头：DeepSeek、硅基流动、智谱、Kimi 等都是这种格式，"
            "可以用「用密钥自动识别」帮你确认。"
        )
    if len(key) < 16:
        return "密钥看起来偏短，确认有没有复制完整。"
    return "这个格式不常见，确认有没有复制完整（别带上空格或引号）。"


def recommend_model(
    preset: Optional[ProviderPreset], model_ids: Iterable[str]
) -> str:
    """从服务商返回的模型列表里挑一个适合聊天的。"""

    ids = [str(item) for item in model_ids if str(item).strip()]
    if not ids:
        return preset.model if preset else ""
    if preset and preset.model in ids:
        return preset.model

    chat_like = [
        model
        for model in ids
        if not any(mark in model.lower() for mark in _NON_CHAT_MARKS)
    ]

    if preset:
        for candidate in preset.alt_models:
            if candidate in ids:
                return candidate

    for model in chat_like:
        if "chat" in model.lower():
            return model
    if chat_like:
        return chat_like[0]
    return ids[0]
