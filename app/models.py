"""领域模型与全局常量。

这里只放纯数据对象，不依赖 PySide6，方便被测试直接导入。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

# --------------------------------------------------------------------- 题型
QUESTION_JIELONG = "jielong"
QUESTION_GUESS = "guess"
QUESTION_FEIHUA = "feihua"
QUESTION_CREATE = "create"

#: 原有三种轮换题型（自动轮换只在这三种之间转，创作由老师主动选）。
RECITE_TYPES: Tuple[str, ...] = (
    QUESTION_JIELONG,
    QUESTION_GUESS,
    QUESTION_FEIHUA,
)

#: 全部题型。
QUESTION_TYPES: Tuple[str, ...] = RECITE_TYPES + (QUESTION_CREATE,)

QUESTION_TYPE_LABELS: Dict[str, str] = {
    QUESTION_JIELONG: "诗句接龙",
    QUESTION_GUESS: "释义猜句",
    QUESTION_FEIHUA: "飞花令",
    QUESTION_CREATE: "诗词创作",
}

#: 题型 B（释义猜句）需要在出错时优先读取 gloss_cache。
GLOSS_QUESTION_TYPE = QUESTION_GUESS

# --------------------------------------------------------------------- 判题
LABEL_CORRECT = "correct"
LABEL_VARIANT = "variant"
LABEL_NEAR = "near"
LABEL_WRONG = "wrong"
LABEL_INVALID = "invalid"

JUDGE_LABELS: Tuple[str, ...] = (
    LABEL_CORRECT,
    LABEL_VARIANT,
    LABEL_NEAR,
    LABEL_WRONG,
    LABEL_INVALID,
)

JUDGE_LABEL_LABELS: Dict[str, str] = {
    LABEL_CORRECT: "正确",
    LABEL_VARIANT: "正确（异文）",
    LABEL_NEAR: "接近",
    LABEL_WRONG: "待改进",
    LABEL_INVALID: "空输入",
}

#: 诗力值与连对规则：完全正确 10 分、异文 8 分、接近 2 分，其余 0 分。
SCORE_BY_LABEL: Dict[str, int] = {
    LABEL_CORRECT: 10,
    LABEL_VARIANT: 8,
    LABEL_NEAR: 2,
    LABEL_WRONG: 0,
    LABEL_INVALID: 0,
}

POSITIVE_LABELS = frozenset({LABEL_CORRECT, LABEL_VARIANT})

# --------------------------------------------------------------- 题目来源
#: 来自诗库（内置或老师导入）
SOURCE_POEM = "poem"
#: 老师在「自定义题目」里写的
SOURCE_CUSTOM = "custom"
#: 内置的诗词创作任务
SOURCE_CREATIVE = "creative"

# --------------------------------------------------------------- 飞花令字库
#: 飞花令使用的关键字，要求诗库中至少有两句包含该字。
FEIHUA_KEYWORDS: Tuple[str, ...] = (
    "月",
    "花",
    "山",
    "水",
    "春",
    "风",
    "江",
    "天",
    "云",
    "雪",
    "夜",
    "鸟",
    "草",
    "柳",
    "白",
    "青",
)


@dataclass(frozen=True)
class Poem:
    """一首诗。"""

    id: int
    grade: int
    title: str
    author: str = ""
    semester: str = ""
    is_required: bool = True


@dataclass(frozen=True)
class PoemLine:
    """一句诗（按句入库，一行一条）。"""

    id: int
    poem_id: int
    line_index: int
    text: str
    grade: int = 0
    title: str = ""
    author: str = ""


@dataclass(frozen=True)
class JudgeRule:
    """判题规则，对应 judge_rules 表。"""

    rule_type: str
    canonical: str
    variants: Tuple[str, ...] = ()
    keywords: Tuple[str, ...] = ()
    id: Optional[int] = None
    poem_line_id: Optional[int] = None


@dataclass(frozen=True)
class CustomQuestion:
    """老师在「自定义题目」里写的一道题。"""

    id: Optional[int]
    question_type: str
    prompt_text: str
    answer: str = ""
    accepts: Tuple[str, ...] = ()
    keywords: Tuple[str, ...] = ()
    hint: str = ""
    grade: int = 0  # 0 表示所有年级
    requirement: Dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    created_at: str = ""


@dataclass
class Question:
    """一道题。

    项目书要求 :meth:`app.scheduler.QuestionScheduler.next_question` 返回
    ``dict``，这里用 dataclass 组装后统一 ``to_dict()``。
    """

    question_type: str
    poem_line_id: int
    prompt_text: str
    canonical: str
    keywords: List[str] = field(default_factory=list)
    hint: str = ""
    # 以下为扩展字段（不影响项目书要求的最小结构）
    title: str = ""
    author: str = ""
    grade: int = 0
    line_index: int = 0
    display_text: str = ""
    keyword: str = ""
    source_text: str = ""
    gloss: str = ""
    gloss_source: str = "none"
    hint_level: int = 0
    attempt: int = 1
    # 教师自定义 / 诗词创作相关
    source: str = SOURCE_POEM
    custom_id: int = 0
    requirement: Dict[str, Any] = field(default_factory=dict)
    accepts: List[str] = field(default_factory=list)

    @property
    def type_label(self) -> str:
        return QUESTION_TYPE_LABELS.get(self.question_type, self.question_type)

    @property
    def is_custom(self) -> bool:
        return self.source in (SOURCE_CUSTOM, SOURCE_CREATIVE)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "question_type": self.question_type,
            "poem_line_id": self.poem_line_id,
            "prompt_text": self.prompt_text,
            "canonical": self.canonical,
            "keywords": list(self.keywords),
            "hint": self.hint,
            "title": self.title,
            "author": self.author,
            "grade": self.grade,
            "line_index": self.line_index,
            "display_text": self.display_text or self.canonical,
            "keyword": self.keyword,
            "source_text": self.source_text,
            "gloss": self.gloss,
            "gloss_source": self.gloss_source,
            "hint_level": self.hint_level,
            "attempt": self.attempt,
            "source": self.source,
            "custom_id": self.custom_id,
            "requirement": dict(self.requirement),
            "accepts": list(self.accepts),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Question":
        return cls(
            question_type=str(data.get("question_type", "")),
            poem_line_id=int(data.get("poem_line_id") or 0),
            prompt_text=str(data.get("prompt_text", "")),
            canonical=str(data.get("canonical", "")),
            keywords=list(data.get("keywords") or []),
            hint=str(data.get("hint", "")),
            title=str(data.get("title", "")),
            author=str(data.get("author", "")),
            grade=int(data.get("grade") or 0),
            line_index=int(data.get("line_index") or 0),
            display_text=str(data.get("display_text", "")),
            keyword=str(data.get("keyword", "")),
            source_text=str(data.get("source_text", "")),
            gloss=str(data.get("gloss", "")),
            gloss_source=str(data.get("gloss_source", "none")),
            hint_level=int(data.get("hint_level") or 0),
            attempt=int(data.get("attempt") or 1),
            source=str(data.get("source") or SOURCE_POEM),
            custom_id=int(data.get("custom_id") or 0),
            requirement=dict(data.get("requirement") or {}),
            accepts=list(data.get("accepts") or []),
        )


@dataclass
class SessionStats:
    """从 session_log 聚合出来的进度，跨启动保留。"""

    power: int = 0
    streak: int = 0
    best_streak: int = 0
    total_answers: int = 0

    @property
    def power_label(self) -> str:
        return f"{self.power} 点"

    @property
    def streak_label(self) -> str:
        return f"{self.streak} 连对"
