"""SQLite 数据访问层。

应用启动时在 ``~/.shihong_xiaomo/app.db`` 上执行项目书第 5 节的 DDL。
所有 SQL 都集中在本模块，UI 与业务层只调用这里的方法。
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence

from .models import (
    POSITIVE_LABELS,
    SCORE_BY_LABEL,
    CustomQuestion,
    JudgeRule,
    PoemLine,
    SessionStats,
)

#: 项目书第 5 节的建表语句，逐字实现。
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS poems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    grade INTEGER NOT NULL,
    semester TEXT,
    title TEXT NOT NULL,
    author TEXT,
    is_required INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS poem_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    poem_id INTEGER NOT NULL,
    line_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    FOREIGN KEY(poem_id) REFERENCES poems(id)
);

CREATE TABLE IF NOT EXISTS judge_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    poem_line_id INTEGER NOT NULL,
    rule_type TEXT NOT NULL,      -- variant / keyword / exact
    canonical TEXT NOT NULL,
    variants_json TEXT DEFAULT '[]',
    keywords_json TEXT DEFAULT '[]',
    FOREIGN KEY(poem_line_id) REFERENCES poem_lines(id)
);

CREATE TABLE IF NOT EXISTS gloss_cache (
    poem_line_id INTEGER PRIMARY KEY,
    grade INTEGER,
    gloss_text TEXT NOT NULL,
    generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id TEXT NOT NULL,
    question_type TEXT NOT NULL,   -- jielong / guess / feihua / create
    judge_label TEXT NOT NULL,     -- correct / variant / near / wrong / invalid
    attempt_count INTEGER DEFAULT 1,
    poem_line_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_type TEXT NOT NULL,        -- jielong / guess / feihua / create
    grade INTEGER DEFAULT 0,            -- 0 = 所有年级
    prompt_text TEXT NOT NULL,
    answer TEXT DEFAULT '',
    accept_json TEXT DEFAULT '[]',
    keywords_json TEXT DEFAULT '[]',
    hint TEXT DEFAULT '',
    requirement_json TEXT DEFAULT '{}',
    enabled INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);
"""

#: 额外索引，只影响查询速度，不改变表结构。
INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_poems_grade ON poems(grade);
CREATE INDEX IF NOT EXISTS idx_poem_lines_poem ON poem_lines(poem_id, line_index);
CREATE INDEX IF NOT EXISTS idx_poem_lines_text ON poem_lines(text);
CREATE INDEX IF NOT EXISTS idx_judge_rules_line ON judge_rules(poem_line_id);
CREATE INDEX IF NOT EXISTS idx_session_log_id ON session_log(id);
CREATE INDEX IF NOT EXISTS idx_custom_questions_type ON custom_questions(question_type, enabled);
"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


class Database:
    """轻量 SQLite 封装，连接可跨线程复用（内部加锁）。"""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        try:
            self._conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:  # 某些网络盘 / 只读盘上 WAL 不可用
            pass
        #: 每次写入诗句后自增，用于让上层缓存失效。
        self.version: int = 0

    # ------------------------------------------------------------ 生命周期
    def init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.executescript(INDEX_SQL)
            # 老库升级：给 session_log 补一列，记录自定义题目的 id。
            if not self._column_exists("session_log", "custom_question_id"):
                try:
                    self._conn.execute(
                        "ALTER TABLE session_log ADD COLUMN custom_question_id INTEGER"
                    )
                except sqlite3.Error:
                    pass
            self._conn.commit()

    def _column_exists(self, table: str, column: str) -> bool:
        rows = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(str(row[1]) == column for row in rows)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    # --------------------------------------------------------------- 基础
    def _query(self, sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, tuple(params)).fetchall())

    def _query_one(self, sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchone()

    def _execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self._lock:
            cursor = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return int(cursor.lastrowid or 0)

    # ---------------------------------------------------------------- 诗库
    def count_poems(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS c FROM poems")
        return int(row["c"]) if row else 0

    def count_lines(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS c FROM poem_lines")
        return int(row["c"]) if row else 0

    def find_poem(
        self, title: str, author: str = "", grade: Optional[int] = None
    ) -> Optional[sqlite3.Row]:
        sql = "SELECT * FROM poems WHERE title = ?"
        params: List[Any] = [title]
        if author:
            sql += " AND IFNULL(author, '') = ?"
            params.append(author)
        if grade is not None:
            sql += " AND grade = ?"
            params.append(int(grade))
        sql += " ORDER BY id LIMIT 1"
        return self._query_one(sql, params)

    def insert_poem(
        self,
        grade: int,
        title: str,
        author: str = "",
        semester: str = "",
        is_required: bool = True,
    ) -> int:
        return self._execute(
            "INSERT INTO poems (grade, semester, title, author, is_required) "
            "VALUES (?, ?, ?, ?, ?)",
            (int(grade), semester or "", title, author or "", 1 if is_required else 0),
        )

    def update_poem(
        self,
        poem_id: int,
        *,
        grade: Optional[int] = None,
        semester: Optional[str] = None,
        author: Optional[str] = None,
    ) -> None:
        fields: List[str] = []
        params: List[Any] = []
        if grade is not None:
            fields.append("grade = ?")
            params.append(int(grade))
        if semester is not None:
            fields.append("semester = ?")
            params.append(semester)
        if author is not None:
            fields.append("author = ?")
            params.append(author)
        if not fields:
            return
        params.append(int(poem_id))
        self._execute(f"UPDATE poems SET {', '.join(fields)} WHERE id = ?", params)

    def get_poem(self, poem_id: int) -> Optional[sqlite3.Row]:
        return self._query_one("SELECT * FROM poems WHERE id = ?", (int(poem_id),))

    # ---------------------------------------------------------------- 诗句
    def find_line(self, poem_id: int, line_index: int) -> Optional[sqlite3.Row]:
        return self._query_one(
            "SELECT * FROM poem_lines WHERE poem_id = ? AND line_index = ?",
            (int(poem_id), int(line_index)),
        )

    def find_line_by_title(self, title: str, line_index: int) -> Optional[sqlite3.Row]:
        """按 ``title + line_index`` 判重（项目书要求）。"""

        return self._query_one(
            "SELECT l.* FROM poem_lines l JOIN poems p ON p.id = l.poem_id "
            "WHERE p.title = ? AND l.line_index = ? LIMIT 1",
            (title, int(line_index)),
        )

    def insert_line(self, poem_id: int, line_index: int, text: str) -> int:
        line_id = self._execute(
            "INSERT INTO poem_lines (poem_id, line_index, text) VALUES (?, ?, ?)",
            (int(poem_id), int(line_index), text),
        )
        self.version += 1
        return line_id

    def update_line_text(self, line_id: int, text: str) -> None:
        self._execute(
            "UPDATE poem_lines SET text = ? WHERE id = ?", (text, int(line_id))
        )
        self.version += 1

    def line_by_id(self, line_id: int) -> Optional[PoemLine]:
        row = self._query_one(
            "SELECT l.id, l.poem_id, l.line_index, l.text, "
            "p.grade, p.title, p.author "
            "FROM poem_lines l JOIN poems p ON p.id = l.poem_id WHERE l.id = ?",
            (int(line_id),),
        )
        if row is None:
            return None
        return PoemLine(
            id=int(row["id"]),
            poem_id=int(row["poem_id"]),
            line_index=int(row["line_index"]),
            text=str(row["text"]),
            grade=int(row["grade"] or 0),
            title=str(row["title"] or ""),
            author=str(row["author"] or ""),
        )

    def lines_for_poem(self, poem_id: int) -> List[PoemLine]:
        rows = self._query(
            "SELECT l.id, l.poem_id, l.line_index, l.text, p.grade, p.title, p.author "
            "FROM poem_lines l JOIN poems p ON p.id = l.poem_id "
            "WHERE l.poem_id = ? ORDER BY l.line_index",
            (int(poem_id),),
        )
        return [self._row_to_line(row) for row in rows]

    def lines_for_grade(self, grade: int) -> List[PoemLine]:
        rows = self._query(
            "SELECT l.id, l.poem_id, l.line_index, l.text, p.grade, p.title, p.author "
            "FROM poem_lines l JOIN poems p ON p.id = l.poem_id "
            "WHERE p.grade = ? ORDER BY p.id, l.line_index",
            (int(grade),),
        )
        return [self._row_to_line(row) for row in rows]

    def lines_up_to_grade(self, grade: int) -> List[PoemLine]:
        rows = self._query(
            "SELECT l.id, l.poem_id, l.line_index, l.text, p.grade, p.title, p.author "
            "FROM poem_lines l JOIN poems p ON p.id = l.poem_id "
            "WHERE p.grade <= ? ORDER BY p.grade, p.id, l.line_index",
            (int(grade),),
        )
        return [self._row_to_line(row) for row in rows]

    def all_lines(self) -> List[PoemLine]:
        rows = self._query(
            "SELECT l.id, l.poem_id, l.line_index, l.text, p.grade, p.title, p.author "
            "FROM poem_lines l JOIN poems p ON p.id = l.poem_id "
            "ORDER BY p.id, l.line_index"
        )
        return [self._row_to_line(row) for row in rows]

    def all_line_texts(self) -> List[str]:
        rows = self._query("SELECT text FROM poem_lines")
        return [str(row["text"]) for row in rows]

    @staticmethod
    def _row_to_line(row: sqlite3.Row) -> PoemLine:
        return PoemLine(
            id=int(row["id"]),
            poem_id=int(row["poem_id"]),
            line_index=int(row["line_index"]),
            text=str(row["text"]),
            grade=int(row["grade"] or 0),
            title=str(row["title"] or ""),
            author=str(row["author"] or ""),
        )

    # ------------------------------------------------------------ 判题规则
    def replace_rules(self, poem_line_id: int, rules: Iterable[JudgeRule]) -> int:
        """先删后插，保证种子导入可重复执行。"""

        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM judge_rules WHERE poem_line_id = ?", (int(poem_line_id),)
            )
            written = 0
            for rule in rules:
                conn.execute(
                    "INSERT INTO judge_rules "
                    "(poem_line_id, rule_type, canonical, variants_json, keywords_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        int(poem_line_id),
                        rule.rule_type,
                        rule.canonical,
                        _dump_json(rule.variants),
                        _dump_json(rule.keywords),
                    ),
                )
                written += 1
            return written

    def rules_for_line(self, poem_line_id: int) -> List[JudgeRule]:
        rows = self._query(
            "SELECT * FROM judge_rules WHERE poem_line_id = ? ORDER BY "
            "CASE rule_type WHEN 'exact' THEN 0 WHEN 'variant' THEN 1 ELSE 2 END, id",
            (int(poem_line_id),),
        )
        return [self._row_to_rule(row) for row in rows]

    def all_rules(self) -> Dict[int, List[JudgeRule]]:
        rows = self._query("SELECT * FROM judge_rules ORDER BY id")
        grouped: Dict[int, List[JudgeRule]] = {}
        for row in rows:
            grouped.setdefault(int(row["poem_line_id"]), []).append(
                self._row_to_rule(row)
            )
        return grouped

    def count_rules(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS c FROM judge_rules")
        return int(row["c"]) if row else 0

    @staticmethod
    def _row_to_rule(row: sqlite3.Row) -> JudgeRule:
        return JudgeRule(
            id=int(row["id"]),
            poem_line_id=int(row["poem_line_id"]),
            rule_type=str(row["rule_type"]),
            canonical=str(row["canonical"]),
            variants=tuple(_load_json_list(row["variants_json"])),
            keywords=tuple(_load_json_list(row["keywords_json"])),
        )

    # ------------------------------------------------------------ 释义缓存
    def get_gloss(self, poem_line_id: int) -> Optional[str]:
        row = self._query_one(
            "SELECT gloss_text FROM gloss_cache WHERE poem_line_id = ?",
            (int(poem_line_id),),
        )
        if row is None:
            return None
        text = str(row["gloss_text"] or "").strip()
        return text or None

    def save_gloss(self, poem_line_id: int, grade: int, text: str) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._execute(
            "INSERT INTO gloss_cache (poem_line_id, grade, gloss_text, generated_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(poem_line_id) DO UPDATE SET "
            "grade = excluded.grade, gloss_text = excluded.gloss_text, "
            "generated_at = excluded.generated_at",
            (int(poem_line_id), int(grade), cleaned, now_iso()),
        )

    # ------------------------------------------------------------ 会话日志
    def add_session_log(
        self,
        round_id: str,
        question_type: str,
        judge_label: str,
        attempt_count: int = 1,
        poem_line_id: Optional[int] = None,
        custom_question_id: Optional[int] = None,
    ) -> int:
        return self._execute(
            "INSERT INTO session_log "
            "(round_id, question_type, judge_label, attempt_count, poem_line_id, "
            "custom_question_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                str(round_id),
                str(question_type),
                str(judge_label),
                int(attempt_count),
                int(poem_line_id) if poem_line_id else None,
                int(custom_question_id) if custom_question_id else None,
                now_iso(),
            ),
        )

    # -------------------------------------------------------- 教师自定义题目
    def add_custom_question(
        self,
        question_type: str,
        prompt_text: str,
        answer: str = "",
        *,
        accepts: Iterable[str] = (),
        keywords: Iterable[str] = (),
        hint: str = "",
        grade: int = 0,
        requirement: Optional[Dict[str, Any]] = None,
        enabled: bool = True,
    ) -> int:
        return self._execute(
            "INSERT INTO custom_questions "
            "(question_type, grade, prompt_text, answer, accept_json, keywords_json, "
            "hint, requirement_json, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(question_type),
                int(grade or 0),
                str(prompt_text).strip(),
                str(answer or "").strip(),
                _dump_json(accepts),
                _dump_json(keywords),
                str(hint or "").strip(),
                _dump_json_obj(requirement or {}),
                1 if enabled else 0,
                now_iso(),
            ),
        )

    def update_custom_question(
        self,
        question_id: int,
        *,
        question_type: str,
        prompt_text: str,
        answer: str = "",
        accepts: Iterable[str] = (),
        keywords: Iterable[str] = (),
        hint: str = "",
        grade: int = 0,
        requirement: Optional[Dict[str, Any]] = None,
        enabled: bool = True,
    ) -> None:
        self._execute(
            "UPDATE custom_questions SET question_type = ?, grade = ?, prompt_text = ?, "
            "answer = ?, accept_json = ?, keywords_json = ?, hint = ?, "
            "requirement_json = ?, enabled = ? WHERE id = ?",
            (
                str(question_type),
                int(grade or 0),
                str(prompt_text).strip(),
                str(answer or "").strip(),
                _dump_json(accepts),
                _dump_json(keywords),
                str(hint or "").strip(),
                _dump_json_obj(requirement or {}),
                1 if enabled else 0,
                int(question_id),
            ),
        )

    def delete_custom_question(self, question_id: int) -> None:
        self._execute(
            "DELETE FROM custom_questions WHERE id = ?", (int(question_id),)
        )

    def get_custom_question(self, question_id: int) -> Optional[CustomQuestion]:
        row = self._query_one(
            "SELECT * FROM custom_questions WHERE id = ?", (int(question_id),)
        )
        return self._row_to_custom(row) if row is not None else None

    def list_custom_questions(
        self,
        *,
        question_type: Optional[str] = None,
        grade: Optional[int] = None,
        enabled_only: bool = False,
    ) -> List[CustomQuestion]:
        sql = "SELECT * FROM custom_questions WHERE 1 = 1"
        params: List[Any] = []
        if question_type:
            sql += " AND question_type = ?"
            params.append(question_type)
        if grade is not None:
            sql += " AND (grade = 0 OR grade = ?)"
            params.append(int(grade))
        if enabled_only:
            sql += " AND enabled = 1"
        sql += " ORDER BY id DESC"
        return [self._row_to_custom(row) for row in self._query(sql, params)]

    def count_custom_questions(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS c FROM custom_questions")
        return int(row["c"]) if row else 0

    @staticmethod
    def _row_to_custom(row: sqlite3.Row) -> CustomQuestion:
        return CustomQuestion(
            id=int(row["id"]),
            question_type=str(row["question_type"]),
            prompt_text=str(row["prompt_text"]),
            answer=str(row["answer"] or ""),
            accepts=tuple(_load_json_list(row["accept_json"])),
            keywords=tuple(_load_json_list(row["keywords_json"])),
            hint=str(row["hint"] or ""),
            grade=int(row["grade"] or 0),
            requirement=_load_json_obj(row["requirement_json"]),
            enabled=bool(row["enabled"]),
            created_at=str(row["created_at"] or ""),
        )

    def recent_logs(self, limit: int = 20) -> List[sqlite3.Row]:
        return self._query(
            "SELECT * FROM session_log ORDER BY id DESC LIMIT ?", (int(limit),)
        )

    def recent_labels(self, limit: int = 20) -> List[str]:
        return [str(row["judge_label"]) for row in self.recent_logs(limit)]

    def count_session_logs(self) -> int:
        row = self._query_one("SELECT COUNT(*) AS c FROM session_log")
        return int(row["c"]) if row else 0

    def session_stats(self) -> SessionStats:
        """从 session_log 聚合诗力值与连对，天然跨启动保留。"""

        rows = self._query("SELECT judge_label FROM session_log ORDER BY id")
        labels = [str(row["judge_label"]) for row in rows]
        power = sum(SCORE_BY_LABEL.get(label, 0) for label in labels)

        streak = 0
        for label in reversed(labels):
            if label in POSITIVE_LABELS:
                streak += 1
            else:
                break

        best = 0
        current = 0
        for label in labels:
            if label in POSITIVE_LABELS:
                current += 1
                best = max(best, current)
            else:
                current = 0
        return SessionStats(
            power=power,
            streak=streak,
            best_streak=best,
            total_answers=len(labels),
        )


def _dump_json(values: Iterable[str]) -> str:
    import json

    return json.dumps([str(v) for v in values], ensure_ascii=False)


def _dump_json_obj(value: Dict[str, Any]) -> str:
    import json

    return json.dumps(dict(value or {}), ensure_ascii=False)


def _load_json_obj(raw: Any) -> Dict[str, Any]:
    import json

    if raw is None:
        return {}
    text = str(raw).strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    return dict(data) if isinstance(data, dict) else {}


def _load_json_list(raw: Any) -> List[str]:
    import json

    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    if isinstance(data, list):
        return [str(item) for item in data if str(item).strip()]
    return []
