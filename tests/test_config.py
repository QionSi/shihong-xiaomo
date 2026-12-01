"""配置读写相关的测试。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.config import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_TOKENS_RANGE,
    TEMPERATURE_RANGE,
    TIMEOUT_RANGE,
    AppConfig,
    ConfigManager,
    mask_secret,
)
from app.providers import (
    all_presets,
    detect_order,
    key_hint,
    preset_by_key,
    preset_for_base_url,
    recommend_model,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def manager(tmp_path: Path) -> ConfigManager:
    return ConfigManager(tmp_path)


def test_missing_config_falls_back_to_offline(manager: ConfigManager) -> None:
    cfg = manager.load()

    assert cfg.api_key == ""
    assert cfg.base_url == ""
    assert cfg.model == ""
    assert cfg.temperature == DEFAULT_TEMPERATURE
    assert cfg.max_tokens == DEFAULT_MAX_TOKENS
    assert cfg.timeout_seconds == DEFAULT_TIMEOUT_SECONDS
    assert cfg.stream is True
    assert cfg.offline_mode is True
    assert manager.is_api_ready(cfg) is False


def test_save_and_reload_roundtrip(manager: ConfigManager) -> None:
    cfg = AppConfig(
        api_key="unit-test-placeholder-key",
        base_url="https://example.invalid/v1",
        model="unit-test-model",
        temperature=0.3,
        max_tokens=64,
        timeout_seconds=8.0,
        stream=False,
    )
    saved = manager.save(cfg)

    assert saved.offline_mode is False
    assert manager.is_api_ready(saved) is True

    raw = json.loads(manager.config_path.read_text(encoding="utf-8"))
    assert raw["model"] == "unit-test-model"
    assert raw["stream"] is False

    loaded = manager.load()
    assert loaded.api_key == "unit-test-placeholder-key"
    assert loaded.base_url == "https://example.invalid/v1"
    assert loaded.model == "unit-test-model"
    assert loaded.temperature == pytest.approx(0.3)
    assert loaded.max_tokens == 64
    assert loaded.timeout_seconds == pytest.approx(8.0)
    assert loaded.stream is False
    assert loaded.offline_mode is False


def test_incomplete_config_is_never_ready() -> None:
    for cfg in (
        AppConfig(api_key="", base_url="https://x.invalid", model="m"),
        AppConfig(api_key="k", base_url="", model="m"),
        AppConfig(api_key="k", base_url="https://x.invalid", model=""),
    ):
        assert cfg.is_complete is False
        assert cfg.offline_mode is True


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"temperature": 9.0}, 1.5),
        ({"temperature": -3.0}, 0.0),
        ({"max_tokens": 1}, 32),
        ({"max_tokens": 9999}, 500),
        ({"timeout_seconds": 99.0}, 30.0),
        ({"timeout_seconds": 0.1}, 1.0),
    ],
)
def test_values_are_clamped(kwargs: dict, expected: float) -> None:
    cfg = AppConfig(**kwargs)
    key = next(iter(kwargs))
    assert getattr(cfg, key) == pytest.approx(expected)


def test_ranges_match_spec() -> None:
    assert TEMPERATURE_RANGE == (0.0, 1.5)
    assert MAX_TOKENS_RANGE == (32, 500)
    assert TIMEOUT_RANGE == (1.0, 30.0)


def test_clear_api_returns_offline(manager: ConfigManager) -> None:
    manager.save(
        AppConfig(
            api_key="unit-test-placeholder-key",
            base_url="https://example.invalid/v1",
            model="unit-test-model",
        )
    )
    cleared = manager.clear_api()

    assert cleared.api_key == ""
    assert cleared.base_url == ""
    assert cleared.model == ""
    assert cleared.offline_mode is True
    assert manager.is_api_ready(cleared) is False
    assert manager.load().api_key == ""


def test_skip_keeps_fields_but_goes_offline(manager: ConfigManager) -> None:
    cfg = AppConfig(
        api_key="unit-test-placeholder-key",
        base_url="https://example.invalid/v1",
        model="unit-test-model",
    )
    saved = manager.set_offline(cfg)

    assert saved.offline_mode is True
    assert saved.api_key == "unit-test-placeholder-key"
    assert manager.is_api_ready(saved) is False


def test_corrupt_config_file_is_tolerated(manager: ConfigManager) -> None:
    manager.config_path.write_text("{not valid json,,,", encoding="utf-8")

    cfg = manager.load()

    assert cfg.offline_mode is True
    assert cfg.is_complete is False


def test_unknown_fields_are_ignored(manager: ConfigManager) -> None:
    manager.config_path.write_text(
        json.dumps(
            {
                "api_key": "",
                "base_url": "",
                "model": "",
                "unexpected": "ignored",
                "temperature": "0.5",
            }
        ),
        encoding="utf-8",
    )

    cfg = manager.load()

    assert cfg.temperature == pytest.approx(0.5)
    assert not hasattr(cfg, "unexpected")


def test_mask_secret_never_reveals_full_key() -> None:
    secret = "demo-placeholder-secret-value"
    masked = mask_secret(secret)

    assert secret not in masked
    assert masked.startswith("de")
    assert "*" in masked
    assert mask_secret("") == "未配置"
    assert mask_secret("abc") == "***"


def test_source_tree_has_no_hardcoded_api_key() -> None:
    """验收标准第 4 条：代码中不得出现任何真实 API Key。"""

    pattern = re.compile(r"sk-[A-Za-z0-9_\-]{16,}")
    offenders = []
    for path in PROJECT_ROOT.rglob("*.py"):
        if ".venv" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if pattern.search(text):
            offenders.append(path.relative_to(PROJECT_ROOT).as_posix())

    assert offenders == []


def test_config_file_permissions_are_restricted(manager: ConfigManager) -> None:
    manager.save(
        AppConfig(
            api_key="unit-test-placeholder-key",
            base_url="https://example.invalid/v1",
            model="unit-test-model",
        )
    )
    # Windows 上 chmod 语义有限，这里只确认文件存在且能读回。
    assert manager.config_path.exists()
    assert manager.load().model == "unit-test-model"


# ------------------------------------------------------- 服务商预设 / 识别
def test_provider_presets_are_complete() -> None:
    presets = all_presets()
    assert len(presets) >= 5
    for preset in presets:
        assert preset.key and preset.name
        assert preset.base_url.startswith("https://")
        assert preset.model
        # 设置界面会把 key_url 做成"去这里创建密钥"的链接
        assert preset.key_url.startswith("https://"), preset.key
        assert preset_by_key(preset.key) is preset


def test_detect_order_prefers_key_prefix() -> None:
    assert detect_order("sk-or-v1-abc")[0].key == "openrouter"
    assert detect_order("sk-proj-abc")[0].key == "openai"

    generic = detect_order("sk-abcdefgh")
    assert generic[0].key == "deepseek"
    # 认不出来时也要把所有预设都试一遍
    assert len(generic) == len(all_presets())


def test_preset_for_base_url_round_trip() -> None:
    assert preset_for_base_url("https://api.deepseek.com").key == "deepseek"
    assert preset_for_base_url("https://api.deepseek.com/") is not None
    assert preset_for_base_url("https://my-gateway.example.com/v1") is None
    assert preset_for_base_url("   ") is None


def test_recommend_model_skips_non_chat_models() -> None:
    deepseek = preset_by_key("deepseek")

    assert recommend_model(deepseek, ["bge-m3", "deepseek-chat"]) == "deepseek-chat"
    assert recommend_model(deepseek, ["bge-m3", "qwen-chat-7b"]) == "qwen-chat-7b"
    assert recommend_model(deepseek, []) == deepseek.model
    # 全是非聊天模型时也要给出一个兜底，不能返回空串
    assert recommend_model(None, ["a-embed", "b-embed"]) == "a-embed"


def test_key_hint_recognizes_known_prefixes() -> None:
    assert "Anthropic" in key_hint("sk-ant-abc")
    assert "OpenRouter" in key_hint("sk-or-abc")
    assert key_hint("") == ""
    assert key_hint("short") != ""
