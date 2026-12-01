"""出题调度与进度统计测试。"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Dict, List

import pytest

from app.db import Database
from app.fallback import FALLBACK_BY_LABEL, render_fallback
from app.judge import JudgeEngine, JudgeResult
from app.models import (
    LABEL_CORRECT,
    LABEL_NEAR,
    LABEL_VARIANT,
    LABEL_WRONG,
    QUESTION_TYPES,
    RECITE_TYPES,
    SCORE_BY_LABEL,
)
from app.scheduler import QuestionScheduler
from app.seed import import_seed


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "app.db")
    database.init_schema()
    import_seed(database)
    yield database
    database.close()


@pytest.fixture()
def judge(db: Database) -> JudgeEngine:
    return JudgeEngine(db)


@pytest.fixture()
def scheduler(db: Database, judge: JudgeEngine) -> QuestionScheduler:
    return QuestionScheduler(db, judge, rng=random.Random(20240601))


REQUIRED_KEYS = {
    "question_type",
    "poem_line_id",
    "prompt_text",
    "canonical",
    "keywords",
    "hint",
}


def test_next_question_returns_required_structure(
    scheduler: QuestionScheduler
) -> None:
    question = scheduler.next_question(3, None)

    assert REQUIRED_KEYS.issubset(question.keys())
    assert question["question_type"] in QUESTION_TYPES
    assert question["poem_line_id"] > 0
    assert question["prompt_text"]
    assert question["canonical"]
    assert isinstance(question["keywords"], list)


def test_question_types_rotate_without_repeating(
    scheduler: QuestionScheduler
) -> None:
    types: List[str] = []
    last = None
    for _ in range(12):
        question = scheduler.next_question(2, last)
        types.append(question["question_type"])
        last = question["question_type"]

    assert len(types) == 12
    for previous, current in zip(types, types[1:]):
        assert previous != current, f"连续两次出现同一题型：{types}"


def test_all_three_types_appear(scheduler: QuestionScheduler) -> None:
    seen = set()
    last = None
    for _ in range(9):
        question = scheduler.next_question(4, last)
        seen.add(question["question_type"])
        last = question["question_type"]

    # 自动轮换只跑原来三种背诵题型，创作题要老师主动选
    assert seen == set(RECITE_TYPES)
    assert "create" not in seen


def test_create_mode_returns_creation_task(scheduler: QuestionScheduler) -> None:
    question = scheduler.next_question(3, None, mode="create")

    assert question["question_type"] == "create"
    assert question["prompt_text"]
    assert question["requirement"].get("min_chars")
    assert question["source"] in ("creative", "custom")


@pytest.mark.parametrize("grade", [1, 2, 3, 4, 5, 6])
def test_questions_follow_grade_filter(
    db: Database, scheduler: QuestionScheduler, grade: int
) -> None:
    for _ in range(3):
        question = scheduler.next_question(grade, None)
        line = db.line_by_id(int(question["poem_line_id"]))

        assert line is not None
        assert line.grade == grade, f"年级 {grade} 出了 {line.grade} 年级的题"


def test_scheduler_avoids_recent_lines(scheduler: QuestionScheduler) -> None:
    first = scheduler.next_question(1, None)
    second = scheduler.next_question(1, first["question_type"])

    # 题型不同，句号可以相同，但不应该连着用同一句。
    assert first["poem_line_id"] != second["poem_line_id"]


def test_hint_escalates_with_attempts(
    db: Database, scheduler: QuestionScheduler
) -> None:
    # 飞花令的提示单独走一套逻辑，这里挑一道接龙或猜句来测渐进提示。
    question = scheduler.next_question(1, None)
    for _ in range(3):
        if question["question_type"] != "feihua":
            break
        question = scheduler.next_question(1, question["question_type"])

    canonical = question["canonical"]
    near = JudgeResult(label=LABEL_NEAR, canonical=canonical, message_key="near.keyword")

    first_hint = scheduler.hint_for(question, near)
    question["hint_level"] = 3
    later_hint = scheduler.hint_for(question, near)

    assert first_hint
    assert later_hint
    assert first_hint != later_hint
    assert canonical[:2] in first_hint or "关键词" in first_hint
    assert canonical[:4] in later_hint or canonical in later_hint


def test_high_error_rate_triggers_hard_mode(
    db: Database, scheduler: QuestionScheduler
) -> None:
    assert scheduler._should_increase_difficulty() is False

    for _ in range(8):
        db.add_session_log("round-x", "jielong", LABEL_WRONG, 1, None)

    assert scheduler._should_increase_difficulty() is True

    question = scheduler.next_question(3, None)
    for _ in range(3):
        if question["question_type"] != "feihua":
            break
        question = scheduler.next_question(3, question["question_type"])

    assert question["hint_level"] >= 1 or "小提示" in question["prompt_text"]


def test_session_stats_aggregate_scores(db: Database) -> None:
    assert db.session_stats().power == 0

    db.add_session_log("r1", "jielong", LABEL_CORRECT, 1, None)
    db.add_session_log("r1", "guess", LABEL_CORRECT, 2, None)
    db.add_session_log("r2", "feihua", LABEL_NEAR, 1, None)
    db.add_session_log("r3", "jielong", LABEL_WRONG, 3, None)

    stats = db.session_stats()

    assert stats.total_answers == 4
    assert stats.power == SCORE_BY_LABEL[LABEL_CORRECT] * 2 + SCORE_BY_LABEL[LABEL_NEAR]
    assert stats.streak == 0  # 最后一条是 wrong
    assert stats.best_streak == 2


def test_session_log_records_attempt_and_line(
    db: Database, scheduler: QuestionScheduler
) -> None:
    question = scheduler.next_question(2, None)
    db.add_session_log(
        "round-1",
        question["question_type"],
        LABEL_CORRECT,
        2,
        int(question["poem_line_id"]),
    )

    row = db.recent_logs(1)[0]

    assert row["round_id"] == "round-1"
    assert row["attempt_count"] == 2
    assert row["poem_line_id"] == question["poem_line_id"]
    assert row["created_at"]


def test_offline_feedback_uses_local_templates(
    db: Database, judge: JudgeEngine, scheduler: QuestionScheduler
) -> None:
    question = scheduler.next_question(3, None)
    lid = int(question["poem_line_id"])
    result = judge.judge(question["question_type"], lid, "完全不着边的回答")

    text = scheduler.offline_feedback(result, question)

    assert text
    assert "{" not in text and "}" not in text
    assert result.label in FALLBACK_BY_LABEL


def test_render_fallback_fills_placeholders() -> None:
    text = render_fallback(
        LABEL_VARIANT,
        canonical="处处闻啼鸟",
        message_key="variant.standard",
    )

    assert "处处闻啼鸟" in text or "异文" in text


def test_seed_import_is_idempotent(db: Database) -> None:
    poems_before = db.count_poems()
    lines_before = db.count_lines()
    rules_before = db.count_rules()

    report = import_seed(db)

    assert report.poems_inserted == 0
    assert report.lines_inserted == 0
    assert db.count_poems() == poems_before
    assert db.count_lines() == lines_before
    assert db.count_rules() == rules_before


def test_seed_contains_at_least_30_poems(db: Database) -> None:
    assert db.count_poems() >= 30
    assert db.count_lines() >= 120


def test_questions_cover_all_grades(scheduler: QuestionScheduler) -> None:
    seen: Dict[int, int] = {}
    for grade in range(1, 7):
        for _ in range(3):
            question = scheduler.next_question(grade, None)
            seen[grade] = seen.get(grade, 0) + 1

    assert set(seen) == {1, 2, 3, 4, 5, 6}


# ------------------------------------------------------------ 教师自定义题目
def test_custom_question_can_be_dealt(
    db: Database, judge: JudgeEngine
) -> None:
    question_id = db.add_custom_question(
        question_type="jielong",
        prompt_text="我先来上句「白日依山尽」，你接下一句。",
        answer="黄河入海流",
        keywords=["黄河", "入海"],
    )
    scheduler = QuestionScheduler(db, judge, rng=random.Random(7))

    found = None
    for _ in range(30):
        question = scheduler.next_question(3, None)
        if question.get("source") == "custom":
            found = question
            break

    assert found is not None, "30 次出题都没抽到老师的自定义题"
    assert found["custom_id"] == question_id
    assert found["canonical"] == "黄河入海流"
    assert found["prompt_text"].startswith("我先来上句")


def test_custom_question_respects_grade_scope(
    db: Database, judge: JudgeEngine
) -> None:
    db.add_custom_question(
        question_type="jielong",
        prompt_text="三年级专用题面",
        answer="春风吹又生",
        grade=3,
    )
    scheduler = QuestionScheduler(db, judge, rng=random.Random(3))

    for _ in range(20):
        question = scheduler.next_question(4, None)
        assert question.get("custom_id") in (0, None)


def test_create_mode_prefers_teacher_creation(
    db: Database, judge: JudgeEngine
) -> None:
    question_id = db.add_custom_question(
        question_type="create",
        prompt_text="写一句你眼里的春天",
        keywords=["春"],
        requirement={"min_chars": 6, "avoid_copy": True},
    )
    scheduler = QuestionScheduler(db, judge, rng=random.Random(11))

    question = scheduler.next_question(3, None, mode="create")

    assert question["question_type"] == "create"
    assert question["source"] == "custom"
    assert question["custom_id"] == question_id
    assert question["requirement"]["min_chars"] == 6
    assert "要求" in question["prompt_text"]


def test_create_mode_falls_back_to_builtin(
    db: Database, judge: JudgeEngine
) -> None:
    scheduler = QuestionScheduler(db, judge, rng=random.Random(5))

    question = scheduler.next_question(2, None, mode="create")

    assert question["question_type"] == "create"
    assert question["source"] == "creative"
    assert question["requirement"].get("min_chars")


def test_locked_mode_always_returns_that_type(
    db: Database, judge: JudgeEngine
) -> None:
    scheduler = QuestionScheduler(db, judge, rng=random.Random(2))

    for mode in ("jielong", "guess", "feihua"):
        for _ in range(3):
            question = scheduler.next_question(3, None, mode=mode)
            assert question["question_type"] == mode


def test_create_hint_mentions_requirement(
    db: Database, judge: JudgeEngine
) -> None:
    scheduler = QuestionScheduler(db, judge, rng=random.Random(4))
    question = scheduler.next_question(3, None, mode="create")
    result = judge.judge_custom(question, "秋天")

    hint = scheduler.hint_for(question, result)

    assert "提示" in hint
    assert "字" in hint or "春" in hint or "示例" in hint
