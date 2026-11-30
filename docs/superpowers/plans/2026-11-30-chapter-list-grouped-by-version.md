# 章节列表按版本分组与分页 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/漫画 章节` 按 `scanlator` 分组展示全部版本，按版本边界自动分页，文本与 T2I 卡片共用同一套分页结果。

**Architecture:** 新增纯数据模块 `suwayomi/chapter_view.py` 负责分组、行构建、分页与文本行格式化；卡片层只把一页 `ChapterLine` 渲染成一张卡；`main.list_chapters` 负责取数、投递与失败回退。

**Tech Stack:** Python 3.12、pytest（含 pytest-asyncio）、aiohttp、Jinja2 模板（远程 T2I）。

**Spec:** `docs/superpowers/specs/2026-11-30-chapter-list-grouped-by-version-design.md`

## Global Constraints

- 3 列 / 章节行 24px / 组头 23px + 18px / 每页权重 130 / 最多 4 张卡片，数值不得改动。
- 不引入翻页命令、不新增配置项、不新增运行时依赖。
- 单位统一为「话」；日期同年 `%m-%d`、跨年 `%Y-%m-%d`，本地时区。
- 章节行始终保留 `#N` 前缀；`(ID:x)` 只在同组内最终显示文本完全重复时出现。
- 所有第三方文本（章节名、scanlator、源名）进入消息或 HTML 前必须经 `sanitize_for_message`，HTML 内再 `html.escape`。
- `fmt_chapter_label` 的现有签名与行为保持不变（推送通知仍用它）。
- 用户可见文本全部中文，命令写法使用 `「漫画 章节」`。

## Review Focus

- 版本组头被留在页尾/列尾/消息尾，读者在下一页开头失去版本上下文。
- 同一版本内出现两行完全相同的文本却没有 ID，用户无法用文字指定章节。
- 跨年日期或长章节名把 3 列组头的第二行挤成省略号，日期不可见。
- `scanlator` 为空或 `uploadDate == 0` 时出现「未标注」丢失、`1970-01-01` 或排序异常。
- 卡片中途渲染失败时重复发送或漏发页面（已发卡片不重发，失败页及后续页转文本）。

---

### Task 1: `Chapter.scanlator` 数据层

**Files:**
- Modify: `suwayomi/models.py:56-80`
- Modify: `suwayomi/client.py:272-292`
- Test: `tests/test_models.py`

**Interfaces:**
- Produces: `Chapter.scanlator: str`（默认 `""`，`from_dict` 读取 `scanlator` 并 `strip()`）。

- [ ] **Step 1: Write the failing tests**

```python
def test_chapter_from_dict_reads_scanlator():
    ch = Chapter.from_dict({
        "id": "7", "url": "", "name": "第1话", "chapterNumber": "1",
        "scanlator": " 连载 ", "sourceOrder": 3,
    })
    assert ch.scanlator == "连载"


def test_chapter_from_dict_scanlator_defaults_to_empty():
    ch = Chapter.from_dict({"id": "7", "chapterNumber": "1"})
    assert ch.scanlator == ""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_models.py -k scanlator -v`
Expected: FAIL with `AttributeError: 'Chapter' object has no attribute 'scanlator'`

- [ ] **Step 3: Add the field and the GraphQL field**

`suwayomi/models.py`：在 dataclass `Chapter` 增加 `scanlator: str = ""`，`from_dict` 增加
`scanlator=(d.get("scanlator") or "").strip()`。

`suwayomi/client.py` 的两条查询（`get_chapters` 的 DB 查询、`fetch_chapters` 的
mutation）在字段列表末尾加入 `scanlator`。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_models.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add suwayomi/models.py suwayomi/client.py tests/test_models.py
git commit -m "feat: 章节数据读取 scanlator"
```

---

### Task 2: 分组与日期格式化

**Files:**
- Create: `suwayomi/chapter_view.py`
- Test: `tests/test_chapter_view.py`

**Interfaces:**
- Consumes: `Chapter.scanlator`、`Chapter.upload_date`、`Chapter.source_order`。
- Produces:
  - `UNNAMED_GROUP = "未标注"`
  - `CHAPTER_PAGE_WEIGHT = 130`、`MAX_CARD_PAGES = 4`
  - `@dataclass ChapterGroup(name: str, chapters: list[Chapter], latest_upload: int)`
  - `group_chapters(chapters: list[Chapter]) -> list[ChapterGroup]`
  - `fmt_upload_date(ts: int) -> str`

- [ ] **Step 1: Write the failing tests**

```python
import time
from plugin_pkg.suwayomi.chapter_view import (
    UNNAMED_GROUP, fmt_upload_date, group_chapters,
)
from plugin_pkg.suwayomi.models import Chapter


def _ch(cid, num, name, scanlator, order, upload):
    return Chapter(id=cid, url="", name=name, chapter_number=num,
                   scanlator=scanlator, source_order=order, upload_date=upload)


def test_group_chapters_orders_by_latest_upload_desc():
    chapters = [
        _ch(1, 1, "第1话", "连载", 1, 1_700_000_000_000),
        _ch(2, 1, "第1话", "其它汉化版", 2, 1_800_000_000_000),
    ]
    groups = group_chapters(chapters)
    assert [g.name for g in groups] == ["其它汉化版", "连载"]


def test_group_chapters_keeps_source_order_inside_group():
    chapters = [
        _ch(1, 2, "第2话", "连载", 5, 0),
        _ch(2, 1, "第1话", "连载", 2, 0),
    ]
    (group,) = group_chapters(chapters)
    assert [c.id for c in group.chapters] == [2, 1]


def test_group_chapters_buckets_blank_scanlator():
    groups = group_chapters([_ch(1, 1, "第1话", "  ", 1, 0)])
    assert groups[0].name == UNNAMED_GROUP


def test_group_chapters_sanitizes_scanlator():
    groups = group_chapters([_ch(1, 1, "第1话", "连\n载\x1b", 1, 0)])
    assert groups[0].name == "连 载"


def test_fmt_upload_date_accepts_ms_and_seconds():
    ts = 1_748_351_876  # 2025-05-27 UTC
    assert fmt_upload_date(ts) == fmt_upload_date(ts * 1000)


def test_fmt_upload_date_uses_year_only_when_different():
    now = time.time()
    assert fmt_upload_date(int(now * 1000)) == time.strftime(
        "%m-%d", time.localtime(now)
    )
    old = 1_600_000_000  # 2020
    assert fmt_upload_date(old * 1000) == time.strftime(
        "%Y-%m-%d", time.localtime(old)
    )


def test_fmt_upload_date_returns_empty_for_zero():
    assert fmt_upload_date(0) == ""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_chapter_view.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'plugin_pkg.suwayomi.chapter_view'`

- [ ] **Step 3: Implement the module**

创建 `suwayomi/chapter_view.py`：

- 模块常量如上；`group_chapters` 用 `dict[str, list[Chapter]]` 分桶，空 scanlator
  归 `UNNAMED_GROUP`，非空先过 `sanitize_for_message(scanlator, limit=20)`；
  组排序键 `(-latest_upload, -max(source_order), name)`；组内按 `source_order` 升序。
- `fmt_upload_date(ts)`：`ts >= 10**11` 视为毫秒、`>= 10**9` 视为秒，其余返回 `""`；
  用 `time.localtime`，年份等于 `time.localtime().tm_year` 时 `%m-%d`，否则 `%Y-%m-%d`。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_chapter_view.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add suwayomi/chapter_view.py tests/test_chapter_view.py
git commit -m "feat: 章节按 scanlator 分组与更新日期格式化"
```

---

### Task 3: 章节行构建

**Files:**
- Modify: `suwayomi/chapter_view.py`
- Test: `tests/test_chapter_view.py`

**Interfaces:**
- Consumes: `group_chapters`、`fmt_upload_date`。
- Produces:
  - `@dataclass ChapterLine(kind: str, text: str, meta: str = "", chapter_id: int = 0, group: str = "")`
  - `build_lines(groups: list[ChapterGroup]) -> list[ChapterLine]`

- [ ] **Step 1: Write the failing tests**

```python
from plugin_pkg.suwayomi.chapter_view import build_lines, fmt_upload_date, group_chapters


def test_build_lines_prefixes_every_chapter_with_number():
    lines = build_lines(group_chapters([_ch(1, 1, "第1话", "连载", 1, 0)]))
    assert lines[0].kind == "line"
    assert lines[0].text == "#1 第1话"


def test_build_lines_omits_group_header_for_single_version():
    lines = build_lines(group_chapters([_ch(1, 1, "第1话", "连载", 1, 0)]))
    assert [line.kind for line in lines] == ["line"]


def test_build_lines_group_meta_has_count_and_date():
    chapters = [
        _ch(1, 1, "第1话", "连载", 1, 1_748_351_876_000),
        _ch(2, 2, "第2话", "连载", 2, 1_748_351_876_000),
        _ch(3, 1, "第1话", "单行本", 3, 1_600_000_000_000),
    ]
    lines = build_lines(group_chapters(chapters))
    group = next(line for line in lines if line.kind == "group")
    assert group.text == "连载"
    assert group.meta.endswith("2 话 · 更新 " + fmt_upload_date(1_748_351_876_000))


def test_build_lines_adds_id_only_for_identical_rows_in_same_group():
    chapters = [
        _ch(10, 5, "第5话", "连载", 1, 0),
        _ch(11, 5, "第5话", "连载", 2, 0),
    ]
    lines = build_lines(group_chapters(chapters))
    assert [line.meta for line in lines] == ["(ID:10)", "(ID:11)"]


def test_build_lines_does_not_add_id_across_groups():
    chapters = [
        _ch(10, 5, "第5话", "连载", 1, 0),
        _ch(11, 5, "第5话", "其它汉化版", 2, 0),
    ]
    lines = [line for line in build_lines(group_chapters(chapters)) if line.kind == "line"]
    assert all(line.meta == "" for line in lines)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_chapter_view.py -k build_lines -v`
Expected: FAIL with `ImportError: cannot import name 'build_lines'`

- [ ] **Step 3: Implement `build_lines`**

规则：

- `len(groups) <= 1` 时不产生 `group` 行。
- 每个版本先插入 `ChapterLine(kind="group", text=name, meta=f"{len} 话" + (f" · 更新 {date}" if date else ""), group=name)`。
- 章节行 `text = f"#{fmt_chapter_num(ch.chapter_number)} {sanitize_for_message(ch.name, 80)}".strip()`；
  `chapter_id=ch.id`、`group=name`。
- 第二遍统计同一组内 `text` 的出现次数，出现 >1 的行 `meta = f"(ID:{ch.id})"`。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_chapter_view.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add suwayomi/chapter_view.py tests/test_chapter_view.py
git commit -m "feat: 构建带版本组头的章节行"
```

---

### Task 4: 分页、文本行与页内切分

**Files:**
- Modify: `suwayomi/chapter_view.py`
- Test: `tests/test_chapter_view.py`

**Interfaces:**
- Consumes: `build_lines`、`ChapterLine`。
- Produces:
  - `line_weight(line: ChapterLine) -> float`（group 1.7、ghost 1.0、line 1.0、带 `(ID:` 的 line 1.7）
  - `paginate(lines: list[ChapterLine]) -> list[list[ChapterLine]]`
  - `fmt_text_line(line: ChapterLine) -> str`
  - `chunk_page(page: list[ChapterLine], limit: int = 1500) -> list[list[ChapterLine]]`

- [ ] **Step 1: Write the failing tests**

```python
from plugin_pkg.suwayomi.chapter_view import (
    CHAPTER_PAGE_WEIGHT, ChapterLine, chunk_page, fmt_text_line,
    line_weight, paginate,
)


def _lines(group, n, start=1):
    return ([ChapterLine(kind="group", text=group, meta="", group=group)]
            + [ChapterLine(kind="line", text=f"#{i} 第{i}话",
                           chapter_id=i, group=group)
               for i in range(start, start + n)])


def test_paginate_keeps_group_together_when_it_fits():
    pages = paginate(_lines("连载", 40) + _lines("单行本", 10, 41))
    assert len(pages) == 1
    assert pages[0][0].kind == "group"


def test_paginate_splits_oversized_group_evenly_with_continuation():
    pages = paginate(_lines("连载", 200))
    assert len(pages) == 2
    assert pages[1][0].kind == "group"
    assert pages[1][0].text == "连载（续）"
    sizes = [sum(1 for line in page if line.kind == "line") for page in pages]
    assert abs(sizes[0] - sizes[1]) <= 1


def test_paginate_never_ends_page_with_group_header():
    pages = paginate(_lines("连载", 200))
    assert all(page[-1].kind != "group" for page in pages)


def test_paginate_without_group_lines_fills_budget():
    lines = [ChapterLine("line", f"#{i} 第{i}话", "", i) for i in range(1, 301)]
    pages = paginate(lines)
    assert len(pages) == 3
    assert all(len(page) <= CHAPTER_PAGE_WEIGHT for page in pages)


def test_paginate_page_weight_within_budget():
    pages = paginate(_lines("连载", 200))
    for page in pages:
        assert sum(line_weight(line) for line in page) <= CHAPTER_PAGE_WEIGHT + 1e-9


def test_fmt_text_line_renders_group_and_chapter():
    assert fmt_text_line(ChapterLine("group", "连载", "95 话 · 更新 11-28")) == \
        "▼ 连载 · 95 话 · 更新 11-28"
    assert fmt_text_line(ChapterLine("ghost", "连载")) == "▼ 连载（续）"
    assert fmt_text_line(ChapterLine("line", "#1 第1话")) == "  #1 第1话"
    assert fmt_text_line(ChapterLine("line", "#5", "(ID:9)")) == "  #5 (ID:9)"


def test_chunk_page_repeats_group_header_on_continuation():
    page = _lines("连载", 120)[:60]
    chunks = chunk_page(page, limit=120)
    assert len(chunks) > 1
    assert chunks[1][0].kind == "ghost"
    assert chunks[1][0].text == "连载"


def test_chunk_page_does_not_end_chunk_with_group_header():
    page = _lines("连载", 40) + _lines("单行本", 40)
    chunks = chunk_page(page, limit=60)
    assert all(chunk[-1].kind != "group" for chunk in chunks)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_chapter_view.py -k "paginate or chunk_page or fmt_text_line" -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement**

- `line_weight`：`kind == "group"` → 1.7，`ghost` → 1.0，`line` 且 `meta.startswith("(ID:")` → 1.7，其余 1.0。
- `paginate`：按 `group` 行切出组块；整组能放进剩余预算就追加，否则结束当前页；
  超预算组用 `ceil(组权重 / 预算)` 计算页数，含每页续组头 1.7 权重后均衡切片；
  页首非 `group` 且属于某组时插入 `ChapterLine("group", f"{group}（续）", 原组头 meta, group=group)`；
  单版本（无 `group` 行）直接按权重切块。
- `fmt_text_line` 规则见测试；`group` 行拼 `▼ text · meta`，`ghost` 行拼 `▼ text（续）`。
- `chunk_page`：按 `fmt_text_line` 长度累计切分，若切点前一行为 `group` 则把它移到下一块；
  每块首行若非 `group`/`ghost` 且属于某组，插入 `ChapterLine("ghost", group, "", group=group)`。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_chapter_view.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add suwayomi/chapter_view.py tests/test_chapter_view.py
git commit -m "feat: 按版本边界分页与文本页切分"
```

---

### Task 5: 卡片渲染一页

**Files:**
- Modify: `suwayomi/cards.py:82-257`（模板）、`suwayomi/cards.py:337-477`（行/分栏/构建）
- Test: `tests/test_cards.py:171-291`（替换章节卡片相关用例）

**Interfaces:**
- Consumes: `ChapterLine`、`line_weight`。
- Produces: `build_chapter_card(manga: dict, page: list[ChapterLine], page_no: int, page_count: int) -> dict`

- [ ] **Step 1: Write the failing tests**

```python
from plugin_pkg.suwayomi.chapter_view import ChapterLine
from plugin_pkg.suwayomi.cards import build_chapter_card


def test_build_chapter_card_renders_first_page_header():
    data = build_chapter_card(
        {"title": "咒术回战", "cover_data_url": "x", "meta": "拷贝漫画 · 共 3 话",
         "tags": [{"text": "最近更新 第3话", "class": "status-default"}],
         "description": "吞下了诅咒的手指。"},
        [ChapterLine("line", "#1 第1话", "", 1)],
        1, 1,
    )
    assert data["is_continuation"] is False
    assert data["meta"] == "拷贝漫画 · 共 3 话"
    assert data["tags"][0]["text"] == "最近更新 第3话"
    assert data["synopsis"] == "吞下了诅咒的手指。"
    assert len(data["chunks"]) == 3


def test_build_chapter_card_renders_continuation_head():
    data = build_chapter_card({"title": "X", "cover_data_url": None},
                              [ChapterLine("line", "#1")], 2, 3)
    assert data["is_continuation"] is True
    assert data["continuation"] == "章节续 (2/3)"


def test_build_chapter_card_marks_group_and_ghost_rows():
    page = [
        ChapterLine("group", "连载", "95 话 · 更新 11-28"),
        ChapterLine("line", "#1 第1话"),
        ChapterLine("group", "单行本", "10 话 · 更新 07-19"),
        ChapterLine("line", "#1 第1卷"),
    ]
    data = build_chapter_card({"title": "X", "cover_data_url": None}, page, 1, 1)
    rows = [row for col in data["chunks"] for row in col]
    groups = [row for row in rows if row["group"]]
    assert [row["main"] for row in groups] == ["▼ 连载", "▼ 单行本"]
    assert groups[0]["meta"] == "95 话 · 更新 11-28"


def test_build_chapter_card_escapes_and_keeps_id():
    page = [ChapterLine("line", "#1 <b>x</b>", "(ID:7)", 7)]
    data = build_chapter_card({"title": "X", "cover_data_url": None}, page, 1, 1)
    row = data["chunks"][0][0]
    assert row["main"] == "#1 &lt;b&gt;x&lt;/b&gt;"
    assert row["meta"] == "(ID:7)"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cards.py -k build_chapter_card -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement**

- 删除 `CardLine`、`_ID_TAG_RE`、`_row_weight`、`_chapter_row`、`_chunk_by_weight`、
  `build_chapter_cards`、`CHAPTER_LINES_PER_CARD`、`MAX_CHAPTER_CARDS`；
  `tests/test_cards.py` 顶部的同名导入一并移除。新增 `_split_page_columns(page, n=3)`：按 `line_weight`
  连续切片；列首处于某组中间时插入 `{"main": f"{group}（续）", "meta": "", "group": True, "ghost": True}`。
- `build_chapter_card` 返回模板数据：`chunks` 中每行
  `{"main": html.escape(line.text), "meta": html.escape(line.meta),
  "group": kind in ("group", "ghost"), "ghost": kind == "ghost"}`；
  `group` 行的 `main` 前缀 `▼ `。
- 模板 `chapter` 分支：组头渲染 `.row-group`（含 `.ghost`），行内
  `.g-name` 与 `.g-meta`；普通行保持现有 `.row-main` / `.row-id`。
- 新增 CSS：`.row-group` 浅蓝底、圆角、`margin:12px 0 8px`；`.ghost` 无底色、
  下方虚线、灰字；`.g-name` 23px/700、`.g-meta` 18px 灰；列首组头 `margin-top:0`。
- 第一页保留 `manga-card` 头部，续页保留 `mini-head`；删除按行数切卡与 tail 逻辑。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cards.py -v`
Expected: PASS（其余搜索/订阅卡片用例不受影响）

- [ ] **Step 5: Commit**

```bash
git add suwayomi/cards.py tests/test_cards.py
git commit -m "feat: 章节卡片按版本组渲染单页"
```

---

### Task 6: 选章候选与 AI 输出带版本

**Files:**
- Modify: `suwayomi/service.py:292-296`
- Modify: `suwayomi/ai_service.py:131-140`
- Test: `tests/test_service.py`、`tests/test_ai_service.py`

**Interfaces:**
- Consumes: `Chapter.scanlator`。
- Produces: `_chapter_choice_line` 行尾追加 ` · {scanlator}`；`chapter_to_agent_dict` 增加 `"scanlator"`。

- [ ] **Step 1: Write the failing tests**

```python
def test_chapter_choice_line_includes_scanlator():
    chapter = Chapter(id=443, url="", name="第45话", chapter_number=45,
                      scanlator="连载")
    assert _chapter_choice_line(chapter) == "  #45 第45话 · 连载 (ID:443)"


def test_chapter_to_agent_dict_includes_scanlator():
    chapter = Chapter(id=1, url="", name="第1话", chapter_number=1,
                      scanlator="其它汉化版")
    assert chapter_to_agent_dict(chapter)["scanlator"] == "其它汉化版"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_service.py tests/test_ai_service.py -k scanlator -v`
Expected: FAIL（缺少 `· 连载` / `KeyError: 'scanlator'`）

- [ ] **Step 3: Implement**

- `_chapter_choice_line`：`scanlator = sanitize_for_message(chapter.scanlator, 20)`，
  非空时在 `head` 后加 ` · {scanlator}`。
- `chapter_to_agent_dict`：增加 `"scanlator": chapter.scanlator`。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_service.py tests/test_ai_service.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add suwayomi/service.py suwayomi/ai_service.py tests/test_service.py tests/test_ai_service.py
git commit -m "feat: 选章候选与 AI 章节输出带版本名"
```

---

### Task 7: `/漫画 章节` 接入分组与分页

**Files:**
- Modify: `main.py:25-35`（导入）、`main.py:1600-1769`（命令实现）
- Test: `tests/test_list_chapters.py`

**Interfaces:**
- Consumes: `group_chapters`、`build_lines`、`paginate`、`fmt_text_line`、`chunk_page`、
  `build_chapter_card`、`MAX_CARD_PAGES`、`fmt_chapter_display`。
- Produces: 文本页头 `📖「{title}」{src_tag} 章节列表（共 {n} 话）`，多页加 ` · 第 {i}/{total} 页`。

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.asyncio
async def test_list_chapters_groups_versions_in_text(monkeypatch):
    manga = _make_manga()
    chapters = [
        Chapter(id=1, url="", name="第1话", chapter_number=1, scanlator="其它汉化版",
                source_order=1, upload_date=1_800_000_000_000),
        Chapter(id=2, url="", name="第1话", chapter_number=1, scanlator="连载",
                source_order=2, upload_date=1_700_000_000_000),
    ]
    plugin = _make_plugin(config={"chapter_list_show_cover": False})
    event = _make_event()
    monkeypatch.setattr("plugin_pkg.main.resolve_manga", AsyncMock(return_value=(manga, None)))
    monkeypatch.setattr("plugin_pkg.main.get_or_fetch_chapters", AsyncMock(return_value=chapters))

    results = [msg async for msg in plugin.list_chapters(event, "测试漫画")]

    text = results[0]
    assert "▼ 其它汉化版" in text
    assert "▼ 连载" in text
    assert text.index("▼ 其它汉化版") < text.index("▼ 连载")


@pytest.mark.asyncio
async def test_list_chapters_header_keeps_counts_and_latest_name(monkeypatch):
    manga = _make_manga()
    chapters = [
        Chapter(id=1, url="", name="第1话", chapter_number=1, scanlator="连载",
                source_order=1),
        Chapter(id=2, url="", name="番外8", chapter_number=8, scanlator="连载",
                source_order=2),
    ]
    plugin = _make_plugin(config={"chapter_list_show_cover": False})
    event = _make_event()
    monkeypatch.setattr("plugin_pkg.main.resolve_manga", AsyncMock(return_value=(manga, None)))
    monkeypatch.setattr("plugin_pkg.main.get_or_fetch_chapters", AsyncMock(return_value=chapters))

    results = [msg async for msg in plugin.list_chapters(event, "测试漫画")]

    assert "章节列表（共 2 话）" in results[0]


@pytest.mark.asyncio
async def test_list_chapters_cards_cap_then_text(monkeypatch):
    manga = _make_manga()
    chapters = [Chapter(id=i, url="", name=f"第{i}话", chapter_number=float(i),
                        scanlator="连载", source_order=i) for i in range(1, 800)]
    plugin = _make_plugin(config={"result_cards_enabled": True, "chapter_list_show_cover": True})
    event = _make_event()
    monkeypatch.setattr("plugin_pkg.main.resolve_manga", AsyncMock(return_value=(manga, None)))
    monkeypatch.setattr("plugin_pkg.main.get_or_fetch_chapters", AsyncMock(return_value=chapters))
    monkeypatch.setattr("plugin_pkg.main.embed_covers",
                        AsyncMock(side_effect=lambda c, items, **kw: [dict(i, cover_data_url="x") for i in items]))
    plugin._render_card_result = AsyncMock(return_value="/tmp/card.jpg")

    _ = [msg async for msg in plugin.list_chapters(event, "测试漫画")]

    assert plugin._render_card_result.await_count == 4
    # 剩余页走文本
    assert event.send.await_count >= 4


@pytest.mark.asyncio
async def test_list_chapters_card_failure_falls_back_from_failed_page(monkeypatch):
    manga = _make_manga()
    chapters = [Chapter(id=i, url="", name=f"第{i}话", chapter_number=float(i),
                        scanlator="连载", source_order=i) for i in range(1, 400)]
    plugin = _make_plugin(config={"result_cards_enabled": True})
    event = _make_event()
    monkeypatch.setattr("plugin_pkg.main.resolve_manga", AsyncMock(return_value=(manga, None)))
    monkeypatch.setattr("plugin_pkg.main.get_or_fetch_chapters", AsyncMock(return_value=chapters))
    monkeypatch.setattr("plugin_pkg.main.embed_covers",
                        AsyncMock(side_effect=lambda c, items, **kw: [dict(i, cover_data_url="x") for i in items]))
    plugin._render_card_result = AsyncMock(side_effect=["/tmp/card1.jpg", None])

    results = [msg async for msg in plugin.list_chapters(event, "测试漫画")]

    assert len(results) == 1            # 第一页卡片
    assert event.send.await_count >= 1  # 失败页及后续页文本
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_list_chapters.py -v`
Expected: FAIL（无 `▼`、卡片数/发送次数不符）

- [ ] **Step 3: Implement `list_chapters`**

- 取到 `chapters` 后：`groups = group_chapters(chapters)`、`lines = build_lines(groups)`、
  `pages = paginate(lines)`；`total = len(pages)`。
- 导入调整：`from .suwayomi.cards import build_chapter_card`（替换
  `build_chapter_cards`）；从 `service` 导入块删除已无引用的
  `fmt_chapter_label`、`fmt_chapter_num`；从 `chapter_view` 导入
  `MAX_CARD_PAGES`、`build_lines`、`chunk_page`、`fmt_text_line`、`group_chapters`、`paginate`。
- 表头数据：`meta = f"{src_name or '未知源'} · 共 {len(chapters)} 话"`，
  有已下载时追加 ` · 本地 {dl_count}`；标签 `最近更新 {fmt_chapter_display(max(chapters, key=lambda c: c.source_order))}`；
  简介沿用 `manga.description`。
- 卡片路径：对 `pages[:MAX_CARD_PAGES]` 逐页 `build_chapter_card(card_base, page, i, total)`
  并渲染发送；某页渲染失败时，从该页起改用文本页；剩余页也走文本。
- 文本路径（含卡片失败后的页）：每页 `chunk_page(page)`，每条消息
  `页头 + "\n" + "\n".join(fmt_text_line(line) for line in chunk)`；页头为
  `📖「{safe_title}」{src_tag} 章节列表（共 {n} 话）`，`total > 1` 时加 ` · 第 {i}/{total} 页`；
  同页多块后续消息头加 `（续 {k}/{m}）`。
- 第一条消息沿用封面 `Comp.Image + Plain`（仅文本模式且 `cover_path` 存在）；
  其余用 `event.send`。
- 删除旧的 `lines_card` / `tail_lines` / 1500 字符整表切分逻辑。

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_list_chapters.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add main.py tests/test_list_chapters.py
git commit -m "feat: 章节列表按版本分组并自动分页"
```

---

### Task 8: 帮助文本、文档与 live 测试

**Files:**
- Modify: `main.py:842-880`（帮助）、`main.py:1600-1602`（docstring）
- Modify: `README.md:77`、`README.md:43`
- Modify: `AGENTS.md`（架构、Key Helpers、Critical Quirks #8）
- Modify: `docs/dev/development.md`、`docs/dev/suwayomi-api.md`
- Modify: `CHANGELOG.md`
- Test: `tests/test_live_api.py`

**Interfaces:**
- Consumes: `client.get_library_mangas`、`client.get_chapters`、`group_chapters`、
  `build_lines`、`paginate`。

- [ ] **Step 1: Write the failing live test**

在 `tests/test_live_api.py` 顶部导入 `from plugin_pkg.suwayomi.chapter_view import (
build_lines, group_chapters, paginate)`，然后添加：

```python
@pytest.mark.asyncio
async def test_chapter_versions_are_grouped(client):
    mangas = await client.get_library_mangas()
    target = None
    for manga in mangas[:20]:
        chapters = await client.get_chapters(manga.id)
        if len({c.scanlator for c in chapters}) >= 2:
            target = (manga, chapters)
            break
    if target is None:
        pytest.skip("库中没有多版本漫画")

    _manga, chapters = target
    groups = group_chapters(chapters)
    assert len(groups) >= 2
    assert [g.latest_upload for g in groups] == sorted(
        (g.latest_upload for g in groups), reverse=True
    )
    pages = paginate(build_lines(groups))
    assert pages and all(page[-1].kind != "group" for page in pages)
```

- [ ] **Step 2: Run it to verify it passes or skips**

Run: `$env:SUWAYOMI_URL="http://100.87.49.15:9330"; uv run pytest tests/test_live_api.py -k chapter_versions -v`
Expected: PASS 或 SKIP（库中没有多版本漫画）

- [ ] **Step 3: Update user-facing text and docs**

- `main.py` 帮助：`/漫画 章节` 行补一句「按连载/单行本/汉化版分组，多页自动连续发送」。
- `README.md` 命令表同上；`README.md` 特性表把「重复章节处理」改为「版本分组 + 重复编号按名称/ID 指定」。
- `AGENTS.md`：架构图加 `suwayomi/chapter_view.py`；Key Helpers 加 `group_chapters` /
  `build_lines` / `paginate`；重写 quirk #8，新增「章节列表按 scanlator 分组与自动分页」quirk。
- `docs/dev/development.md`：模块说明与数据流补 `chapter_view`。
- `docs/dev/suwayomi-api.md`：`Chapter.scanlator`。
- `CHANGELOG.md`：新增「章节列表按版本分组、自动分页」条目。

- [ ] **Step 4: Run the full unit suite**

Run: `uv run pytest tests/test_pack.py tests/test_models.py tests/test_client.py tests/test_downloader.py tests/test_list_chapters.py tests/test_cards.py tests/test_card_commands.py tests/test_subscription.py tests/test_web_api.py tests/test_batch_subscribe.py tests/test_push.py tests/test_service.py tests/test_resolve_manga.py tests/test_search_index_lookup.py tests/test_unsubscribe.py tests/test_subscribe_command.py tests/test_command_wiring.py tests/test_updater.py tests/test_ai_service.py tests/test_ai_tools.py tests/test_help.py tests/test_live_skip.py tests/test_t2i.py tests/test_config.py tests/test_config_reset.py tests/test_ranking.py tests/test_bangumi.py tests/test_search_ranking.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add main.py README.md AGENTS.md docs/dev/development.md docs/dev/suwayomi-api.md CHANGELOG.md tests/test_live_api.py
git commit -m "docs: 章节版本分组与分页说明"
```
