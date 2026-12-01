"""老师导入诗词：文本 / JSON 解析。

文本格式（每个字段一行，多首诗之间空一行；顺序随意）：

```
标题：春江花月夜
作者：张若虚
年级：5
诗句：春江潮水连海平
诗句：海上明月共潮生
```

也支持一段里直接写诗句（没写「诗句：」的行会当成诗句），
以及直接把种子 JSON 粘进来（以 ``[`` 或 ``{`` 开头时按 JSON 解析）。

解析只做清洗与校验，写库交给 :func:`app.seed.import_poems`。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .db import Database
from .seed import SeedReport, import_poems

#: 字段别名 -> 内部键
_FIELD_ALIASES: Dict[str, str] = {
    "标题": "title",
    "题目": "title",
    "诗名": "title",
    "title": "title",
    "作者": "author",
    "author": "author",
    "年级": "grade",
    "grade": "grade",
    "学期": "semester",
    "semester": "semester",
    "诗句": "lines",
    "句子": "lines",
    "lines": "lines",
}

#: 没写年级时按三年级处理
DEFAULT_GRADE = 3


@dataclass
class ParseResult:
    """一次解析的结果，界面会把它展示给老师确认。"""

    poems: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.poems) and not self.errors

    @property
    def summary(self) -> str:
        total_lines = sum(len(poem.get("lines") or []) for poem in self.poems)
        return f"识别到 {len(self.poems)} 首，共 {total_lines} 句"


def _normalize_key(text: str) -> str:
    return text.strip().lower()


def _split_kv(line: str) -> Tuple[str, str] | None:
    for mark in ("：", ":"):
        if mark in line:
            key, _, value = line.partition(mark)
            alias = _FIELD_ALIASES.get(_normalize_key(key))
            if alias:
                return alias, value.strip()
            return None
    return None


def _parse_grade(raw: str, position: int, warnings: List[str]) -> int:
    text = (raw or "").strip()
    digits = "".join(char for char in text if char.isdigit())
    if not digits:
        warnings.append(f"第 {position} 首的年级「{text}」看不懂，按 {DEFAULT_GRADE} 年级处理。")
        return DEFAULT_GRADE
    grade = int(digits)
    if grade < 1 or grade > 6:
        warnings.append(f"第 {position} 首的年级「{text}」超出 1–6，按 {DEFAULT_GRADE} 年级处理。")
        return DEFAULT_GRADE
    return grade


def _clean_line(text: str) -> str:
    cleaned = text.strip().strip("　")
    for prefix in ("-", "*", "·", "○", "●", "—"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    return cleaned


def _clean_lines(raw_lines: List[str]) -> List[str]:
    result: List[str] = []
    for raw in raw_lines:
        for piece in raw.replace("|", "；").split("；"):
            for chunk in piece.split(";"):
                cleaned = _clean_line(chunk)
                if cleaned:
                    result.append(cleaned)
    return result


def _parse_blocks(text: str) -> ParseResult:
    result = ParseResult()
    blocks: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {}
    position = 0

    def flush() -> None:
        nonlocal current, position
        if not current:
            return
        position += 1
        title = str(current.get("title") or "").strip()
        raw_lines: List[str] = current.get("lines") or []
        lines = _clean_lines(raw_lines)
        if not title:
            result.errors.append(f"第 {position} 段缺少「标题：」。")
            current = {}
            return
        if not lines:
            result.errors.append(f"《{title}》没有诗句内容。")
            current = {}
            return
        grade_raw = str(current.get("grade") or "")
        grade = _parse_grade(grade_raw, position, result.warnings) if grade_raw else DEFAULT_GRADE
        if not grade_raw:
            result.warnings.append(f"《{title}》没写年级，按 {grade} 年级处理。")
        blocks.append(
            {
                "title": title,
                "author": str(current.get("author") or "").strip(),
                "semester": str(current.get("semester") or "").strip(),
                "grade": grade,
                "lines": lines,
            }
        )
        current = {}

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            # 空行：如果这一段已经有标题，就当段落结束
            if current.get("title"):
                flush()
            continue
        kv = _split_kv(stripped)
        if kv is not None:
            key, value = kv
            if key == "title" and current.get("title"):
                flush()
            if key == "lines":
                current.setdefault("lines", []).append(value)
            else:
                current[key] = value
            continue
        # 其它行：当作诗句
        current.setdefault("lines", []).append(stripped)

    flush()
    result.poems = blocks
    return result


def _parse_json(text: str) -> ParseResult:
    result = ParseResult()
    try:
        data = json.loads(text)
    except ValueError as exc:
        result.errors.append(f"JSON 格式不对：{exc}")
        return result
    poems = data.get("poems") if isinstance(data, dict) else data
    if not isinstance(poems, list):
        result.errors.append("JSON 里需要一个诗词数组。")
        return result
    for index, item in enumerate(poems, start=1):
        if not isinstance(item, dict):
            result.errors.append(f"第 {index} 项不是对象，已跳过。")
            continue
        title = str(item.get("title") or "").strip()
        lines = [str(line).strip() for line in item.get("lines") or [] if str(line).strip()]
        if not title or not lines:
            result.errors.append(f"第 {index} 项缺少标题或诗句，已跳过。")
            continue
        grade_raw = str(item.get("grade") or "")
        grade = _parse_grade(grade_raw, index, result.warnings) if grade_raw else DEFAULT_GRADE
        poem: Dict[str, Any] = {
            "title": title,
            "author": str(item.get("author") or "").strip(),
            "semester": str(item.get("semester") or "").strip(),
            "grade": grade,
            "lines": lines,
        }
        for extra in ("keywords", "variants"):
            if isinstance(item.get(extra), dict):
                poem[extra] = item[extra]
        result.poems.append(poem)
    return result


def parse_poem_text(text: str) -> ParseResult:
    """解析老师粘贴的内容，自动区分 JSON 与「标题：」文本。"""

    stripped = (text or "").strip()
    if not stripped:
        result = ParseResult()
        result.errors.append("内容还是空的，先把诗词粘贴进来。")
        return result
    if stripped[0] in "[{":
        return _parse_json(stripped)
    return _parse_blocks(stripped)


def read_text_file(path: Path | str) -> str:
    """读老师给的 .txt / .json，兼容 UTF-8 与 GBK。"""

    file_path = Path(path).expanduser()
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return file_path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return file_path.read_text(encoding="utf-8", errors="replace")


def import_from_text(
    db: Database, text: str
) -> Tuple[ParseResult, SeedReport]:
    """解析并写库，返回两份结果供界面展示。"""

    parsed = parse_poem_text(text)
    if not parsed.poems:
        return parsed, SeedReport(skipped=True)
    report = import_poems(db, parsed.poems)
    return parsed, report


def import_from_file(
    db: Database, path: Path | str
) -> Tuple[ParseResult, SeedReport]:
    return import_from_text(db, read_text_file(path))
