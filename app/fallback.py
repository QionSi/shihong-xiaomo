"""离线兜底话术与本地释义提示。

无 API 配置、API 调用失败或超时时，界面直接使用这里的模板，
保证一轮对话永远不会被"卡住"。
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional

from .models import LABEL_CORRECT, LABEL_INVALID, LABEL_NEAR, LABEL_VARIANT, LABEL_WRONG

#: 项目书 6.6 的离线模板，逐字实现。
FALLBACK_BY_LABEL: Dict[str, List[str]] = {
    LABEL_CORRECT: ["接得好！我们再接一句。", "这句对了，小墨给你记上。"],
    LABEL_VARIANT: [
        "意思对啦，标准写法是：{canonical}。",
        "你写的是常见异文，可以记标准句。",
    ],
    LABEL_NEAR: [
        "差一点点，提示你一个词：{keyword}。",
        "很接近了，再想想后半句。",
    ],
    LABEL_WRONG: [
        "没关系，我们换个提示再试一次。",
        "先听小墨提示：{hint}",
    ],
    LABEL_INVALID: ["小墨没听清，再说一次好吗？"],
}

#: 特殊 message_key 覆盖模板，让飞花令等场景更贴题。
MESSAGE_KEY_TEMPLATES: Dict[str, List[str]] = {
    "correct.exact": ["接得好！我们再接一句。", "这句对了，小墨给你记上。"],
    "variant.standard": [
        "意思对啦，标准写法是：{canonical}。",
        "你写的是常见异文，标准句是：{canonical}。",
    ],
    "near.keyword": [
        "差一点点，提示你一个词：{keyword}。",
        "很接近了，再想想后半句。",
    ],
    "near.partial": [
        "差一点点，开头是：{hint}。",
        "很接近了，后半句再想一想。",
    ],
    "wrong.hint": [
        "没关系，我们换个提示再试一次。",
        "先听小墨提示：{hint}",
    ],
    "invalid.empty": ["小墨没听清，再说一次好吗？"],
    "feihua.correct": ["好句！这句小墨记下了。", "带「{keyword}」的句子，说得漂亮！"],
    "feihua.not_in_library": ["这句不在当前诗库，换一句吧。", "有点意思，但小墨这里没有这一句。"],
    "feihua.missing_keyword": ["句子里要带上「{keyword}」这个字哦。", "再想想，要带「{keyword}」才算数。"],
    "create.pass": ["写得真好，这一句有画面！", "有想法！小墨记在诗册里了。"],
    "create.near": ["已经有点样子啦，再加一点点：{hint}。", "快了，注意：{hint}。"],
    "create.rework": ["再来一次试试：{hint}。", "我们一起改一改：{hint}。"],
    "create.copied": ["这句和示例太像啦，换个景物写写看。", "试试自己写，别照着示例抄哦。"],
}

#: 本地兜底释义用到的意象解释，只用于离线提示。
IMAGERY_HINTS: Dict[str, str] = {
    "明月": "又圆又亮的月亮",
    "月光": "洒在地上的月光",
    "床前": "床边那块地方",
    "故乡": "自己长大的地方",
    "春风": "暖暖的春天的风",
    "啼鸟": "鸟在叽叽喳喳地叫",
    "夜来": "到了夜里",
    "风雨": "刮风和下雨",
    "花落": "花瓣掉了一地",
    "白日": "亮堂堂的太阳",
    "黄河": "又宽又急的大河",
    "青山": "绿绿的山",
    "白云": "天上飘的白云",
    "夕阳": "快要落山的太阳",
    "孤帆": "一只小船",
    "银河": "天上像河一样的星光",
    "瀑布": "从高处冲下来的水",
    "枫林": "一大片红枫树",
    "霜叶": "被霜染红的叶子",
    "荷花": "开在水面上的荷花",
    "儿童": "正在玩耍的小孩子",
    "农家": "种田人家的院子",
    "腊酒": "农家自己酿的酒",
    "残阳": "快要落下的太阳",
    "晓星": "天快亮时的星星",
    "家书": "写给家里的信",
    "秋风": "凉凉的秋天的风",
    "行人": "赶路的人",
    "晚风": "傍晚吹来的风",
    "渔船": "打鱼的小船",
    "牧童": "放牛放羊的孩子",
    "柳树": "垂着长条子的树",
    "梅花": "冬天开的小花",
    "竹林": "一大片竹子",
    "石头": "硬邦邦的石头",
    "雪": "白白软软的雪",
    "雨": "从天上落下的雨",
    "江": "宽宽的大江",
    "山": "高高的山",
    "月": "天上的月亮",
    "花": "开着的小花",
    "鸟": "飞过的小鸟",
    "草": "绿绿的草",
    "风": "吹过的风",
    "天": "头顶的天空",
    "云": "天上的云",
    "水": "流动的水",
    "夜": "安静的夜晚",
    "春": "万物生长的春天",
    "秋": "果实成熟的秋天",
    "雪梅": "雪里的梅花",
    "钟声": "远远传来的钟声",
}

_GRADE_TAIL_EARLY = "，读出来就像看见了一样。"
_GRADE_TAIL_LATE = "，先找景物，再想诗人在做什么。"


def _format_template(template: str, values: Dict[str, str]) -> str:
    """安全填充模板：缺失的占位符补空字符串，绝不让界面报错。"""

    class _Safe(dict):
        def __missing__(self, key: str) -> str:  # noqa: D401 - dict 协议
            return ""

    try:
        return template.format_map(_Safe(values)).strip()
    except (ValueError, KeyError, IndexError):
        return template.strip()


def render_fallback(
    label: str,
    *,
    canonical: str = "",
    keyword: str = "",
    hint: str = "",
    message_key: Optional[str] = None,
    rng: Optional[random.Random] = None,
) -> str:
    """按判题结果挑一条离线话术。"""

    templates = MESSAGE_KEY_TEMPLATES.get(message_key or "") if message_key else None
    if not templates:
        templates = FALLBACK_BY_LABEL.get(label) or FALLBACK_BY_LABEL[LABEL_WRONG]
    chooser = rng or random
    template = chooser.choice(templates)
    return _format_template(
        template,
        {"canonical": canonical, "keyword": keyword or hint, "hint": hint or keyword},
    )


def local_gloss(poem_line: str, grade: int = 3) -> str:
    """无 API 时的本地释义兜底提示（不是翻译，只给画面线索）。"""

    text = (poem_line or "").strip()
    descriptions: List[str] = []
    for word, description in IMAGERY_HINTS.items():
        if word in text and description not in descriptions:
            descriptions.append(description)
        if len(descriptions) >= 2:
            break

    if descriptions:
        body = "这里有" + "、".join(descriptions)
    else:
        body = "这句话里藏着一幅小画"
    tail = _GRADE_TAIL_EARLY if int(grade or 0) <= 2 else _GRADE_TAIL_LATE
    return f"{body}{tail}"


#: 离线聊天时的关键词 -> 回复
_CHAT_RULES: List[tuple] = [
    (("你好", "您好", "hi", "hello", "在吗", "在不在"), "你好呀！我是小墨。想听哪首诗，或者想自己写一句？"),
    (("月亮", "明月", "月"), "说到月亮，李白写「举头望明月」。你见过最圆的月亮是什么时候？"),
    (("春天", "春风", "花", "草"), "春天最好写诗了：「春风又绿江南岸」。你身边有什么春天的样子？"),
    (("写诗", "创作", "作诗", "写一句"), "我们试试：先挑一个想写的景物，再说它在做什么，句子就出来了。"),
    (("难过", "伤心", "不会", "难"), "慢慢来，小墨陪你。先读一句「野火烧不尽」，草都还在长呢。"),
    (("古诗", "唐诗", "诗人", "李白", "杜甫"), "小墨这里存了不少小学古诗。想听哪一首，我可以讲讲它写的是什么画面。"),
]

_OFFLINE_CHAT_NOTICE = "（现在是离线模式，小墨只能用准备好的话陪你聊。）"


def local_chat_reply(message: str) -> str:
    """离线模式下的聊天回复：按关键词给一句，兜底也给一句。"""

    text = (message or "").strip()
    if not text:
        return "小墨在的，你想聊点什么？"
    for keywords, reply in _CHAT_RULES:
        if any(keyword in text for keyword in keywords):
            return f"{reply}{_OFFLINE_CHAT_NOTICE}"
    if text.endswith("？") or text.endswith("?"):
        return (
            "这个问题问得好。等连上模型，小墨能答得更细；"
            f"现在先陪你读两句诗吧。{_OFFLINE_CHAT_NOTICE}"
        )
    return f"嗯，小墨听着呢。要不要说说你最喜欢的一句诗？{_OFFLINE_CHAT_NOTICE}"
