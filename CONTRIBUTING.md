# 参与贡献

谢谢你有兴趣帮忙。这个项目最需要三种贡献：**补诗**、**写创作题**、**报 bug**。

## 环境准备

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS / Linux
pip install -r requirements.txt
python main.py                  # 启动
python -m pytest                # 跑测试
```

## 最省事的三种贡献

### 1. 补一首诗

编辑 `data/poems_seed.json`，按现有结构追加即可：

```json
{
  "grade": 3,
  "semester": "上册",
  "title": "望庐山瀑布",
  "author": "李白",
  "lines": ["日照香炉生紫烟", "遥看瀑布挂前川", "飞流直下三千尺", "疑是银河落九天"],
  "keywords": { "3": ["飞流", "直下"], "4": ["银河", "九天"] },
  "variants": { "1": ["日照香炉生紫煙"] }
}
```

`keywords` / `variants` 可省略，省略时会自动生成；键是 1 起的句序号。
导入按 `title + line_index` 判重，重复执行不会产生脏数据。

### 2. 写一道创作题

不用改代码。启动应用，菜单「教师 → 自定义题目」，选「诗词创作」，
填题面和要求（最少字数、必含词、能否照抄）。写好后把内容贴到 Issue 里，
我可以把它收进内置题库。

### 3. 报 bug

请带上：

- 操作系统与版本
- 是 exe 还是源码运行
- 复现步骤
- `%USERPROFILE%\.shihong_xiaomo\app.log` 里相关的几行（**注意先确认里面没有你的密钥**）

## 代码约定

- Python 3.10+，类型标注尽量写全
- 业务逻辑（判题、调度、导入、配置）不要依赖 PySide6，方便单测
- 新增行为请补测试；`pytest` 必须全绿
- 界面文案用中文，技术名（API Key、Base URL）只作为灰色小字备注
- 提交信息用中文或英文都可以，一句话说清做了什么

## 提交 PR

1. Fork 并新建分支：`git checkout -b feat/your-feature`
2. 改完跑 `python -m pytest`
3. PR 里写清楚：改了什么、为什么、怎么验证的

## 不要做的事

- 不要提交 `config.json`、`app.db`、`dist/`、`.venv/`
- 不要在代码、示例或测试里写真实 API Key
- 不要把判题逻辑挪到模型侧——这是本项目的立身之本
