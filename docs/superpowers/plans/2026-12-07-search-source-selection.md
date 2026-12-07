# 搜索选源策略实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让部署者通过独立配置组控制搜索选源（置顶、语言偏好、不可见硬屏蔽、上限），同时保证默认配置下行为与现状完全一致。

**Architecture:** 在 `suwayomi/service.py` 中新增纯函数式的显示名解析、屏蔽过滤与确定性选源管线；`main.py` 与 `ai_service.py` 只在获取源列表后调用 `visible_sources_for_config()` 过滤一次，再走既有逻辑。配置新增独立的 `search_sources` 组，WebUI 与配置 API 只做透传与归一化。

**Tech Stack:** Python 3.12、AstrBot 插件 API、pytest / pytest-asyncio、vanilla JS WebUI。

**Spec:** `docs/superpowers/specs/2026-12-07-search-source-selection-design.md`

## Global Constraints

- 新配置键必须使用这些精确名称与默认值：`search_source_priority=[]`、`search_source_langs=[]`、`search_source_blocklist=[]`、`search_max_sources=5`（1–10）。
- 新键放在独立组 `search_sources`（描述「搜索选源」）；不得搬动 `advanced` 组既有键。
- 所有配置读取走 `get_config_value()`，写入走 `set_config_value()`。
- `_conf_schema.json` 顶层 invisible 键集合必须与 `_LEGACY_KEY_DEFAULTS` 完全一致，分组键默认值必须与 `_LEGACY_KEY_DEFAULTS` 一致（`tests/test_config.py` 已钉住）。
- 默认配置（4 键全空/5）下，选源结果必须与改动前逐条一致：命令 5 源、批量订阅 3 源、AI 用 `ai_max_sources`，MangaDex 仍选 `(UR)`。
- 屏蔽在用户视角等于「源不存在」：不得新增“已被管理员屏蔽”之类用户文案；只写 admin warning 日志。
- 不新增运行时依赖（`re`、`unicodedata` 已在 `service.py` 导入）。
- 命令参数均为字符串；面向用户的命令提示使用「漫画 X」格式。
- 测试命令统一 `uv run pytest <paths> -v`；全量单测命令见 `AGENTS.md`。

## Review Focus

- 手改配置或核心表单把列表写成字符串/中英文逗号/全角字符：必须归一化成功而不是崩溃或清空。
- 显示名歧义与重命名（`MangaDex` 对应 48 个变体、扩展更新后旧显示名）：置顶项跳过、屏蔽项不误杀，日志给出候选。
- 全部源被屏蔽或 `default_source_id` 指向被屏蔽源：搜索返回通用「没有可用源」而不是崩溃或泄露屏蔽原因。
- 语言标签大小写/区域变体（`zh` vs `zh-Hans`/`zh-Hant`）：偏好排序正确，MangaDex 不得退回 `(UR)`。
- 同一配置在命令、AI、批量订阅、`/漫画 源` 四处结果一致；默认配置与升级前逐条一致。

---

### Task 1: 配置组与列表归一化

**Files:**
- Modify: `suwayomi/config.py`（`_LEGACY_KEY_DEFAULTS`、`CONFIG_GROUPS`、新增 `config_str_list`）
- Modify: `_conf_schema.json`（新增 `search_sources` 组 + 4 个顶层 invisible 项）
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: 无（首个任务）。
- Produces:
  - `CONFIG_GROUPS["search_sources"] == ["search_source_priority", "search_source_langs", "search_source_blocklist", "search_max_sources"]`
  - `_LEGACY_KEY_DEFAULTS` 含上述 4 键及默认值。
  - `config_str_list(value: Any, *, max_items: int = 20) -> list[str]`

- [ ] **Step 1: 写失败测试**

在 `tests/test_config.py` 追加：

```python
def test_search_sources_group_defaults():
    from suwayomi.config import CONFIG_GROUPS, _LEGACY_KEY_DEFAULTS

    assert CONFIG_GROUPS["search_sources"] == [
        "search_source_priority",
        "search_source_langs",
        "search_source_blocklist",
        "search_max_sources",
    ]
    assert _LEGACY_KEY_DEFAULTS["search_source_priority"] == []
    assert _LEGACY_KEY_DEFAULTS["search_source_langs"] == []
    assert _LEGACY_KEY_DEFAULTS["search_source_blocklist"] == []
    assert _LEGACY_KEY_DEFAULTS["search_max_sources"] == 5


def test_config_str_list_normalizes_and_caps():
    from suwayomi.config import config_str_list

    assert config_str_list("zh, en\nzh-Hant") == ["zh", "en", "zh-Hant"]
    assert config_str_list([" zh ", 3, "", "ZH"]) == ["zh"]
    assert config_str_list(None) == []
    assert config_str_list(123) == []
    assert config_str_list(["拷贝漫画", "拷贝漫画 "]) == ["拷贝漫画"]
    assert len(config_str_list([f"x{i}" for i in range(30)])) == 20
    assert config_str_list("Ａ，ｂ") == ["A", "b"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/test_config.py::test_search_sources_group_defaults tests/test_config.py::test_config_str_list_normalizes_and_caps -v`
Expected: FAIL（`KeyError: 'search_sources'` / `ImportError: config_str_list`）

- [ ] **Step 3: 实现配置组与 `config_str_list`**

`suwayomi/config.py`：

- 在 `_LEGACY_KEY_DEFAULTS` 末尾加 4 个键及其默认值（顺序不限，值必须与上表一致）。
- 在 `CONFIG_GROUPS` 中、`advanced` 之前新增：
  ```python
  "search_sources": [
      "search_source_priority",
      "search_source_langs",
      "search_source_blocklist",
      "search_max_sources",
  ],
  ```
- 新增 `config_str_list`：`None`/非 list/str → `[]`；str 用 `re.split(r"[\r\n,，]+", value)`；list/tuple 只取 `str` 元素；每项 `unicodedata.normalize("NFKC", item)` → `strip()` → `re.sub(r"\s+", " ", ...)`；去空；按 `casefold()` 去重保留首次；截断 `max_items`。需要 `import re, unicodedata`（放在文件顶部）。

`_conf_schema.json`：

- 在 `"advanced"` 组之前新增 `"search_sources"` 对象，`description: "搜索选源"`，`type: "object"`，`items` 含 4 项：
  - 3 个 `"type": "list"`、`"items": {"type": "string"}`、`"default": []`；
  - `search_max_sources`：`"type": "int"`、`"default": 5`、`"min": 1`、`"max": 10`。
  - hint 文案：置顶/语言按顺序生效；屏蔽源在用户侧视为不存在；`search_max_sources` 只影响「漫画 搜索」。
- 文件末尾顶层（与其它 invisible 键并列）新增 4 个 `invisible: true` 项，类型与默认值同上。

- [ ] **Step 4: 运行配置测试**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS（含既有 `test_legacy_defaults_match_schema`）

- [ ] **Step 5: 提交**

```bash
git add suwayomi/config.py _conf_schema.json tests/test_config.py
git commit -m "feat(config): add search_sources group and list normalization"
```

---

### Task 2: 显示名解析与屏蔽过滤

**Files:**
- Modify: `suwayomi/service.py`
- Test: `tests/test_service.py`

**Interfaces:**
- Consumes: `Source`（`id: str`、`name: str`、`lang: str`、`display_name: str`）；Task 1 的 `config_str_list`、`get_config_value`。
- Produces:
  - `resolve_source_ref(sources: list[Source], ref: str) -> tuple[Source | None, str, list[str]]`，reason ∈ `{"ok","no_match","ambiguous","invalid"}`。
  - `filter_blocked_sources(sources: list[Source], blocklist: list[str] | tuple[str, ...]) -> list[Source]`
  - `visible_sources_for_config(sources: list[Source], config: dict) -> list[Source]`
  - `reset_source_selection_warnings() -> None`

- [ ] **Step 1: 写失败测试**

在 `tests/test_service.py` 新增测试类与夹具（放在 `TestMatchSourceHint` 之后）：

```python
class TestResolveSourceRef:

    def _sources(self):
        from suwayomi.models import Source
        return [
            Source(id="0", name="Local", lang="localsourcelang", display_name="Local source"),
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
            Source(id="4", name="CopyManga", lang="zh", display_name="拷贝漫画 (ZH)"),
        ]

    def test_exact_full_display_name_is_case_and_space_insensitive(self):
        from suwayomi.service import resolve_source_ref
        src, reason, _ = resolve_source_ref(self._sources(), "  mangadex (zh-hans) ")
        assert (src.id, reason) == ("2", "ok")

    def test_unique_core_name_and_prefix(self):
        from suwayomi.service import resolve_source_ref
        assert resolve_source_ref(self._sources(), "再漫画")[0].id == "3"
        assert resolve_source_ref(self._sources(), "再")[0].id == "3"
        assert resolve_source_ref(self._sources(), "Copy")[0].id == "4"

    def test_shared_extension_name_is_ambiguous(self):
        from suwayomi.service import resolve_source_ref
        src, reason, candidates = resolve_source_ref(self._sources(), "MangaDex")
        assert src is None and reason == "ambiguous"
        assert "MangaDex (UR)" in candidates

    def test_id_escape_hatch_accepts_fullwidth(self):
        from suwayomi.service import resolve_source_ref
        src, reason, _ = resolve_source_ref(self._sources(), "ＩＤ：２")
        assert (src.id, reason) == ("2", "ok")

    def test_local_source_never_resolves(self):
        from suwayomi.service import resolve_source_ref
        assert resolve_source_ref(self._sources(), "Local source")[:2] == (None, "no_match")

    def test_blocklist_filter_removes_only_unique_matches(self):
        from suwayomi.service import filter_blocked_sources
        sources = self._sources()
        blocked = filter_blocked_sources(sources, ["再漫画", "MangaDex", "不存在"])
        assert [s.id for s in blocked] == ["0", "1", "2", "4"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/test_service.py::TestResolveSourceRef -v`
Expected: FAIL（`ImportError: cannot import name 'resolve_source_ref'`）

- [ ] **Step 3: 实现解析与过滤**

`suwayomi/service.py` 新增模块级：

- `_source_ref_warnings: set[tuple[str, str]] = set()` 与 `reset_source_selection_warnings()`（`clear()`）。
- `_warn_source_ref(kind, ref, reason, candidates)`：`(kind, ref)` 未记录过时写 `logger.warning`，候选最多 5 个；`ambiguous` 文案说明匹配到多个源并给出候选。
- `_normalize_source_text(value)`：`NFKC` → `strip()` → 内部空白折叠 → `casefold()`。
- `_source_display_core(display_name)`：`re.sub(r"\s*\([^)]*\)\s*$", "", display_name).strip()`。
- `resolve_source_ref`：
  1. 归一化 ref；空 → `(None, "invalid", [])`。
  2. `re.fullmatch(r"id:\s*(\d+)", ref)` → 按 `str(source.id)` 精确匹配（Local 除外），命中 `ok`，否则 `no_match`。
  3. 完整 `display_name` 精确匹配（NFKC/casefold 后）。
  4. `name` 精确匹配：恰好 1 个源 → `ok`；多个 → `ambiguous`（候选为这些源）。
  5. `_source_display_core(display_name)` 精确匹配：恰好 1 个 → `ok`；多个 → `ambiguous`（候选为这些源）。
  6. 唯一前缀：对 `name`、完整 `display_name`、display core 做 `startswith`；候选去重后 1 个 → `ok`；多个 → `ambiguous`；0 个 → `no_match`。
  - 始终排除 `str(source.id) == "0"`；候选为去重后的 `display_name`，最多 5 个。
- `filter_blocked_sources(sources, blocklist)`：对每个 ref 调 `resolve_source_ref`；命中则收集 id；`ambiguous`/`no_match`/`invalid` 调 `_warn_source_ref("屏蔽", ...)` 且**不屏蔽**；返回保留未命中屏蔽 id 的列表。
- `visible_sources_for_config(sources, config)`：`filter_blocked_sources(sources, config_str_list(get_config_value(config, "search_source_blocklist", [])))`。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_service.py::TestResolveSourceRef tests/test_service.py::TestMatchSourceHint -v`
Expected: PASS（`TestMatchSourceHint` 的 7 个既有测试保持通过）

- [ ] **Step 5: 提交**

```bash
git add suwayomi/service.py tests/test_service.py
git commit -m "feat(service): resolve display-name source refs and filter blocklist"
```

---

### Task 3: 选源管线与配置包装器

**Files:**
- Modify: `suwayomi/service.py`（`select_search_sources`、新增 `select_search_sources_for_config`、`search_best_match`）
- Test: `tests/test_service.py`

**Interfaces:**
- Consumes: Task 1 `config_str_list`、Task 2 `filter_blocked_sources`、`resolve_source_ref`；既有 `_bounded_int`。
- Produces:
  - `select_search_sources(sources, source_hint, default_source_id, max_sources, *, priority=(), langs=(), blocklist=()) -> list[Source]`
  - `select_search_sources_for_config(sources, config, *, source_hint="", max_sources=None) -> list[Source]`

- [ ] **Step 1: 写失败测试**

在 `tests/test_service.py` 新增类：

```python
class TestSelectSearchSources:

    def _sources(self):
        from suwayomi.models import Source
        return [
            Source(id="0", name="Local", lang="en", display_name="Local"),
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
            Source(id="4", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
        ]

    def test_empty_preferences_match_legacy_selection(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(self._sources(), "", 0, 3)]
        assert ids == ["1", "3", "4"]

    def test_language_preference_skips_ur_and_picks_zh_variant(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 3, langs=["zh"]
        )]
        # 再漫画 → MangaDex (ZH-HANS) → Rawkuma；MangaDex (UR) 是同一扩展的
        # 低优先级变体，被扩展去重跳过。
        assert ids == ["3", "2", "4"]

    def test_priority_order_and_explicit_variants(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 3,
            priority=["再漫画", "MangaDex (UR)", "MangaDex (ZH-HANS)", "再漫画"],
        )]
        assert ids == ["3", "1", "2"]

    def test_blocklist_wins_over_priority_and_default(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", "4", 3,
            priority=["Rawkuma"], blocklist=["Rawkuma"],
        )]
        assert "4" not in ids and ids

    def test_ambiguous_priority_is_skipped(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 2, priority=["MangaDex"]
        )]
        assert ids == ["1", "3"]

    def test_language_preference_fills_with_other_languages(self):
        from suwayomi.service import select_search_sources
        ids = [s.id for s in select_search_sources(
            self._sources(), "", 0, 4, langs=["zh"]
        )]
        # 中文源不足 4 个时用日文源补足；MangaDex (UR) 仍被扩展去重跳过。
        assert ids == ["3", "2", "4"]

    def test_config_wrapper_reads_string_lists(self):
        from suwayomi.service import select_search_sources_for_config
        config = {"search_sources": {
            "search_source_priority": "再漫画",
            "search_source_langs": "zh",
            "search_source_blocklist": "Rawkuma",
            "search_max_sources": "2",
        }}
        ids = [s.id for s in select_search_sources_for_config(self._sources(), config)]
        assert ids == ["3", "2"]

    def test_config_wrapper_defaults_to_five(self):
        from suwayomi.models import Source
        from suwayomi.service import select_search_sources_for_config
        sources = self._sources() + [
            Source(id="5", name="Komiic", lang="zh", display_name="Komiic (ZH)")
        ]
        ids = [s.id for s in select_search_sources_for_config(sources, {})]
        assert len(ids) == 5
```

`tests/test_service.py` 的 `search_best_match` 测试类追加：

```python
    @pytest.mark.asyncio
    async def test_batch_uses_language_preference_and_keeps_limit_three(self):
        from suwayomi.models import Source
        from suwayomi.service import search_best_match

        sources = [
            Source(id="1", name="MangaDex", lang="ur", display_name="MangaDex (UR)"),
            Source(id="2", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)"),
            Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        ]
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=sources)
        client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))

        await search_best_match(
            client,
            {"search_sources": {"search_source_langs": ["zh"]}},
            "安达与岛村",
        )

        called_ids = [c.args[0] for c in client.search_manga.await_args_list]
        assert called_ids == ["3", "2"]

    @pytest.mark.asyncio
    async def test_batch_rejects_blocked_source_filter(self):
        from suwayomi.models import Source
        from suwayomi.service import search_best_match

        blocked = Source(id="3", name="再漫画", lang="zh", display_name="再漫画 (ZH)")
        other = Source(id="1", name="MangaDex", lang="zh-Hans", display_name="MangaDex (ZH-HANS)")
        client = MagicMock()
        client.get_sources = AsyncMock(return_value=[blocked, other])
        client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))

        manga, err = await search_best_match(
            client,
            {"search_sources": {"search_source_blocklist": ["再漫画"]}},
            "安达与岛村",
            source_filter=blocked,
        )

        assert manga is None
        assert err == "未找到指定漫画源"
        client.search_manga.assert_not_awaited()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/test_service.py::TestSelectSearchSources -v`
Expected: FAIL（构造函数不接受 `priority`/`langs`/`blocklist`，或输出与旧逻辑不同）

- [ ] **Step 3: 实现选源管线**

`select_search_sources` 保持现有位置与旧参数，新增仅关键字参数。实现顺序：

1. `usable = [s for s in sources if str(s.id) != "0"]`，再 `usable = filter_blocked_sources(usable, blocklist)`。
2. `limit = _bounded_int(max_sources, 5, 1, 10)`。
3. hint 分支保持现状：非空时对 `usable` 做 `name`/`display_name` 子串或 `lang` 精确匹配，返回 `matches[:limit]`；无命中返回 `[]`。
4. `default_source_id` 分支保持现状；若该 id 因屏蔽已不在 `usable` 中，写一条 `logger.debug` 说明锁定被忽略，然后继续默认选源。
5. 置顶：遍历 `priority`，`resolve_source_ref(usable, ref)`；未命中/歧义调 `_warn_source_ref("置顶", ...)` 后跳过；按 `str(id)` 去重后加入 `selected`；**不按扩展去重**。
6. 自动补足：`rest` = `usable` 中未被选中的源，保持 API 顺序；语言排名 `langs` 下标（casefold，完全相等或以 `pref + "-"` 开头），未匹配为 `len(langs)`；扩展多样性按 API 顺序标记「该扩展是否已出现过（含置顶已选扩展）」→ 0/1；排序键 `(lang_rank, diversity_rank, api_index)`；贪心选取，跳过扩展已被代表的源，直到 `len(result) >= limit`。
7. 返回 `(selected + picked)[:limit]`，并写一条 `logger.debug`，包含最终源名顺序、上限与语言偏好（便于线上排查）。

扩展键沿用旧逻辑：`source.name.strip().casefold() or source.display_name.strip().casefold()`。

在 `service.py` 顶部从 `.config` 导入 `config_str_list`，新增：

```python
def select_search_sources_for_config(
    sources, config, *, source_hint: str = "", max_sources: int | None = None
) -> list[Source]:
```

内部读取 `default_source_id`、`search_max_sources`（缺省 5，经 `_bounded_int` 夹到 1–10）、`search_source_priority`、`search_source_langs`、`search_source_blocklist`，全部经 `config_str_list`，转调纯函数。

`search_best_match`：

- 取源后先 `sources = visible_sources_for_config(sources, config)`；为空返回 `(None, "当前没有可用的漫画源")`。
- `source_filter` 存在但 `str(source_filter.id)` 不在可见 id 集合 → 返回 `(None, "未找到指定漫画源")`，不发起搜索。
- 其余路径改用 `select_search_sources_for_config(sources, config, max_sources=3)`。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_service.py -v`
Expected: PASS（含既有 `test_default_sources_exclude_local_and_dedupe_variants`，仍为 `["1","3","4"]`）

- [ ] **Step 5: 提交**

```bash
git add suwayomi/service.py tests/test_service.py
git commit -m "feat(service): rank search sources by priority and language"
```

---

### Task 4: 命令与 AI 路径接入不可见屏蔽

**Files:**
- Modify: `main.py`（`list_sources`、`search_manga`、`batch_subscribe`、`_reset_after_config_change`、相关 import）
- Modify: `suwayomi/ai_service.py`（`search_manga_for_agent`、相关 import）
- Test: `tests/test_command_wiring.py`、`tests/test_ai_service.py`

**Interfaces:**
- Consumes: Task 2/3 的 `visible_sources_for_config`、`select_search_sources_for_config`、`reset_source_selection_warnings`。
- Produces: 无新公共接口；三条路径统一使用过滤后的源列表。

- [ ] **Step 1: 写失败测试**

`tests/test_command_wiring.py`：文件顶部补 `from suwayomi.models import Source`；给 `_plugin()` 补齐属性（`plugin._ai_state = {}`、`plugin._ai_send_locks = {}`、`plugin._card_cache = MagicMock()`、`plugin._card_cooldown_until = 0.0`、`plugin.sub_mgr.get_subscriptions = AsyncMock(return_value=[])`、`plugin.sub_mgr.subscribe = AsyncMock()`），新增：

```python
@pytest.mark.asyncio
async def test_list_sources_hides_blocked():
    plugin = _plugin()
    plugin.config = {"search_sources": {"search_source_blocklist": ["Rawkuma"]}}
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    out = [m async for m in plugin.list_sources(_event("/漫画 源"))]
    assert "再漫画 (ZH)" in out[0]
    assert "Rawkuma" not in out[0]


@pytest.mark.asyncio
async def test_list_sources_all_blocked_says_no_sources():
    plugin = _plugin()
    plugin.config = {"search_sources": {"search_source_blocklist": ["Rawkuma"]}}
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    out = [m async for m in plugin.list_sources(_event("/漫画 源"))]
    assert out == ["当前没有可用的漫画源。"]


@pytest.mark.asyncio
async def test_search_command_skips_blocked_sources():
    plugin = _plugin()
    plugin.config = {
        "search_sources": {"search_source_blocklist": ["Rawkuma"]},
        "search_result_ranking": False,
        "search_alias_expansion": False,
    }
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    plugin.client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))
    _ = [m async for m in plugin.search_manga(_event("/漫画 搜索 测试"), "测试")]
    called = [c.args[0] for c in plugin.client.search_manga.await_args_list]
    assert called == ["1"]


@pytest.mark.asyncio
async def test_blocked_source_hint_looks_like_missing_source():
    plugin = _plugin()
    plugin.config = {
        "search_sources": {"search_source_blocklist": ["Rawkuma"]},
        "search_result_ranking": False,
        "search_alias_expansion": False,
    }
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    plugin.client.search_manga = AsyncMock(return_value=MagicMock(mangas=[]))
    out = [m async for m in plugin.search_manga(
        _event("/漫画 搜索 测试 Rawkuma"), "测试"
    )]
    assert any("未找到名为「Rawkuma」的漫画源" in text for text in out)
    called = [c.args[0] for c in plugin.client.search_manga.await_args_list]
    assert called == ["1"]


@pytest.mark.asyncio
async def test_batch_blocked_source_name_is_treated_as_title(monkeypatch):
    plugin = _plugin()
    plugin.config = {"search_sources": {"search_source_blocklist": ["Rawkuma"]}}
    plugin.client.get_sources = AsyncMock(return_value=[
        Source(id="1", name="再漫画", lang="zh", display_name="再漫画 (ZH)"),
        Source(id="2", name="Rawkuma", lang="ja", display_name="Rawkuma (JA)"),
    ])
    mocked = AsyncMock(return_value=(None, "未找到匹配结果"))
    monkeypatch.setattr("plugin_pkg.main.search_best_match", mocked)

    _ = [m async for m in plugin.batch_subscribe(
        _event("漫画 批量订阅 咒术回战 Rawkuma")
    )]

    args = mocked.await_args.args
    assert args[2] == "咒术回战 Rawkuma"
    assert args[3] is None


def test_reset_after_config_change_clears_source_ref_warnings():
    plugin = _plugin()
    from suwayomi import service
    service._source_ref_warnings.add(("置顶", "MangaDex"))
    plugin._reset_after_config_change()
    assert service._source_ref_warnings == set()
```

`tests/test_ai_service.py` 新增：

```python
@pytest.mark.asyncio
async def test_agent_search_hides_blocked_sources():
    sources = [_source("1", "再漫画"), _source("2", "Rawkuma", "ja")]
    calls = []
    client = SimpleNamespace(get_sources=AsyncMock(return_value=sources))

    async def search(source_id, query):
        calls.append(str(source_id))
        return SearchResult(mangas=[])

    client.search_manga = search
    result = await search_manga_for_agent(
        client,
        {"search_sources": {"search_source_blocklist": ["Rawkuma"]}},
        "测试漫画",
    )

    assert [s["source_id"] for s in result["available_sources"]] == ["1"]
    assert calls == ["1"]


@pytest.mark.asyncio
async def test_agent_search_all_sources_hides_blocked_sources():
    sources = [_source("1", "再漫画"), _source("2", "Rawkuma", "ja")]
    calls = []
    client = SimpleNamespace(get_sources=AsyncMock(return_value=sources))

    async def search(source_id, query):
        calls.append(str(source_id))
        return SearchResult(mangas=[])

    client.search_manga = search
    await search_manga_for_agent(
        client,
        {"search_sources": {"search_source_blocklist": ["Rawkuma"]}},
        "测试漫画",
        search_all_sources=True,
    )

    assert calls == ["1"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/test_command_wiring.py tests/test_ai_service.py -v`
Expected: FAIL（Rawkuma 仍出现在列表/搜索调用中）

- [ ] **Step 3: 实现接入**

`main.py`：

- import 增加 `select_search_sources_for_config`、`visible_sources_for_config`、`reset_source_selection_warnings`；若 `select_search_sources` 不再使用则移除该 import。
- `list_sources`：取源后 `sources = visible_sources_for_config(sources, self.config)`；为空返回 `"当前没有可用的漫画源。"`。
- `search_manga`：取源后先过滤；原始为空保留「未找到已安装的漫画源。」，过滤后为空返回 `"当前没有可用的漫画源。"`；默认分支改为 `target_sources = select_search_sources_for_config(sources, self.config)`。
- `batch_subscribe`：取源后过滤；为空返回 `"当前没有可用的漫画源。"`；后续解析不变。
- `_reset_after_config_change`：追加 `reset_source_selection_warnings()`。

`suwayomi/ai_service.py`：

- import 增加 `select_search_sources_for_config`、`visible_sources_for_config`；保留 `select_search_sources` 的再导出（`tests/test_ai_service.py` 依赖）。
- `search_manga_for_agent`：取源后过滤；`available_sources` 基于过滤后的列表；`search_all_sources` 也基于过滤后的列表；默认分支调用 `select_search_sources_for_config(sources, config, source_hint=source_hint, max_sources=max_sources)`。

注意：`_source()` 测试助手生成 `display_name=name`，`Rawkuma` 作为 `name` 唯一命中，屏蔽可正常解析。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_command_wiring.py tests/test_ai_service.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add main.py suwayomi/ai_service.py tests/test_command_wiring.py tests/test_ai_service.py
git commit -m "feat(search): hide blocked sources across commands and AI tools"
```

---

### Task 5: WebUI 配置读写与设置页

**Files:**
- Modify: `web/api.py`（白名单、列表清洗、数值边界、import）
- Modify: `pages/dashboard/index.html`（新增「搜索选源」fieldset）
- Modify: `pages/dashboard/app.js`（名单字段序列化、textarea 收集）
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: Task 1 `config_str_list`、`set_config_value`、`flatten_config`。
- Produces: 4 个键可经 `GET/POST /config`（插件 Bridge API）读写；列表字段接受数组或逗号/换行字符串。

- [ ] **Step 1: 写失败测试**

`tests/test_web_api.py` 追加：

```python
@pytest.mark.asyncio
async def test_config_post_search_sources_lists_and_limit():
    cfg = FakeConfig({"server_url": "http://old:4567"})

    result = await api_config_post(cfg, {
        "server_url": "http://new:4567",
        "search_source_priority": ["拷贝漫画", "再漫画"],
        "search_source_langs": "zh, zh-Hans",
        "search_source_blocklist": [" Rawkuma ", "Rawkuma"],
        "search_max_sources": 99,
    }, AsyncMock())

    assert result["success"] is True
    group = cfg["search_sources"]
    assert group["search_source_priority"] == ["拷贝漫画", "再漫画"]
    assert group["search_source_langs"] == ["zh", "zh-Hans"]
    assert group["search_source_blocklist"] == ["Rawkuma"]
    assert group["search_max_sources"] == 10  # 超上限钳到 10


@pytest.mark.asyncio
async def test_config_post_search_max_sources_minimum():
    cfg = FakeConfig({"server_url": "http://old:4567"})
    await api_config_post(cfg, {
        "server_url": "http://new:4567",
        "search_max_sources": 0,
    }, AsyncMock())
    assert cfg["search_sources"]["search_max_sources"] == 1


def test_config_get_returns_search_sources_keys():
    cfg = FakeConfig({
        "search_sources": {
            "search_source_priority": ["拷贝漫画"],
            "search_source_langs": ["zh"],
            "search_source_blocklist": [],
            "search_max_sources": 5,
        },
    })
    out = api_config_get(cfg)
    for key in (
        "search_source_priority", "search_source_langs",
        "search_source_blocklist", "search_max_sources",
    ):
        assert key in out
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run pytest tests/test_web_api.py -v -k search_sources`
Expected: FAIL（键被白名单丢弃）

- [ ] **Step 3: 实现 API 与页面**

`web/api.py`：

- `ALLOWED_CONFIG_KEYS` 加 4 键。
- 新增 `LIST_CONFIG_KEYS = {"search_source_priority", "search_source_langs", "search_source_blocklist"}`。
- `NUMERIC_CONFIG_KEYS["search_max_sources"] = 1`；`MAX_NUMERIC_CONFIG_KEYS["search_max_sources"] = 10`。
- 在写配置循环的枚举检查之后加：`if key in LIST_CONFIG_KEYS: value = config_str_list(value)`；从 `suwayomi.config` 导入 `config_str_list`（与 `flatten_config`/`set_config_value` 同一导入处）。

`pages/dashboard/index.html`：在「高级」fieldset 之前新增：

```html
<fieldset>
  <legend>搜索选源</legend>
  <div class="form-group">
    <label for="cfg-search_source_priority">置顶源（每行一个，按顺序优先）</label>
    <textarea id="cfg-search_source_priority" name="search_source_priority"
      rows="3" placeholder="拷贝漫画&#10;再漫画"></textarea>
  </div>
  <div class="form-group">
    <label for="cfg-search_source_langs">语言偏好（每行一个，如 zh / zh-Hans / en）</label>
    <textarea id="cfg-search_source_langs" name="search_source_langs"
      rows="3" placeholder="zh&#10;zh-Hans"></textarea>
  </div>
  <div class="form-group">
    <label for="cfg-search_source_blocklist">屏蔽源（每行一个；用户侧视为不存在）</label>
    <textarea id="cfg-search_source_blocklist" name="search_source_blocklist"
      rows="3" placeholder="Rawkuma"></textarea>
  </div>
  <div class="form-group">
    <label for="cfg-search_max_sources">搜索源数上限</label>
    <input type="number" id="cfg-search_max_sources" name="search_max_sources" min="1" max="10">
  </div>
</fieldset>
```

`pages/dashboard/app.js`：

- 文件顶部加 `const LIST_CONFIG_KEYS = new Set([...]);`（3 个列表键）。
- 提交处理：`form.querySelectorAll('input, select')` → `form.querySelectorAll('input, select, textarea')`；对 `LIST_CONFIG_KEYS` 的字段执行 `el.value.split(/[\n,，]+/).map(s => s.trim()).filter(Boolean)`，其余保持原逻辑。
- `loadConfig`：`el.value = Array.isArray(value) ? value.join('\n') : value;`。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_web_api.py -v`
Expected: PASS

- [ ] **Step 5: 静态检查前端脚本**

Run: `node --check pages/dashboard/app.js`
Expected: 无输出（语法通过）。若环境未安装 node，改为在设置页手动保存一次并确认回显（记录在 PR 说明中）。

- [ ] **Step 6: 提交**

```bash
git add web/api.py pages/dashboard/index.html pages/dashboard/app.js tests/test_web_api.py
git commit -m "feat(webui): edit search source preferences"
```

---

### Task 6: 文档同步

**Files:**
- Modify: `README.md`
- Modify: `docs/dev/development.md`
- Modify: `AGENTS.md`
- Modify: `CHANGELOG.md`

**Interfaces:**
- Consumes: Task 1–5 的最终配置键、行为语义。
- Produces: 无代码接口。

- [ ] **Step 1: 更新 README**

- 配置表新增 4 行：键、类型、默认值、说明（置顶顺序、语言前缀匹配、硬屏蔽不可见、命令路径上限 1–10）。
- 搜索命令说明补一句：未指定源时按 `search_sources` 配置取最多 N 个源；不配置则与旧版一致。
- 明确 `default_source_id` 与屏蔽冲突时屏蔽优先（用户侧表现为该锁定失效）。

- [ ] **Step 2: 更新开发文档**

`docs/dev/development.md`：

- 重写命令路径 ① 选源：`split_search_query` → 可见源过滤 → 提示/置顶/语言/扩展去重 → 上限。
- 修正第 ⑥ 步「探针 × 全部源」为「探针 × `target_sources`」。
- 记录 `search_sources` 组、`select_search_sources_for_config`、`visible_sources_for_config`、`resolve_source_ref` 的职责。

- [ ] **Step 3: 更新 AGENTS.md**

- Key Helpers 增补三个新函数；Critical Quirks 增补「屏蔽在用户侧等于源不存在」与「配置默认值表兼作 schema 一致性来源」。

- [ ] **Step 4: 更新 CHANGELOG**

在 `## [Unreleased]` 下新增 `### Added`：搜索选源配置组、显示名引用、语言优先、不可见硬屏蔽、命令源数上限。

- [ ] **Step 5: 提交**

```bash
git add README.md docs/dev/development.md AGENTS.md CHANGELOG.md
git commit -m "docs: document search source preferences"
```

---

## 验证与收尾

- [ ] 运行全量单测：

```bash
uv run pytest tests/test_pack.py tests/test_models.py tests/test_client.py tests/test_downloader.py tests/test_list_chapters.py tests/test_chapter_view.py tests/test_cards.py tests/test_card_commands.py tests/test_subscription.py tests/test_web_api.py tests/test_batch_subscribe.py tests/test_push.py tests/test_service.py tests/test_resolve_manga.py tests/test_search_index_lookup.py tests/test_unsubscribe.py tests/test_subscribe_command.py tests/test_command_wiring.py tests/test_updater.py tests/test_ai_service.py tests/test_ai_tools.py tests/test_help.py tests/test_live_skip.py tests/test_t2i.py tests/test_config.py tests/test_config_reset.py tests/test_ranking.py tests/test_bangumi.py tests/test_search_ranking.py -v
```

Expected: 全绿。

- [ ] 语法检查：

```bash
python -c "import ast; ast.parse(open('main.py', encoding='utf-8').read()); ast.parse(open('suwayomi/service.py', encoding='utf-8').read()); ast.parse(open('suwayomi/config.py', encoding='utf-8').read()); ast.parse(open('web/api.py', encoding='utf-8').read()); print('OK')"
```

Expected: `OK`

- [ ] 手工冒烟（可选，需本机 AstrBot + Suwayomi）：配置本实例的 4 个键后执行 `/漫画 搜索 测试`，确认只查询 拷贝漫画/再漫画/Komiic/NoyAcg/MangaDex (ZH-HANS)，`/漫画 源` 不出现 Rawkuma。
