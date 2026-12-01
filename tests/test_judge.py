"""判题引擎测试：覆盖精确、异文、接近、错误、空输入与飞花令。"""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import pytest

from app.db import Database
from app.judge import JudgeEngine, normalize
from app.models import (
    LABEL_CORRECT,
    LABEL_INVALID,
    LABEL_NEAR,
    LABEL_VARIANT,
    LABEL_WRONG,
    QUESTION_CREATE,
    QUESTION_FEIHUA,
    QUESTION_GUESS,
    QUESTION_JIELONG,
)
from app.seed import import_seed


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "app.db")
    database.init_schema()
    import_seed(database)
    yield database
    database.close()


@pytest.fixture()
def engine(db: Database) -> JudgeEngine:
    return JudgeEngine(db)


def line_id(db: Database, title: str, index: int) -> int:
    row = db.find_line_by_title(title, index)
    assert row is not None, f"找不到诗句：{title} 第 {index} 句"
    return int(row["id"])


# --------------------------------------------------------------- 归一化
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("床前明月光", "床前明月光"),
        ("床前 明月光。", "床前明月光"),
        ("“床前明月光”", "床前明月光"),
        ("床前，明月光！", "床前明月光"),
        ("  ", ""),
        ("", ""),
        ("ＡＢ", "ab"),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


# --------------------------------------------------------------- 三层判定
def test_exact_match(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_JIELONG, lid, "床前明月光")

    assert result.label == LABEL_CORRECT
    assert result.matched_rule == "exact"
    assert result.message_key == "correct.exact"
    assert result.canonical == "床前明月光"


def test_exact_match_ignores_spaces_and_punctuation(
    engine: JudgeEngine, db: Database
) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_JIELONG, lid, " 床前 明月光。")

    assert result.label == LABEL_CORRECT


def test_variant_match(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "春晓", 2)  # 处处闻啼鸟
    result = engine.judge(QUESTION_JIELONG, lid, "处处闻蹄鸟")

    assert result.label == LABEL_VARIANT
    assert result.matched_rule == "variant"
    assert result.message_key == "variant.standard"
    assert result.canonical == "处处闻啼鸟"


def test_near_by_keyword(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_JIELONG, lid, "床前明月")

    assert result.label == LABEL_NEAR
    assert result.matched_rule in {"keyword", "partial"}
    assert result.keyword


def test_near_by_partial(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "咏鹅", 3)  # 白毛浮绿水
    result = engine.judge(QUESTION_JIELONG, lid, "毛浮")

    assert result.label == LABEL_NEAR
    assert result.matched_rule == "partial"


def test_wrong_answer(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_JIELONG, lid, "月亮真圆啊")

    assert result.label == LABEL_WRONG
    assert result.matched_rule is None
    assert result.message_key == "wrong.hint"
    assert result.hint


def test_empty_answer_is_invalid(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    for answer in ("", "   ", "，。！"):
        result = engine.judge(QUESTION_JIELONG, lid, answer)
        assert result.label == LABEL_INVALID
        assert result.message_key == "invalid.empty"


def test_judgement_is_reproducible(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    labels = {engine.judge(QUESTION_JIELONG, lid, "床前明月光").label for _ in range(3)}

    assert labels == {LABEL_CORRECT}


def test_guess_question_uses_same_rules(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "春晓", 1)
    assert engine.judge(QUESTION_GUESS, lid, "春眠不觉晓").label == LABEL_CORRECT
    assert engine.judge(QUESTION_GUESS, lid, "春眠").label == LABEL_NEAR


# --------------------------------------------------------------- 飞花令
def test_feihua_correct_when_line_in_library(
    engine: JudgeEngine, db: Database
) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_FEIHUA, lid, "举头望明月", keyword="月")

    assert result.label == LABEL_CORRECT
    assert result.matched_rule == "library"
    assert result.message_key == "feihua.correct"


def test_feihua_near_when_not_in_library(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_FEIHUA, lid, "月亮像小船", keyword="月")

    assert result.label == LABEL_NEAR
    assert result.message_key == "feihua.not_in_library"
    assert "换一句" in result.hint


def test_feihua_wrong_without_keyword(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_FEIHUA, lid, "举头望明月", keyword="花")

    assert result.label == LABEL_WRONG
    assert result.message_key == "feihua.missing_keyword"


def test_feihua_empty_is_invalid(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 1)
    result = engine.judge(QUESTION_FEIHUA, lid, "", keyword="月")

    assert result.label == LABEL_INVALID


# --------------------------------------------------------------- 规则读取
def test_rules_are_seeded_for_every_line(db: Database) -> None:
    assert db.count_lines() > 0
    for line in db.all_lines():
        rules = db.rules_for_line(line.id)
        assert rules, f"诗句缺少判题规则：{line.text}"
        assert any(rule.rule_type == "exact" for rule in rules)


def test_engine_exposes_rules(engine: JudgeEngine, db: Database) -> None:
    lid = line_id(db, "静夜思", 3)

    assert engine.canonical_for(lid) == "举头望明月"
    assert engine.keywords_for(lid)
    assert all(len(keyword) >= 2 for keyword in engine.keywords_for(lid))
    assert isinstance(engine.variants_for(lid), list)


# ------------------------------------------------- 教师自定义题（背诵类）
def _custom_recite() -> Dict[str, object]:
    return {
        "question_type": QUESTION_JIELONG,
        "canonical": "白日依山尽",
        "keywords": ["白日", "依山"],
        "accepts": ["白日依山近"],
        "requirement": {},
    }


def test_custom_recite_exact(engine: JudgeEngine) -> None:
    result = engine.judge_custom(_custom_recite(), "白日依山尽")

    assert result.label == LABEL_CORRECT
    assert result.matched_rule == "exact"


def test_custom_recite_variant(engine: JudgeEngine) -> None:
    result = engine.judge_custom(_custom_recite(), "白日依山近")

    assert result.label == LABEL_VARIANT
    assert result.matched_rule == "variant"


def test_custom_recite_near_and_wrong(engine: JudgeEngine) -> None:
    near = engine.judge_custom(_custom_recite(), "白日")
    wrong = engine.judge_custom(_custom_recite(), "黄河入海流")
    invalid = engine.judge_custom(_custom_recite(), "")

    assert near.label == LABEL_NEAR
    assert wrong.label == LABEL_WRONG
    assert invalid.label == LABEL_INVALID


def test_custom_feihua_requires_keyword(engine: JudgeEngine) -> None:
    question = {
        "question_type": QUESTION_FEIHUA,
        "canonical": "举头望明月",
        "keywords": ["月"],
        "accepts": [],
        "requirement": {},
    }
    result = engine.judge_custom(question, "春眠不觉晓")

    assert result.label == LABEL_WRONG
    assert result.message_key == "feihua.missing_keyword"


# ------------------------------------------------- 教师自定义题（创作类）
def _custom_create() -> Dict[str, object]:
    return {
        "question_type": QUESTION_CREATE,
        "canonical": "春风又绿江南岸",
        "keywords": [],
        "accepts": [],
        "requirement": {"min_chars": 5, "must_contain": ["春"], "avoid_copy": True},
    }


def test_custom_create_pass(engine: JudgeEngine) -> None:
    result = engine.judge_custom(_custom_create(), "春水轻轻拍石岸")

    assert result.label == LABEL_CORRECT
    assert result.message_key == "create.pass"


def test_custom_create_too_short_is_near(engine: JudgeEngine) -> None:
    # 有「春」但不足 5 个字：两条要求只满足一条
    result = engine.judge_custom(_custom_create(), "春水")

    assert result.label == LABEL_NEAR
    assert result.message_key == "create.near"
    assert "5" in result.hint


def test_custom_create_all_failed_is_wrong(engine: JudgeEngine) -> None:
    result = engine.judge_custom(_custom_create(), "秋天")

    assert result.label == LABEL_WRONG
    assert result.message_key == "create.rework"


def test_custom_create_copied_example_is_near(engine: JudgeEngine) -> None:
    result = engine.judge_custom(_custom_create(), "春风又绿江南岸")

    assert result.label == LABEL_NEAR
    assert "示例" in result.hint


def test_custom_create_without_requirement_always_passes(
    engine: JudgeEngine,
) -> None:
    question = {
        "question_type": QUESTION_CREATE,
        "canonical": "",
        "keywords": [],
        "accepts": [],
        "requirement": {"min_chars": 0, "avoid_copy": False},
    }
    result = engine.judge_custom(question, "我想写一句")

    assert result.label == LABEL_CORRECT


def test_requirement_summary_is_human_readable(engine: JudgeEngine) -> None:
    summary = engine.requirement_summary(_custom_create())

    assert "5" in summary
    assert "春" in summary
    assert "示例" in summary
