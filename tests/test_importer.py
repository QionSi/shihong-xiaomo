"""老师导入诗词的解析与落库测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.db import Database
from app.importer import (
    parse_poem_text,
    import_from_text,
    read_text_file,
)
from app.seed import import_seed


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "app.db")
    database.init_schema()
    yield database
    database.close()


SAMPLE = """标题：春游
作者：王维
年级：3
诗句：春风吹又生
诗句：野火烧不尽

标题：小池
作者：杨万里
年级：2
诗句：小荷才露尖尖角；早有蜻蜓立上头
"""


def test_parse_text_two_poems() -> None:
    result = parse_poem_text(SAMPLE)

    assert result.ok
    assert len(result.poems) == 2
    first, second = result.poems
    assert first["title"] == "春游"
    assert first["author"] == "王维"
    assert first["grade"] == 3
    assert first["lines"] == ["春风吹又生", "野火烧不尽"]
    # 分号会被拆成两句
    assert second["lines"] == ["小荷才露尖尖角", "早有蜻蜓立上头"]


def test_parse_text_without_grade_uses_default_and_warns() -> None:
    result = parse_poem_text("标题：无题\n诗句：一句诗\n")

    assert result.poems
    assert result.poems[0]["grade"] == 3
    assert any("没写年级" in item for item in result.warnings)


def test_parse_text_without_title_reports_error() -> None:
    result = parse_poem_text("诗句：孤零零的一句\n")

    assert not result.poems
    assert any("标题" in item for item in result.errors)


def test_parse_text_without_lines_reports_error() -> None:
    result = parse_poem_text("标题：空诗\n作者：某人\n")

    assert not result.poems
    assert any("诗句" in item for item in result.errors)


def test_parse_plain_lines_without_labels() -> None:
    result = parse_poem_text("标题：山行\n远上寒山石径斜\n白云生处有人家\n")

    assert result.ok
    assert result.poems[0]["lines"] == ["远上寒山石径斜", "白云生处有人家"]


def test_parse_json_payload() -> None:
    payload = '{"poems": [{"title": "静夜思", "author": "李白", "grade": 1, "lines": ["床前明月光", "疑是地上霜"]}]}'

    result = parse_poem_text(payload)

    assert result.ok
    assert result.poems[0]["grade"] == 1
    assert len(result.poems[0]["lines"]) == 2


def test_parse_invalid_json_reports_error() -> None:
    result = parse_poem_text("{这不是 json}")

    assert not result.poems
    assert result.errors


def test_empty_input_reports_error() -> None:
    result = parse_poem_text("   ")

    assert not result.poems
    assert result.errors


def test_import_from_text_writes_poems(db: Database) -> None:
    parsed, report = import_from_text(db, SAMPLE)

    assert parsed.ok
    assert report.poems_inserted == 2
    assert report.lines_inserted == 4
    assert db.count_poems() == 2

    row = db.find_poem("春游", "王维", 3)
    assert row is not None
    lines = db.lines_for_poem(int(row["id"]))
    assert [line.text for line in lines] == ["春风吹又生", "野火烧不尽"]
    # 每句都要有判题规则，导入后立刻能出题
    assert db.rules_for_line(lines[0].id)


def test_import_twice_is_idempotent(db: Database) -> None:
    import_from_text(db, SAMPLE)
    before = db.count_lines()

    _parsed, report = import_from_text(db, SAMPLE)

    assert db.count_lines() == before
    assert report.lines_inserted == 0
    assert report.lines_existing == 4


def test_imported_poem_is_available_by_grade(db: Database) -> None:
    import_from_text(db, SAMPLE)

    grade3 = db.lines_for_grade(3)

    assert any(line.text == "春风吹又生" for line in grade3)


def test_import_with_seed_json_does_not_break_seed_count(db: Database) -> None:
    import_seed(db)
    base = db.count_lines()

    import_from_text(db, SAMPLE)

    assert db.count_lines() == base + 4


def test_read_text_file_supports_gbk(tmp_path: Path) -> None:
    path = tmp_path / "gbk.txt"
    path.write_bytes(SAMPLE.encode("gbk"))

    text = read_text_file(path)

    assert "春游" in text
