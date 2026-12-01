"""出题调度器。

规则（项目书 6.3）：

* 按年级过滤诗库；
* 三种题型轮换，避免连续两次同题型；
* 读取最近 20 条 session_log，若 near + wrong 比例高，
  则优先选关键词多、异文少的句子，并提高提示密度；
* 返回结构包含 question_type / poem_line_id / prompt_text /
  canonical / keywords / hint。
"""

from __future__ import annotations

import random
import re
from collections import deque
from typing import Deque, Dict, List, Optional, Sequence, Tuple

from .db import Database
from .fallback import local_gloss, render_fallback
from .judge import JudgeEngine, JudgeResult
from .models import (
    FEIHUA_KEYWORDS,
    LABEL_INVALID,
    LABEL_NEAR,
    LABEL_WRONG,
    QUESTION_CREATE,
    QUESTION_FEIHUA,
    QUESTION_GUESS,
    QUESTION_JIELONG,
    QUESTION_TYPES,
    RECITE_TYPES,
    SOURCE_CREATIVE,
    SOURCE_CUSTOM,
    CustomQuestion,
    Question,
)

#: 统计历史表现时回看的条数。
RECENT_WINDOW = 20
#: 至少积累这么多条记录后，才根据错误率调整难度。
MIN_LOG_FOR_ADAPT = 5
#: 近期已出过的句子数量，避免连续重复。
AVOID_WINDOW = 8
#: 一个年级的道具句少于该数量时放宽到"该年级及以下"。
MIN_GRADE_LINES = 6
#: 释义猜句要求的最短句长。
MIN_GUESS_LINE_LEN = 4
#: 飞花令关键字在诗库中的最少出现句数。
MIN_FEIHUA_LINES = 2
#: 老师没写"最少字数"时的默认值
DEFAULT_CREATE_CHARS = 5
#: 有老师自定义题目时，用它的概率
CUSTOM_PICK_RATE = 0.5

_CN_ONLY_RE = re.compile(r"[^\u4e00-\u9fff]")

#: 内置的诗词创作任务（老师没写创作题时兜底）。
CREATIVE_TASKS: Tuple[Dict[str, object], ...] = (
    {
        "prompt": "春天来了，写一句能看到春天的话（比如花、风、草）。",
        "example": "春风又绿江南岸",
        "keywords": ["春"],
    },
    {
        "prompt": "抬头看月亮，写一句你眼里的月亮。",
        "example": "床前明月光",
        "keywords": ["月"],
    },
    {
        "prompt": "写一句下雨时的样子，用上声音或颜色。",
        "example": "夜来风雨声",
        "keywords": ["雨"],
    },
    {
        "prompt": "写一句山或水的样子，让人一看就想去。",
        "example": "两岸青山相对出",
        "keywords": ["山"],
    },
    {
        "prompt": "写一句和小动物有关的诗，让它动起来。",
        "example": "处处闻啼鸟",
        "keywords": ["鸟"],
    },
    {
        "prompt": "写一句关于家乡或想念的话。",
        "example": "低头思故乡",
        "keywords": ["乡"],
    },
)


class QuestionScheduler:
    """按年级与历史表现挑选下一题。"""

    def __init__(
        self,
        db: Database,
        judge: Optional[JudgeEngine] = None,
        *,
        rng: Optional[random.Random] = None,
    ) -> None:
        self._db = db
        self._judge = judge or JudgeEngine(db)
        self._rng = rng or random.Random()
        self._recent_lines: Deque[int] = deque(maxlen=AVOID_WINDOW)

    # ------------------------------------------------------------ 对外接口
    def next_question(
        self, grade: int, last_type: Optional[str], mode: Optional[str] = None
    ) -> Dict:
        """出下一题。

        ``mode`` 为 ``"auto"``（默认）时在三种背诵题型间轮换；
        指定成某个题型时只出该题型（老师可在界面里锁定）。
        """

        safe_grade = self._clamp_grade(grade)
        hard_mode = self._should_increase_difficulty()
        if mode and mode in QUESTION_TYPES:
            order = [mode]
        else:
            order = self._rotation_order(last_type)

        for question_type in order:
            question = self._build_question(question_type, safe_grade, hard_mode)
            if question is not None:
                if question.poem_line_id:
                    self._recent_lines.append(question.poem_line_id)
                return question.to_dict()

        # 诗库为空等极端情况：给一条可读提示，不让界面崩。
        return Question(
            question_type=QUESTION_JIELONG,
            poem_line_id=0,
            prompt_text="小墨的诗库还没有加载到内容，请检查 data/poems_seed.json。",
            canonical="",
            keywords=[],
            hint="",
            grade=safe_grade,
        ).to_dict()

    def hint_for(self, question: Dict, judge: JudgeResult) -> str:
        """按判题结果给渐进式提示。"""

        q = Question.from_dict(question)
        canonical = q.canonical or q.display_text
        level = max(
            self._hint_level(judge.label, q.attempt),
            int(question.get("hint_level") or 0) + 1,
        )
        level = min(4, level)

        if q.question_type == QUESTION_CREATE:
            summary = self._judge.requirement_summary(question)
            if level >= 3 and canonical:
                return f"小墨提示：照着「{canonical}」的样子写，换个景物就行。"
            if summary:
                return f"小墨提示：{summary}。"
            return "小墨提示：先想一个景物，再说它在做什么。"

        if q.question_type == QUESTION_FEIHUA:
            keyword = q.keyword or judge.keyword or "这个字"
            head = self._first_chars(canonical, 2)
            if judge.label == LABEL_INVALID:
                return f"小墨提示：先想一句带「{keyword}」的诗。"
            if judge.label == LABEL_WRONG:
                return f"小墨提示：句子里要有「{keyword}」这个字。"
            if head:
                return f"小墨提示：试试「{head}」开头的那一句，带上「{keyword}」。"
            return f"小墨提示：换一句带「{keyword}」的诗吧。"

        if not canonical:
            return "小墨提示：先读一遍题目，再慢慢想。"

        if level >= 4:
            return f"这句是「{canonical}」，我们一起读一遍。"

        if level >= 3:
            return f"小墨提示：开头是「{self._first_chars(canonical, 4)}」。"

        keyword = judge.keyword or (q.keywords[0] if q.keywords else "")
        if keyword and level <= 2 and judge.label == LABEL_NEAR:
            return f"小墨提示：关键词是「{keyword}」。"

        return f"小墨提示：开头两个字是「{self._first_chars(canonical, 2)}」。"

    # ------------------------------------------------------------ 题型构建
    def _build_question(
        self, question_type: str, grade: int, hard_mode: bool
    ) -> Optional[Question]:
        # 老师自定义的题目优先（创作题一定优先用老师的）
        custom_questions = self._db.list_custom_questions(
            question_type=question_type, grade=grade, enabled_only=True
        )
        if custom_questions:
            take_custom = (
                question_type == QUESTION_CREATE
                or self._rng.random() < CUSTOM_PICK_RATE
            )
            if take_custom:
                picked = self._rng.choice(custom_questions)
                return self._custom_to_question(picked, grade, hard_mode)

        if question_type == QUESTION_CREATE:
            return self._build_creation(grade, hard_mode)

        lines = self._candidate_lines(grade)
        if not lines:
            return None
        if question_type == QUESTION_JIELONG:
            return self._build_jielong(lines, grade, hard_mode)
        if question_type == QUESTION_GUESS:
            return self._build_guess(lines, grade, hard_mode)
        return self._build_feihua(grade, lines)

    def _custom_to_question(
        self, custom: CustomQuestion, grade: int, hard_mode: bool
    ) -> Question:
        """把老师写的题目转成统一的 Question。"""

        requirement = dict(custom.requirement or {})
        keywords = list(custom.keywords)
        prompt = custom.prompt_text
        hint = custom.hint

        if custom.question_type == QUESTION_CREATE:
            requirement.setdefault("min_chars", DEFAULT_CREATE_CHARS)
            requirement.setdefault("avoid_copy", True)
            summary = self._judge.requirement_summary(
                {"requirement": requirement, "keywords": keywords}
            )
            if summary:
                prompt = f"{prompt}\n（要求：{summary}）"
            hint = hint or summary
        else:
            hint = hint or self._build_hint(custom.answer, keywords)

        return Question(
            question_type=custom.question_type,
            poem_line_id=0,
            prompt_text=prompt,
            canonical=custom.answer,
            keywords=keywords,
            hint=hint,
            title="诗词创作" if custom.question_type == QUESTION_CREATE else "老师出题",
            author="",
            grade=grade,
            display_text=custom.answer,
            source=SOURCE_CUSTOM,
            custom_id=int(custom.id or 0),
            requirement=requirement,
            accepts=list(custom.accepts),
            hint_level=1 if hard_mode else 0,
        )

    def _build_creation(self, grade: int, hard_mode: bool) -> Question:
        """内置创作任务：老师没写创作题时也能玩。"""

        task = self._rng.choice(CREATIVE_TASKS)
        keywords = [str(word) for word in task.get("keywords") or []]
        requirement = {
            "min_chars": DEFAULT_CREATE_CHARS,
            "must_contain": keywords,
            "avoid_copy": True,
        }
        summary = self._judge.requirement_summary(
            {"requirement": requirement, "keywords": keywords}
        )
        prompt = f"{task['prompt']}\n（要求：{summary}）" if summary else str(task["prompt"])
        return Question(
            question_type=QUESTION_CREATE,
            poem_line_id=0,
            prompt_text=prompt,
            canonical=str(task.get("example") or ""),
            keywords=keywords,
            hint=summary,
            title="诗词创作",
            author="",
            grade=grade,
            display_text=str(task.get("example") or ""),
            source=SOURCE_CREATIVE,
            requirement=requirement,
            hint_level=1 if hard_mode else 0,
        )

    def _build_jielong(
        self, lines: Sequence, grade: int, hard_mode: bool
    ) -> Optional[Question]:
        """给上一句，让学生接下一句。"""

        by_poem: Dict[int, List] = {}
        for line in lines:
            by_poem.setdefault(line.poem_id, []).append(line)

        candidates: List[Tuple[object, object]] = []
        for poem_lines in by_poem.values():
            poem_lines.sort(key=lambda item: item.line_index)
            for prev_line, next_line in zip(poem_lines, poem_lines[1:]):
                if next_line.line_index != prev_line.line_index + 1:
                    continue
                candidates.append((prev_line, next_line))
        if not candidates:
            return None

        pairs = self._rank_by_difficulty(
            candidates,
            target=lambda pair: pair[1],
            hard_mode=hard_mode,
        )
        prev_line, next_line = self._rng.choice(pairs)
        keywords = self._judge.keywords_for(next_line.id)
        hint = self._build_hint(next_line.text, keywords)

        prompt = f"我先来上句：「{prev_line.text}」，你接下一句。"
        if hard_mode and hint:
            prompt += f"\n（小提示：{hint}）"

        return Question(
            question_type=QUESTION_JIELONG,
            poem_line_id=next_line.id,
            prompt_text=prompt,
            canonical=next_line.text,
            keywords=keywords,
            hint=hint,
            title=next_line.title,
            author=next_line.author,
            grade=grade,
            line_index=next_line.line_index,
            display_text=next_line.text,
            source_text=prev_line.text,
            hint_level=1 if hard_mode else 0,
        )

    def _build_guess(
        self, lines: Sequence, grade: int, hard_mode: bool
    ) -> Optional[Question]:
        """给画面化释义，让学生猜句子（题型 B，优先读 gloss_cache）。"""

        candidates = [
            line
            for line in lines
            if len(_CN_ONLY_RE.sub("", line.text)) >= MIN_GUESS_LINE_LEN
        ]
        if not candidates:
            return None

        picked = self._rank_by_difficulty(
            candidates, target=lambda line: line, hard_mode=hard_mode
        )
        line = self._rng.choice(picked)

        cached = self._db.get_gloss(line.id)
        if cached:
            gloss, source = cached, "cache"
        else:
            gloss, source = local_gloss(line.text, grade), "local"

        keywords = self._judge.keywords_for(line.id)
        hint = self._build_hint(line.text, keywords)
        prompt = self.guess_prompt(gloss)
        if hard_mode and hint:
            prompt += f"\n（小提示：{hint}）"

        return Question(
            question_type=QUESTION_GUESS,
            poem_line_id=line.id,
            prompt_text=prompt,
            canonical=line.text,
            keywords=keywords,
            hint=hint,
            title=line.title,
            author=line.author,
            grade=grade,
            line_index=line.line_index,
            display_text=line.text,
            gloss=gloss,
            gloss_source=source,
            hint_level=1 if hard_mode else 0,
        )

    def _build_feihua(self, grade: int, lines: Sequence) -> Optional[Question]:
        """飞花令：指定关键字，学生说一句含该字的诗。"""

        keyword_pool: List[Tuple[str, List]] = []
        for keyword in FEIHUA_KEYWORDS:
            hits = [line for line in lines if keyword in line.text]
            if len(hits) >= MIN_FEIHUA_LINES:
                keyword_pool.append((keyword, hits))

        if not keyword_pool:
            # 本年级没有合适的字，放宽到整个诗库。
            all_lines = self._db.all_lines()
            for keyword in FEIHUA_KEYWORDS:
                hits = [line for line in all_lines if keyword in line.text]
                if len(hits) >= MIN_FEIHUA_LINES:
                    keyword_pool.append((keyword, hits))
        if not keyword_pool:
            return None

        fresh_pool = [
            item for item in keyword_pool if not self._recent_keyword_used(item[0])
        ]
        keyword, hits = self._rng.choice(fresh_pool or keyword_pool)
        example = self._rng.choice(hits)
        hint = f"试试「{self._first_chars(example.text, 2)}」开头的那一句。"

        return Question(
            question_type=QUESTION_FEIHUA,
            poem_line_id=example.id,
            prompt_text=f"飞花令！说一句带「{keyword}」的诗句吧。",
            canonical=example.text,
            keywords=[keyword],
            hint=hint,
            title=example.title,
            author=example.author,
            grade=grade,
            line_index=example.line_index,
            display_text=example.text,
            keyword=keyword,
        )

    # -------------------------------------------------------------- 难度控制
    def _candidate_lines(self, grade: int) -> List:
        lines = self._db.lines_for_grade(grade)
        if len(lines) < MIN_GRADE_LINES:
            lines = self._db.lines_up_to_grade(grade)
        if not lines:
            lines = self._db.all_lines()
        return lines

    def _should_increase_difficulty(self) -> bool:
        """近 20 条里 near + wrong 比例过高时提高难度与提示密度。"""

        labels = self._db.recent_labels(RECENT_WINDOW)
        if len(labels) < MIN_LOG_FOR_ADAPT:
            return False
        bad = sum(1 for label in labels if label in {LABEL_NEAR, LABEL_WRONG, LABEL_INVALID})
        return bad / len(labels) > 0.5

    def _rank_by_difficulty(self, candidates: Sequence, *, target, hard_mode: bool) -> List:
        """优先选没出过的句子；难度模式优先关键词多、异文少的句子。"""

        fresh = [
            item
            for item in candidates
            if getattr(target(item), "id", 0) not in self._recent_lines
        ]
        pool = list(fresh or candidates)

        if not hard_mode:
            return pool

        def score(item) -> Tuple[int, int]:
            line = target(item)
            keywords = self._judge.keywords_for(line.id)
            variants = self._judge.variants_for(line.id)
            return (-len(keywords), len(variants))

        ordered = sorted(pool, key=score)
        top_count = max(1, len(ordered) // 3)
        return ordered[:top_count]

    def _rotation_order(self, last_type: Optional[str]) -> List[str]:
        """自动轮换只在背诵类题型之间转，创作由老师主动选。"""

        active = list(RECITE_TYPES)
        if last_type in active:
            index = active.index(last_type)
            return [
                active[(index + 1) % len(active)],
                active[(index + 2) % len(active)],
                active[index],
            ]
        start = self._rng.randrange(len(active))
        return active[start:] + active[:start]

    def _recent_keyword_used(self, keyword: str) -> bool:
        if not self._recent_lines:
            return False
        recent = set(self._recent_lines)
        return any(
            keyword in line.text
            for line in self._db.all_lines()
            if line.id in recent
        )

    # ---------------------------------------------------------------- 工具
    @staticmethod
    def guess_prompt(gloss: str) -> str:
        """题型 B 的题面模板；拿到新释义时可复用来刷新气泡。"""

        return f"听小墨说画面，猜是哪一句：「{gloss}」"

    @staticmethod
    def _clamp_grade(grade: int) -> int:
        try:
            value = int(grade)
        except (TypeError, ValueError):
            return 3
        return max(1, min(6, value))

    @staticmethod
    def _first_chars(text: str, count: int) -> str:
        cleaned = _CN_ONLY_RE.sub("", text or "")
        return cleaned[: max(1, count)]

    @staticmethod
    def _build_hint(text: str, keywords: Sequence[str]) -> str:
        if keywords:
            return keywords[0]
        return _CN_ONLY_RE.sub("", text or "")[:2]

    @staticmethod
    def _hint_level(label: str, attempt: int) -> int:
        base = {LABEL_INVALID: 0, LABEL_NEAR: 1, LABEL_WRONG: 2}.get(label, 1)
        return max(0, min(4, base + max(0, int(attempt) - 1)))

    def offline_feedback(self, judge: JudgeResult, question: Dict) -> str:
        """离线话术（也用于 API 失败后兜底）。"""

        return render_fallback(
            judge.label,
            canonical=judge.canonical or Question.from_dict(question).canonical,
            keyword=judge.keyword,
            hint=judge.hint,
            message_key=judge.message_key,
            rng=self._rng,
        )
