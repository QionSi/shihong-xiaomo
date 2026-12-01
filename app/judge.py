"""本地规则判题引擎（三层判定）。

正确性完全由本地规则决定，API 只负责话术润色与释义生成：

1. 精确匹配：归一化后与 canonical 完全一致 -> ``correct``；
2. 宽容匹配：命中 variants_json 中的异文 / 常见错别字 -> ``variant``；
3. 接近判定：与 keywords_json 关键词有交集，或答案是标准句的一部分 -> ``near``；
   否则 ``wrong``；空输入 -> ``invalid``。

飞花令另有规则：必须包含指定关键字；包含且在诗库中 -> ``correct``；
包含但不在诗库中 -> ``near``（提示换一句）；不含关键字 -> ``wrong``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

from .db import Database
from .models import (
    JUDGE_LABELS,
    LABEL_CORRECT,
    LABEL_INVALID,
    LABEL_NEAR,
    LABEL_VARIANT,
    LABEL_WRONG,
    QUESTION_CREATE,
    QUESTION_FEIHUA,
    JudgeRule,
)

#: 全角 -> 半角（含全角空格）。
_FULLWIDTH_TABLE: Dict[int, Optional[int]] = {
    code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)
}
_FULLWIDTH_TABLE[0x3000] = None

#: 中英文标点、空白、引号、括号统统去掉，只留下有效文字。
_PUNCT_RE = re.compile(
    r"[\s\u3000…·•—–\-、。，．！？；：“”‘’\"'`（）()《》〈〉【】〔〕\[\]{}<>「」『』~!@#$%^&*_+=|\\/,.?:;]+"
)

#: 关键词至少两个字才参与"接近"判定，避免单个常用字导致误判。
MIN_KEYWORD_LEN = 2


def normalize(text: str) -> str:
    """归一化：去空白、去标点、全角转半角、英文转小写。"""

    if text is None:
        return ""
    value = str(text).translate(_FULLWIDTH_TABLE)
    value = _PUNCT_RE.sub("", value)
    return value.strip().lower()


@dataclass
class JudgeResult:
    """判题结果，字段与项目书 6.2 一致。"""

    label: str
    canonical: str
    message_key: str
    matched_rule: Optional[str] = None
    # 以下为扩展字段，供话术模板填充
    keyword: str = ""
    hint: str = ""

    def __post_init__(self) -> None:
        if self.label not in JUDGE_LABELS:
            raise ValueError(f"非法判题标签：{self.label!r}")

    def to_dict(self) -> Dict[str, str]:
        return {
            "label": self.label,
            "canonical": self.canonical,
            "message_key": self.message_key,
            "matched_rule": self.matched_rule or "",
            "keyword": self.keyword,
            "hint": self.hint,
        }


class JudgeEngine:
    """基于 SQLite 规则的判题器，纯本地、可复现。"""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._rules_cache: Dict[int, List[JudgeRule]] = {}
        self._cache_version: int = -1
        self._library_cache: Set[str] = set()
        self._library_version: int = -1

    # ------------------------------------------------------------ 规则读取
    def _rules(self, poem_line_id: int) -> List[JudgeRule]:
        self._sync_cache()
        if poem_line_id not in self._rules_cache:
            self._rules_cache[poem_line_id] = self._db.rules_for_line(poem_line_id)
        return self._rules_cache[poem_line_id]

    def _sync_cache(self) -> None:
        if self._cache_version != self._db.version:
            self._rules_cache.clear()
            self._cache_version = self._db.version

    def canonical_for(self, poem_line_id: int) -> str:
        """取标准句：优先 exact 规则，其次诗句原文。"""

        for rule in self._rules(poem_line_id):
            if rule.rule_type == "exact" and rule.canonical:
                return rule.canonical
        line = self._db.line_by_id(poem_line_id)
        return line.text if line else ""

    def variants_for(self, poem_line_id: int) -> List[str]:
        variants: List[str] = []
        for rule in self._rules(poem_line_id):
            for item in rule.variants:
                if item and item not in variants:
                    variants.append(item)
        return variants

    def keywords_for(self, poem_line_id: int) -> List[str]:
        keywords: List[str] = []
        for rule in self._rules(poem_line_id):
            for item in rule.keywords:
                if item and item not in keywords:
                    keywords.append(item)
        return keywords

    def _library_norms(self) -> Set[str]:
        if self._library_version != self._db.version:
            self._library_cache = {
                normalize(text) for text in self._db.all_line_texts() if normalize(text)
            }
            self._library_version = self._db.version
        return self._library_cache

    # ---------------------------------------------------------------- 判题
    def judge(
        self,
        question_type: str,
        poem_line_id: int,
        student_answer: str,
        *,
        keyword: Optional[str] = None,
        canonical: Optional[str] = None,
    ) -> JudgeResult:
        """判一道题；``keyword`` 只在飞花令时需要。"""

        standard = canonical or self.canonical_for(poem_line_id)
        answer = normalize(student_answer)

        if question_type == QUESTION_FEIHUA:
            return self._judge_feihua(standard, answer, keyword or "")

        if not answer:
            return JudgeResult(
                label=LABEL_INVALID,
                canonical=standard,
                message_key="invalid.empty",
                matched_rule=None,
                hint=self._partial_hint(standard, 2),
            )

        if answer == normalize(standard):
            return JudgeResult(
                label=LABEL_CORRECT,
                canonical=standard,
                message_key="correct.exact",
                matched_rule="exact",
            )

        for variant in self.variants_for(poem_line_id):
            if normalize(variant) == answer:
                return JudgeResult(
                    label=LABEL_VARIANT,
                    canonical=standard,
                    message_key="variant.standard",
                    matched_rule="variant",
                )

        hit_keyword = self._first_keyword_hit(poem_line_id, answer)
        if hit_keyword:
            return JudgeResult(
                label=LABEL_NEAR,
                canonical=standard,
                message_key="near.keyword",
                matched_rule="keyword",
                keyword=hit_keyword,
                hint=self._partial_hint(standard, 2),
            )

        standard_norm = normalize(standard)
        if len(answer) >= 2 and answer in standard_norm:
            return JudgeResult(
                label=LABEL_NEAR,
                canonical=standard,
                message_key="near.partial",
                matched_rule="partial",
                keyword=self._partial_hint(standard, 2),
                hint=self._partial_hint(standard, 2),
            )

        return JudgeResult(
            label=LABEL_WRONG,
            canonical=standard,
            message_key="wrong.hint",
            matched_rule=None,
            keyword=self._missing_keyword(poem_line_id, answer),
            hint=self._partial_hint(standard, 2),
        )

    # ------------------------------------------------------------ 飞花令
    def _judge_feihua(
        self, standard: str, answer: str, keyword: str
    ) -> JudgeResult:
        wanted = normalize(keyword)
        if not answer:
            return JudgeResult(
                label=LABEL_INVALID,
                canonical=standard,
                message_key="invalid.empty",
                hint=f"先想一想带「{keyword}」的诗句。" if keyword else "",
            )
        if not wanted:
            # 没有关键字信息时退化成普通三层判定。
            if answer == normalize(standard):
                return JudgeResult(
                    label=LABEL_CORRECT,
                    canonical=standard,
                    message_key="correct.exact",
                    matched_rule="exact",
                )
            return JudgeResult(
                label=LABEL_WRONG,
                canonical=standard,
                message_key="wrong.hint",
                hint=self._partial_hint(standard, 2),
            )

        if wanted not in answer:
            return JudgeResult(
                label=LABEL_WRONG,
                canonical=standard,
                message_key="feihua.missing_keyword",
                keyword=keyword,
                hint=f"句子里要带上「{keyword}」这个字哦。",
            )

        library = self._library_norms()
        if answer in library:
            return JudgeResult(
                label=LABEL_CORRECT,
                canonical=standard,
                message_key="feihua.correct",
                matched_rule="library",
                keyword=keyword,
            )
        if any(len(item) >= 3 and item in answer for item in library):
            return JudgeResult(
                label=LABEL_CORRECT,
                canonical=standard,
                message_key="feihua.correct",
                matched_rule="library",
                keyword=keyword,
            )
        return JudgeResult(
            label=LABEL_NEAR,
            canonical=standard,
            message_key="feihua.not_in_library",
            matched_rule="library",
            keyword=keyword,
            hint=f"这句不在当前诗库，换一句带「{keyword}」的吧。",
        )

    # ------------------------------------------------------- 教师自定义题目
    def judge_custom(
        self, question: Mapping[str, Any], student_answer: str
    ) -> JudgeResult:
        """判定老师自定义的题目：背诵类走三层规则，创作类走"要求清单"。"""

        qtype = str(question.get("question_type") or "")
        canonical = str(question.get("canonical") or "")
        answer = normalize(student_answer)
        keywords = [
            str(item) for item in (question.get("keywords") or []) if str(item).strip()
        ]
        accepts = [
            str(item) for item in (question.get("accepts") or []) if str(item).strip()
        ]
        requirement = dict(question.get("requirement") or {})

        if qtype == QUESTION_CREATE:
            return self._judge_creation(
                canonical, answer, student_answer, requirement, keywords
            )

        if not answer:
            return JudgeResult(
                label=LABEL_INVALID,
                canonical=canonical,
                message_key="invalid.empty",
                hint=self._partial_hint(canonical, 2),
            )

        if canonical and answer == normalize(canonical):
            return JudgeResult(
                label=LABEL_CORRECT,
                canonical=canonical,
                message_key="correct.exact",
                matched_rule="exact",
            )

        for variant in accepts:
            if normalize(variant) == answer:
                return JudgeResult(
                    label=LABEL_VARIANT,
                    canonical=canonical,
                    message_key="variant.standard",
                    matched_rule="variant",
                )

        # 飞花令：令字必须先命中
        if qtype == QUESTION_FEIHUA and keywords:
            first = normalize(keywords[0])
            if first and first not in answer:
                return JudgeResult(
                    label=LABEL_WRONG,
                    canonical=canonical,
                    message_key="feihua.missing_keyword",
                    keyword=keywords[0],
                    hint=f"句子里要带上「{keywords[0]}」这个字哦。",
                )

        for keyword in keywords:
            norm_keyword = normalize(keyword)
            if len(norm_keyword) >= MIN_KEYWORD_LEN and norm_keyword in answer:
                return JudgeResult(
                    label=LABEL_NEAR,
                    canonical=canonical,
                    message_key="near.keyword",
                    matched_rule="keyword",
                    keyword=keyword,
                    hint=self._partial_hint(canonical, 2),
                )

        if canonical and len(answer) >= 2 and answer in normalize(canonical):
            return JudgeResult(
                label=LABEL_NEAR,
                canonical=canonical,
                message_key="near.partial",
                matched_rule="partial",
                hint=self._partial_hint(canonical, 2),
            )

        return JudgeResult(
            label=LABEL_WRONG,
            canonical=canonical,
            message_key="wrong.hint",
            hint=self._partial_hint(canonical, 2),
        )

    def _judge_creation(
        self,
        example: str,
        answer: str,
        raw_answer: str,
        requirement: Dict[str, Any],
        keywords: List[str],
    ) -> JudgeResult:
        """诗词创作：按老师给的"要求"逐条检查，而不是比对标准句。"""

        if not answer:
            return JudgeResult(
                label=LABEL_INVALID,
                canonical=example,
                message_key="invalid.empty",
                hint="先写一句试试，几个字也可以。",
            )

        min_chars = 0
        try:
            min_chars = int(requirement.get("min_chars") or 0)
        except (TypeError, ValueError):
            min_chars = 0

        must_contain = [
            str(word).strip()
            for word in (requirement.get("must_contain") or [])
            if str(word).strip()
        ]
        for keyword in keywords:
            if keyword not in must_contain:
                must_contain.append(keyword)

        avoid_copy = bool(requirement.get("avoid_copy", True))
        copied = bool(avoid_copy and example and answer == normalize(example))

        # 「照抄」是一票否决，不参与"完成度"比例，免得抄一句就变成"接近"
        checks: List[Tuple[str, bool, str]] = []
        cn_length = len(re.findall(r"[\u4e00-\u9fff]", raw_answer or ""))
        if min_chars > 0:
            checks.append(("长度", cn_length >= min_chars, f"至少写 {min_chars} 个字"))

        if must_contain:
            missing = [word for word in must_contain if normalize(word) not in answer]
            hint = "要带上「" + "、".join(missing) + "」" if missing else ""
            checks.append(("必含词", not missing, hint))

        if copied:
            return JudgeResult(
                label=LABEL_NEAR,
                canonical=example,
                message_key="create.copied",
                matched_rule="creative",
                hint="和示例太像了，换成自己的说法",
            )

        if not checks:
            # 没有要求就是自由创作，写出来就算完成
            return JudgeResult(
                label=LABEL_CORRECT,
                canonical=example,
                message_key="create.pass",
                matched_rule="creative",
            )

        passed = sum(1 for _, ok, _ in checks if ok)
        first_failure = next((hint for _, ok, hint in checks if not ok), "")

        if passed == len(checks):
            return JudgeResult(
                label=LABEL_CORRECT,
                canonical=example,
                message_key="create.pass",
                matched_rule="creative",
                hint="",
            )
        if passed > 0:
            return JudgeResult(
                label=LABEL_NEAR,
                canonical=example,
                message_key="create.near",
                matched_rule="creative",
                hint=first_failure,
            )
        return JudgeResult(
            label=LABEL_WRONG,
            canonical=example,
            message_key="create.rework",
            matched_rule="creative",
            hint=first_failure,
        )

    def requirement_summary(self, question: Mapping[str, Any]) -> str:
        """把创作要求拼成一句人话，用于提示。"""

        requirement = dict(question.get("requirement") or {})
        parts: List[str] = []
        try:
            min_chars = int(requirement.get("min_chars") or 0)
        except (TypeError, ValueError):
            min_chars = 0
        if min_chars > 0:
            parts.append(f"不少于 {min_chars} 个字")
        must = [
            str(word).strip()
            for word in (requirement.get("must_contain") or [])
            if str(word).strip()
        ]
        for keyword in question.get("keywords") or []:
            text = str(keyword).strip()
            if text and text not in must:
                must.append(text)
        if must:
            parts.append("要用上「" + "、".join(must) + "」")
        if bool(requirement.get("avoid_copy", True)):
            parts.append("别照抄示例")
        return "；".join(parts)

    # -------------------------------------------------------------- 小工具
    def _first_keyword_hit(self, poem_line_id: int, answer: str) -> str:
        for keyword in self.keywords_for(poem_line_id):
            norm_keyword = normalize(keyword)
            if len(norm_keyword) >= MIN_KEYWORD_LEN and norm_keyword in answer:
                return keyword
        return ""

    def _missing_keyword(self, poem_line_id: int, answer: str) -> str:
        """给"完全答错"挑一个能提示的关键词（尽量是学生没写到的）。"""

        keywords = [
            item
            for item in self.keywords_for(poem_line_id)
            if len(normalize(item)) >= MIN_KEYWORD_LEN
        ]
        for keyword in keywords:
            if normalize(keyword) not in answer:
                return keyword
        return keywords[0] if keywords else ""

    @staticmethod
    def _partial_hint(standard: str, length: int) -> str:
        cleaned = re.sub(r"[^\u4e00-\u9fff]", "", standard or "")
        if not cleaned:
            return ""
        return cleaned[: max(1, length)]

    # ------------------------------------------------------- 判定辅助（只读）
    def is_correct_label(self, label: str) -> bool:
        return label in {LABEL_CORRECT, LABEL_VARIANT}
