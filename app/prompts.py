"""Prompt 规格（项目书第 8 节）。

所有与模型交互的文案集中在这里，方便统一调整。
"""

from __future__ import annotations

from typing import Dict, List

#: 小墨的人设与硬性约束。
SYSTEM_PROMPT = """你是“诗童小墨”，陪小学生玩古诗的伙伴。
要求：
1. 每次回复不超过两句话，不超过50个字；
2. 不使用“错误”“不对”等负面判定词；对错由系统判定，你只负责鼓励和提示；
3. 释义要画面化、口语化，避免学术术语；
4. 系统标注【接近】时，说“差一点点，再想想”并释放一个关键词提示；
5. 系统标注【正确但有差异】时，先肯定，再自然带出标准写法。
"""

#: 判题反馈话术的 user prompt 模板。
CHAT_USER_PROMPT = """题型：{question_type}
系统判题：{judge_label}
标准句：{canonical}
学生答案：{student_answer}
提示级别：{hint_level}
请生成一句给小学生的回应。
"""

#: 释义生成的 user prompt 模板。
GLOSS_PROMPT = """请把这句古诗改写成小学生能听懂的画面化释义，不超过50字，不要解释背景：
{poem_line}
年级：{grade}
"""

#: 自由聊天模式下的人设：可以多聊几句，但仍是陪孩子聊古诗的伙伴。
CHAT_SYSTEM_PROMPT = """你是“诗童小墨”，陪小学生聊古诗的伙伴。
要求：
1. 每次回复不超过三句话，不超过80个字；
2. 口语化、画面化，像大哥哥大姐姐说话，不用课本腔；
3. 孩子问什么就答什么；可以讲这句诗的画面、诗人的小故事，也可以鼓励他自己写一句；
4. 不使用“错误”“不对”这类词；不知道就直说不知道，不要编；
5. 话题跑太远时，温和地把话头引回古诗；不聊与孩子无关或不合适的内容。
"""

#: 创作题的 user prompt 模板（判题由本地规则完成，这里只说要求与结果）。
CREATE_USER_PROMPT = """题型：诗词创作
题目：{prompt_text}
要求：{requirement}
学生写的是：{student_answer}
系统判定：{judge_label}
请用一句话回应这句创作，先肯定再给一个小建议。
"""

#: 判题标签 -> 给模型看的自然语言说明（与 SYSTEM_PROMPT 第 4、5 条对应）。
JUDGE_LABEL_HINTS: Dict[str, str] = {
    "correct": "完全正确",
    "variant": "正确但有差异",
    "near": "接近",
    "wrong": "还不对，需要提示",
    "invalid": "空输入，请学生再说一次",
}

#: 提示级别说明，供人读也供模型读。
HINT_LEVEL_TEXT: Dict[int, str] = {
    0: "无提示",
    1: "关键词提示",
    2: "首二字提示",
    3: "首四字提示",
    4: "整句公布",
}


def build_chat_user_prompt(
    question_type: str,
    judge_label: str,
    canonical: str,
    student_answer: str,
    hint_level: int,
) -> str:
    """填充话术模板。"""

    return CHAT_USER_PROMPT.format(
        question_type=question_type,
        judge_label=judge_label,
        canonical=canonical,
        student_answer=student_answer,
        hint_level=f"{int(hint_level)}（{HINT_LEVEL_TEXT.get(int(hint_level), '提示')}）",
    )


def build_gloss_prompt(poem_line: str, grade: int) -> str:
    """填充释义模板。"""

    return GLOSS_PROMPT.format(poem_line=poem_line, grade=int(grade))


def build_create_user_prompt(
    prompt_text: str,
    requirement: str,
    student_answer: str,
    judge_label: str,
) -> str:
    """填充创作题的话术模板。"""

    return CREATE_USER_PROMPT.format(
        prompt_text=prompt_text,
        requirement=requirement or "自由发挥",
        student_answer=student_answer,
        judge_label=judge_label,
    )


def build_chat_messages(
    history: List[Dict[str, str]], *, max_turns: int = 12
) -> List[Dict[str, str]]:
    """把聊天记录拼成 messages（带人设，且只保留最近若干轮）。"""

    trimmed = list(history)[-max_turns:] if max_turns > 0 else list(history)
    return [{"role": "system", "content": CHAT_SYSTEM_PROMPT}, *trimmed]


def judge_label_hint(label: str) -> str:
    return JUDGE_LABEL_HINTS.get(label, "系统已判定")
