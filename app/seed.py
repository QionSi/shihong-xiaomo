"""种子数据导入。

* 读取 ``data/poems_seed.json``；
* 按 ``title + line_index`` 判重，可重复执行；
* 为每句生成 ``judge_rules``（canonical / keywords / 常见异文）。
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .db import Database
from .models import JudgeRule

SEED_FILE_NAME = "poems_seed.json"

#: 常见古诗意象词，用于给判题规则挑"像词"的关键词。
CURATED_KEYWORDS: Tuple[str, ...] = (
    "明月", "月光", "床前", "地上", "故乡", "举头", "低头", "霜",
    "春眠", "春风", "啼鸟", "夜来", "风雨", "花落", "不觉晓",
    "白日", "黄河", "海流", "千里", "更上", "一层楼", "依山", "入海",
    "青山", "白云", "夕阳", "孤帆", "碧空", "高楼", "银河", "瀑布",
    "庐山", "天门", "楚江", "两岸", "日边", "西湖", "楼台", "烟雨",
    "枫林", "霜叶", "二月花", "荷尽", "菊残", "橙黄", "橘绿",
    "萧萧", "梧叶", "儿童", "促织", "篱落", "山重", "水复", "柳暗",
    "花明", "农家", "腊酒", "鸡豚", "残阳", "瑟瑟", "真珠", "弯弓",
    "梅雪", "争春", "骚人", "阁笔", "嫦娥", "烛影", "长河", "晓星",
    "京口", "瓜洲", "钟山", "洛阳", "家书", "秋风", "行人", "开封",
    "榆关", "千帐", "乡心", "昼出", "耘田", "绩麻", "村庄", "儿女",
    "童孙", "耕织", "桑阴", "种瓜", "稚子", "金盆", "晓冰", "彩丝",
    "银钲", "玉磬", "玻璃", "秦淮", "酒家", "商女", "后庭花",
    "千锤", "万凿", "烈火", "焚烧", "粉骨", "碎身", "清白",
    "咬定", "立根", "破岩", "千磨", "万击", "坚劲", "东西南北",
    "剑外", "蓟北", "涕泪", "衣裳", "妻子", "诗书", "放歌", "作伴",
    "巴峡", "巫峡", "襄阳", "渭城", "朝雨", "轻尘", "客舍", "柳色",
    "劝君", "一杯酒", "阳关", "故人", "杨柳", "蟋蟀", "萧萧",
)

#: 二字以内没有意义、不参与关键词的虚词/代词。
STOP_CHARS = frozenset("的了不在有是你我他她它们这那和与就都也又还而且之其所以为于")

#: 常见异文 / 易错写法。命中时生成一条 variant 规则。
VARIANT_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("唯", "惟"),
    ("惟", "唯"),
    ("沈", "沉"),
    ("傍", "旁"),
    ("啼", "蹄"),
    ("萧", "箫"),
    ("妆", "装"),
    ("暮", "幕"),
    ("篮", "蓝"),
    ("坐", "座"),
    ("蜡", "腊"),
    ("樽", "尊"),
    ("俱", "具"),
    ("蓬", "篷"),
    ("浥", "邑"),
    ("曾", "层"),
)

_INDEX_KEY_RE = re.compile(r"^\s*(\d+)\s*$")


@dataclass
class SeedReport:
    """种子导入结果，便于日志与测试断言。"""

    poems_inserted: int = 0
    poems_existing: int = 0
    lines_inserted: int = 0
    lines_existing: int = 0
    rules_written: int = 0
    skipped: bool = False

    @property
    def summary(self) -> str:
        if self.skipped:
            return "诗库已存在，跳种子导入"
        return (
            f"种子导入完成：新增 {self.poems_inserted} 首 / "
            f"新增 {self.lines_inserted} 句 / 写入 {self.rules_written} 条判题规则"
        )


def resource_root() -> Path:
    """资源根目录：源码运行时是项目根，PyInstaller 打包后是解压目录。"""

    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    return Path(__file__).resolve().parent.parent


def default_seed_path() -> Path:
    """``<资源根>/data/poems_seed.json``。"""

    return resource_root() / "data" / SEED_FILE_NAME


def _clean(text: str) -> str:
    return re.sub(r"[\s，。！？；：、“”‘’（）()《》〈〉【】,.!?;:\"'`~\-]+", "", text or "")


def derive_keywords(text: str, limit: int = 3) -> List[str]:
    """给一句诗挑 2 字以上的关键词，用于"接近"判定与提示。"""

    cleaned = _clean(text)
    if not cleaned:
        return []
    picked: List[str] = []

    for word in CURATED_KEYWORDS:
        if len(word) >= 2 and word in cleaned and word not in picked:
            picked.append(word)
        if len(picked) >= limit:
            return picked

    # 兜底：按偶数位切 2 字词，避开虚词，保证总有可用的提示词。
    for start in range(0, len(cleaned) - 1, 2):
        chunk = cleaned[start : start + 2]
        if len(chunk) < 2 or chunk in picked:
            continue
        if any(char in STOP_CHARS for char in chunk):
            continue
        picked.append(chunk)
        if len(picked) >= limit:
            break

    if not picked:
        picked.append(cleaned[:2])
    return picked[:limit]


def derive_variants(text: str) -> List[str]:
    """根据常见异文/易错字生成异文写法。"""

    variants: List[str] = []
    for source, target in VARIANT_PAIRS:
        if source not in text:
            continue
        candidate = text.replace(source, target)
        if candidate != text and candidate not in variants:
            variants.append(candidate)
    return variants


def build_rules(
    text: str,
    keywords: Optional[Sequence[str]] = None,
    variants: Optional[Sequence[str]] = None,
) -> List[JudgeRule]:
    """为一句诗生成 exact / variant / keyword 三类规则。"""

    final_keywords = list(dict.fromkeys(keywords or derive_keywords(text)))
    final_variants = list(dict.fromkeys(variants or derive_variants(text)))
    rules: List[JudgeRule] = [
        JudgeRule(
            rule_type="exact",
            canonical=text,
            variants=(),
            keywords=tuple(final_keywords),
        )
    ]
    if final_variants:
        rules.append(
            JudgeRule(
                rule_type="variant",
                canonical=text,
                variants=tuple(final_variants),
                keywords=(),
            )
        )
    if final_keywords:
        rules.append(
            JudgeRule(
                rule_type="keyword",
                canonical=text,
                variants=(),
                keywords=tuple(final_keywords),
            )
        )
    return rules


def load_seed(path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    """读取种子 JSON，支持 ``{"poems": [...]}`` 与裸数组两种写法。"""

    seed_path = Path(path).expanduser() if path else default_seed_path()
    # utf-8-sig：兼容用记事本编辑后带 BOM 的种子文件。
    raw = seed_path.read_text(encoding="utf-8-sig")
    data = json.loads(raw)
    if isinstance(data, dict):
        poems = data.get("poems", [])
    elif isinstance(data, list):
        poems = data
    else:
        raise ValueError(f"种子数据格式不正确：{seed_path}")
    if not isinstance(poems, list):
        raise ValueError(f"种子数据格式不正确：{seed_path}")
    return [item for item in poems if isinstance(item, dict)]


def _normalize_index_map(raw: Any) -> Dict[int, List[str]]:
    """把 ``{"1": [...], "3": [...]}`` 规范成 ``{1: [...], 3: [...]}``。"""

    result: Dict[int, List[str]] = {}
    if not isinstance(raw, dict):
        return result
    for key, value in raw.items():
        match = _INDEX_KEY_RE.match(str(key))
        if not match:
            continue
        index = int(match.group(1))
        if isinstance(value, str):
            items = [value]
        elif isinstance(value, (list, tuple)):
            items = [str(item) for item in value]
        else:
            items = []
        cleaned = [item.strip() for item in items if str(item).strip()]
        if cleaned:
            result[index] = cleaned
    return result


def import_seed(
    db: Database, path: Optional[Path | str] = None
) -> SeedReport:
    """导入种子数据，按 ``title + line_index`` 判重，可重复执行。"""

    return import_poems(db, load_seed(path))


def import_poems(
    db: Database, poems: Sequence[Dict[str, Any]]
) -> SeedReport:
    """把一组"诗字典"写进诗库（老师导入与内置种子共用）。"""

    report = SeedReport()

    for poem in poems:
        title = str(poem.get("title") or "").strip()
        if not title:
            continue
        lines = [str(line).strip() for line in poem.get("lines") or [] if str(line).strip()]
        if not lines:
            continue
        try:
            grade = int(poem.get("grade") or 0)
        except (TypeError, ValueError):
            grade = 0
        if grade <= 0:
            continue
        author = str(poem.get("author") or "").strip()
        semester = str(poem.get("semester") or "").strip()
        is_required = bool(poem.get("is_required", True))

        existing = db.find_poem(title, author, grade)
        if existing is None:
            poem_id = db.insert_poem(
                grade=grade,
                title=title,
                author=author,
                semester=semester,
                is_required=is_required,
            )
            report.poems_inserted += 1
        else:
            poem_id = int(existing["id"])
            report.poems_existing += 1
            db.update_poem(poem_id, grade=grade, semester=semester, author=author)

        keyword_map = _normalize_index_map(poem.get("keywords"))
        variant_map = _normalize_index_map(poem.get("variants"))

        for offset, text in enumerate(lines):
            line_index = offset + 1
            row = db.find_line(poem_id, line_index)
            if row is None:
                line_id = db.insert_line(poem_id, line_index, text)
                report.lines_inserted += 1
            else:
                line_id = int(row["id"])
                report.lines_existing += 1
                if str(row["text"]) != text:
                    db.update_line_text(line_id, text)

            keywords = keyword_map.get(line_index) or derive_keywords(text)
            variants = variant_map.get(line_index) or derive_variants(text)
            report.rules_written += db.replace_rules(
                line_id, build_rules(text, keywords, variants)
            )

    return report


def ensure_seeded(
    db: Database, path: Optional[Path | str] = None
) -> SeedReport:
    """诗库为空时才导入，避免每次启动重复写库。"""

    if db.count_lines() > 0:
        return SeedReport(skipped=True)
    return import_seed(db, path)
