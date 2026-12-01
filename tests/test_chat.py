"""自由聊天相关的本地逻辑测试（不联网）。"""

from __future__ import annotations

from app.fallback import local_chat_reply
from app.prompts import CHAT_SYSTEM_PROMPT, build_chat_messages


def test_local_chat_reply_greets() -> None:
    reply = local_chat_reply("你好呀")

    assert reply
    assert "离线" in reply


def test_local_chat_reply_handles_empty() -> None:
    reply = local_chat_reply("")

    assert reply
    assert "小墨" in reply


def test_local_chat_reply_answers_question() -> None:
    reply = local_chat_reply("诗人为什么要写月亮？")

    assert reply
    assert "离线" in reply


def test_local_chat_reply_is_deterministic() -> None:
    assert local_chat_reply("你好") == local_chat_reply("你好")


def test_build_chat_messages_includes_system_prompt() -> None:
    history = [{"role": "user", "content": "你好"}]

    messages = build_chat_messages(history)

    assert messages[0] == {"role": "system", "content": CHAT_SYSTEM_PROMPT}
    assert messages[1] == {"role": "user", "content": "你好"}


def test_build_chat_messages_trims_history() -> None:
    history = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"第 {index} 句"}
        for index in range(40)
    ]

    messages = build_chat_messages(history, max_turns=12)

    assert len(messages) == 13  # system + 12 轮
    assert messages[-1]["content"] == "第 39 句"
    assert "第 27 句" not in [item["content"] for item in messages]
