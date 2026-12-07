# 搜索选源策略设计（部署级偏好 + 硬屏蔽）

- 日期：2026-12-07
- 状态：待批准
- 相关：`/漫画 搜索`、AI 搜索工具、`/漫画 批量订阅`

## 1. 意图

默认搜索源要反映「部署者希望用户读到什么语言/哪些源」，而不是按 Suwayomi 返回的源 ID 顺序抽签。

典型实例（100.87.49.15:9330）：装了 67 个可用源，其中 48 个是 MangaDex 的语言变体。当前算法按扩展名去重后，MangaDex 的代表是 ID 最小的 `MangaDex (UR)`，日文源 `Rawkuma` 也稳定入选；中文源 `拷贝漫画` 反而被 5 源上限挤掉。对以中文漫画为主的部署，这个默认结果没有意义。

部署者已确认：

- 采用「置顶 + 语言偏好 + 屏蔽 + 上限」混合管线；
- 源引用使用**显示名**（辅以 `ID:` 逃生口）；
- **屏蔽是硬屏蔽且对用户不可见**：被屏蔽源从一切搜索面消失，表现与“未安装该源”一致，不暴露“已被管理员屏蔽”；
- 新配置**单独一组**，不再往已臃肿的 `advanced` 组里塞；
- 实现遵循**最小改动**：不搬动既有配置键，不重构命令调度。

## 2. 现状与根因

代码：`suwayomi/service.py:select_search_sources`（命令、AI、批量订阅共用）。

1. **扩展去重把语言变体当成重复项**：48 个 MangaDex 版本共用 `name="MangaDex"`，去重只保留第一个，即 API/DB 顺序里 ID 最小的 `(UR)`。等价于随机挑语言。
2. **选源完全不看 `lang`**：语言是选源最直接的信号，但排序只用「扩展是否首次出现」与 API 顺序。
3. **缺少人工优先级与屏蔽**：`default_source_id` 只能锁死一个源，无法表达「拷贝漫画优先于再漫画」「不要 Rawkuma」。
4. **上限硬编码 5 / 3**：命令 5、批量订阅 3，均不可配。
5. **显式指定绕过选源**：命令、批量订阅的源名、AI 的 `search_all_sources` 都直接使用源，屏蔽若只做在默认池里就不是保证。

现有 `match_source_hint`（`service.py:446`）提供显示名前缀/语言码匹配，语义是「第一个命中」——适合人类临时输入，不适合持久化配置（猜错会一直错）。

## 3. 目标与非目标

### 目标

- 部署者可配置：源置顶、语言偏好、硬屏蔽、命令搜索源数上限。
- 屏蔽在用户视角等于“这个源不存在”：源列表不显示、源名提示按未命中处理、AI 可选源里没有，不提供专门的“已屏蔽”提示。
- 默认配置（全空 + 5）下行为与现状逐条一致，升级无感。
- 显示名引用鲁棒：重命名、语言变体歧义、全角/大小写/空格差异、手改配置导致的类型漂移，都不能让搜索崩溃或静默选错。
- 命令、AI 工具、批量订阅三条路径共用同一套选源与屏蔽结果。
- 未解析/歧义的配置项给出一次性可诊断日志（含候选），不刷屏。

### 非目标

- 不做会话级/用户级偏好（已确认部署级单份配置）。
- 不做按查询语言自动路由（可作后续独立特性）。
- 不做源质量评分、健康检查或自动探测。
- 不改搜索结果的相关度排序与展示条数。
- **不搬动 `advanced` 组里的既有 `search_*` 键**（跨组迁移有数据风险）；新组只装本次新增的 4 个键。若以后要整理旧键，另做一次带读回退的迁移。
- 屏蔽只作用于「搜索发现」，不影响已订阅漫画的更新检查、阅读与下载。

## 4. 备选方案与选择

| 方案 | 配置 | 优点 | 缺点 |
|---|---|---|---|
| A 语言偏好 + 黑名单 | `search_source_langs`、`search_source_blocklist` | 改动最小、零维护、自动纳入新中文源 | 同语言内仍是 ID 顺序，拷贝漫画排不到再漫画前面；无法表达单源置顶 |
| B 显式有序列表 | `search_source_order` | 完全可预测 | 全部维护责任在部署者；新源默认不可见；列表外无兜底 |
| C 混合排序管线（选中） | 置顶 + 语言 + 屏蔽 + 上限 | 语言兜底零维护，置顶只写真正在意的源；三者默认空即回退现状 | 配置面与实现比 A 大 |

选择 C。源引用使用 `Source.display_name`（如 `拷贝漫画 (ZH)`、`MangaDex (ZH-HANS)`），另接受 `ID:<源ID>` 作为精确逃生口。

## 5. 详细设计

### 5.1 新增配置组 `search_sources`（搜索选源）

新建顶层组 `search_sources`，**只放本次新增的 4 个键**；`advanced` 与其它组一个键都不动。

| 键 | 类型 | 默认 | 范围 | 含义 |
|---|---|---|---|---|
| `search_source_priority` | list[str] | `[]` | ≤20 项 | 置顶源引用，顺序即优先级 |
| `search_source_langs` | list[str] | `[]` | ≤20 项 | 语言偏好，顺序即优先级；`zh` 匹配 `zh` / `zh-Hans` / `zh-Hant` |
| `search_source_blocklist` | list[str] | `[]` | ≤20 项 | **硬屏蔽**源引用（显示名或 `ID:`） |
| `search_max_sources` | int | `5` | 1–10 | 仅 `/漫画 搜索` 的源数上限；批量订阅保持 3，AI 仍用 `ai_max_sources` |

`_conf_schema.json` 新增：

```json
"search_sources": {
  "description": "搜索选源",
  "type": "object",
  "items": { "...4 个键..." }
}
```

为满足 `tests/test_config.py:test_legacy_defaults_match_schema` 的既有约束（分组键默认值必须有同值的 invisible 平铺项），4 个键同时加入 `_LEGACY_KEY_DEFAULTS` 与 schema 顶层 `invisible: true` 项。这带来两个附带好处：

- 不放松任何现有测试；
- 手改顶层平铺键（如 `"search_source_langs": "zh,en"`）会在下次加载时被 `migrate_legacy_config` 同步进分组。

### 5.2 列表值归一化（鲁棒性入口）

`config.py` 新增 `config_str_list(value, *, max_items=20) -> list[str]`：

- `None` / 非 list、str 的标量 → `[]`（不猜测）；
- list/tuple → 仅保留字符串元素；
- str → 按换行或中英文逗号切分（兼容核心表单与手改配置）；
- 每项 `NFKC` + `strip()` + 内部连续空白折叠；
- 去空、按 casefold 去重（保留首次出现）、截断到 `max_items`；
- 绝不抛异常。

单测覆盖 list/str/None/混合类型/逗号与换行/去重/上限。

### 5.3 显示名引用解析

`service.py` 新增（`unicodedata` 已导入，无需新依赖）：

```python
def resolve_source_ref(sources, ref) -> tuple[Source | None, str, list[str]]
```

返回 `(source, reason, candidates)`，`reason ∈ {"ok","no_match","ambiguous","invalid"}`。匹配层级（先 NFKC + casefold + 空白折叠）：

0. `ID:<数字>`：大小写不敏感、容忍全角冒号；`str(source.id)` 精确匹配。裸数字不算 ID（与现有引用语法一致）。
1. **完整显示名精确匹配**：`MangaDex (ZH-HANS)`。
2. **扩展名精确匹配**：仅当该 `name` 恰好对应一个源时成立（`再漫画` 唯一；`MangaDex` → 48 个，进入歧义）。
3. **显示名去语言后缀精确匹配**：去掉末尾 `\s*\([^)]*\)$` 后比较（`再漫画 (ZH)` → `再漫画`）。
4. **唯一前缀匹配**：对完整显示名、显示名核心、扩展名做前缀；候选去重后恰好 1 个才算命中。

始终排除 Local（`id == "0"`）。失败时 `candidates` 给出最多 5 个显示名，便于日志与提示。

**歧义策略按用途区分（刻意不同）：**

- **置顶列表**：歧义/未命中 → 跳过该项 + 一次性 warning（列出候选），继续后续项。
- **屏蔽列表**：歧义 → **不屏蔽** + 一次性 warning。宁可少屏蔽一个，也不能因歧义误杀一组源。
- **命令源名提示**：保留现有「第一个命中」语义（现有 7 个测试不改），只复用归一化与前 4 层匹配，不做唯一性要求。否则 `MangaDex` 会因 48 个变体变成“源不存在”。

一次性告警：`service.py` 模块级 `_source_ref_warnings: set[tuple[str, str]]`；插件配置保存后调用 `reset_source_selection_warnings()`（与 `_t2i_endpoint_warned` 的重置模式一致）。测试提供该 reset。

### 5.4 选源管线

`select_search_sources(...)` 保留纯函数形态，新增关键字参数 `priority=(), langs=(), blocklist=()`（默认空 = 旧行为）。新增 `select_search_sources_for_config(sources, config, *, source_hint="", max_sources=None)` 读配置并调用纯函数。

```
1. usable = 去掉 Local（id == "0"）
2. usable = filter_blocked_sources(usable, blocklist)   # 被屏蔽源视为不存在
3. 若 source_hint 非空：
     沿用现有 hint 分支（name/display_name/lang 子串匹配，最多 max_sources 个）
     无命中 → 返回 []（AI 报“没有匹配的可用漫画源”，不回退）
4. 若 default_source_id 非 0 且源存在且未被屏蔽：只搜该源
     （被屏蔽 → 忽略锁定 + 一次性 warning）
5. 置顶：按 priority 顺序解析、按 id 去重后加入；
     置顶项不受扩展去重限制（显式要多个 MangaDex 语言版本是允许的）
6. 自动补足：剩余源按 (语言偏好排名, 扩展多样性, API 原始顺序) 排序后贪心选取；
     扩展已被任一已选源代表时跳过其余变体
     语言排名 = langs 中第一个匹配项下标，未匹配 = len(langs)
7. 截断到 max_sources
```

关键语义：

- `langs` 为空 → 所有源语言排名相同，步骤 6 退化为「先各扩展首现、再变体、保持 API 顺序」，与现状输出逐条一致。
- `langs` 非空 → 偏好语言排前，未匹配语言排最后但**仍参与补足**（中文源不足时用其它语言填满）。
- 语言匹配：偏好项与源 `lang` casefold 后完全相等，或源 lang 以 `pref + "-"` 开头。
- 扩展多样性只约束自动补足：先覆盖不同扩展，名额未满时再按排序用变体补足（`langs` 为空时即与旧版 primary+variants 逐条一致）；置顶项不参与扩展去重。

### 5.5 硬屏蔽 = 从搜索面消失

不在各入口写“已屏蔽”分支，只在边界做一次过滤：`filter_blocked_sources(sources, blocklist) -> list[Source]` 移除被屏蔽源。之后的既有逻辑（`match_source_hint`、选源、AI `available_sources`、批量订阅源名解析）都按“这个源不存在”自然运行，不需要新增判断或提示。

| 位置 | 效果 |
|---|---|
| `/漫画 源` | 列表不显示被屏蔽源，编号连续 |
| `/漫画 搜索 X 源名` | 源名匹配不到 → 走既有的「未找到名为「X」的漫画源，已将其作为关键词继续搜索」 |
| `/漫画 搜索 X`（默认） | 选源池不含屏蔽源 |
| `/漫画 批量订阅 ... 源名` | 源名匹配不到 → 该词按漫画名处理（与不存在的源一致） |
| AI `available_sources` / `source_hint` / `search_all_sources` | 全部基于过滤后的列表；提示不命中即「没有匹配的可用漫画源」 |
| `default_source_id` | 指向屏蔽源时找不到 → 忽略锁定，回退默认选源（debug 日志） |
| `search_best_match(source_filter)` | 兜底：`source_filter` 不在可见列表 → 返回「未找到指定漫画源」 |

不应用过滤的范围（避免误伤既有数据）：订阅列表的源名展示、更新检查、阅读、下载继续使用完整源列表。否则屏蔽一个源会让已有订阅显示异常或停止更新。

管理员诊断：被屏蔽引用歧义/未命中仍写一次性 warning；全部源被屏蔽时打 warning，用户侧只看到通用的「当前没有可用的漫画源」。

### 5.6 本实例的预期结果

```json
"search_source_priority": ["拷贝漫画", "再漫画"],
"search_source_langs": ["zh", "zh-Hans", "zh-Hant"],
"search_source_blocklist": ["Rawkuma"],
"search_max_sources": 5
```

取源顺序：`拷贝漫画 (ZH)` → `再漫画 (ZH)` → `Komiic (ZH)` → `NoyAcg (ZH-HANT)` → `MangaDex (ZH-HANS)`。
`MangaDex (UR)` 因语言不匹配、`Rawkuma` 因硬屏蔽出局；`MangaDex` 仍以中文变体保留。

不配置任何新键时：与当前完全一致（含 MangaDex UR 入选这一既有行为）。

### 5.7 空结果

- 命令：可见源列表为空（全部被屏蔽）→ 「当前没有可用的漫画源」；有可见源但选源结果为空 → 既有“未找到相关漫画”。
- AI：沿用「没有匹配的可用漫画源」。
- 批量订阅：返回「当前没有可用的漫画源」，不逐本重试。
- 三种情况都只给通用文案，不提及屏蔽；原因写 admin warning 日志。

## 6. 最小改动实现清单

按「新增 > 复用 > 修改」排序，尽量不碰既有代码路径：

| 文件 | 改动 | 规模 |
|---|---|---|
| `suwayomi/config.py` | `CONFIG_GROUPS` 加 `search_sources`（4 键）；`_LEGACY_KEY_DEFAULTS` 加 4 个默认值；新增 `config_str_list` | ~30 行，纯新增 |
| `_conf_schema.json` | 新增 `search_sources` 组（4 项）+ 4 个 invisible 平铺项 | ~45 行，纯新增 |
| `suwayomi/service.py` | 新增归一化、核心名提取、`resolve_source_ref`、`filter_blocked_sources`、`reset_source_selection_warnings`；`select_search_sources` 加 3 个可选参数并过滤屏蔽；新增 `select_search_sources_for_config`；`match_source_hint` 内部换成共用归一化（语义不变） | ~120 行；核心函数只插入屏蔽过滤，不重写排序 |
| `main.py` | `list_sources`、`search_manga`、`batch_subscribe` 在取到源后统一 `filter_blocked_sources`（之后全部走既有逻辑）；`search_manga` 改用 `select_search_sources_for_config`（上限取配置）；配置保存回调里 reset 告警；可见源为空时给通用文案 | ~12 行 |
| `suwayomi/ai_service.py` | 过滤 `available_sources` 与 `search_all_sources`；默认分支改用 wrapper | ~8 行 |
| `suwayomi/service.py:search_best_match` | 传配置偏好（上限仍 3）；过滤源列表并兜底拒绝被屏蔽的 `source_filter` | ~5 行 |
| `web/api.py` | `ALLOWED_CONFIG_KEYS` 加 4 键；新增 `LIST_CONFIG_KEYS` 与清洗；`search_max_sources` 进数值上下限 | ~12 行 |
| `pages/dashboard/index.html` | 新增「搜索选源」fieldset：3 个 textarea（每行一项）+ 1 个 number | ~25 行 |
| `pages/dashboard/app.js` | `querySelectorAll` 加 `textarea`；提交时 list 键拆行/逗号；加载时数组 join | ~15 行 |
| 文档 | README 配置表、`docs/dev/development.md` 选源章节（并修正“探针 × 全部源”的过时描述）、AGENTS.md、CHANGELOG | 按清单 |

明确**不做**的事（最小改动的一部分）：

- 不把 `default_source_id`、`search_result_ranking` 等既有键迁进新组；
- 不重写 `main.py` 的源名解析逻辑，只在取源后过滤一次，让源名“自然不存在”；
- 不为屏蔽写任何专门的提示/错误分支（用户侧不可见）。
- 不引入新依赖（`unicodedata`/`re` 已在 `service.py`）；
- 不改 `search_best_match` 的搜索循环，只换选源调用与加兜底检查；
- 不为列表项造 tag 输入组件，textarea 每行一项足够。

## 7. 错误处理与可观测性

- 配置值类型错误 → 归一化为空列表/默认上限，搜索继续。
- 置顶项未命中/歧义 → 跳过 + 一次性 warning（含候选）：`置顶源「MangaDex」匹配到 48 个源（如 MangaDex (UR)、MangaDex (ZH-HANS)…），已跳过，请改用完整显示名或 ID:`。
- 屏蔽项歧义 → 不屏蔽 + 一次性 warning。
- `search_max_sources` 非法/越界 → 夹到 1–10。
- `default_source_id` 指向屏蔽源 → 忽略锁定 + 一次性 warning。
- 最终选源列表写 `logger.debug`（源名、顺序、上限），便于线上排查。

## 8. 测试计划

- `resolve_source_ref`：完整显示名、扩展名唯一/歧义、核心名、唯一前缀、`ID:`（全角冒号/大小写）、NFKC 全角、大小写、多余空白、Local 排除、候选截断。
- `config_str_list`：list/str/None/混合类型/中英文逗号与换行/去重/上限。
- `select_search_sources`：
  - 空配置与旧算法逐源一致（回归，钉住现状）；
  - 屏蔽优先于置顶与 `default_source_id`；
  - 置顶顺序、按 id 去重、显式多语言版本不被扩展去重；
  - `langs=["zh"]` 下 MangaDex 选 `ZH-HANS` 而非 `UR`；
  - 语言不足时其它语言补足；
  - 上限截断与越界夹取；
  - 命令提示命中时置顶/语言偏好不参与。
- `select_search_sources_for_config`：字符串形式列表、缺键、坏类型。
- `match_source_hint`：现有 7 个测试保持通过；补 NFKC/空白用例。
- 硬屏蔽（不可见）：`/漫画 源` 不出现；命令源名按“未找到该源”处理；批量订阅源名按漫画名处理；AI `available_sources`/`search_all_sources`/`source_hint` 均看不到；`search_best_match(source_filter)` 兜底拒绝；`default_source_id` 回退；订阅展示/更新/阅读/下载不受影响。
- 接线：`main.search_manga` 上限取配置（`test_command_wiring.py`）；AI/批量订阅共享偏好（`test_ai_service.py` / `test_service.py`）。
- `web/api.py`：列表清洗、`search_max_sources` 边界。
- `test_config.py`：新组默认值与 invisible 平铺项的一致性断言保持通过。
- 集成测试：用本实例配置断言前 5 源顺序（可跳过，避免依赖具体环境）。

## 9. 兼容与迁移

- 4 个新键默认值 = 旧行为；无迁移脚本。分组新键缺失时 `get_config_value` 回退调用方默认值。
- 新键的 invisible 平铺项让它同时支持手改平铺与分组两种写法。
- `default_source_id` 语义保留（单源锁定），与屏蔽冲突时屏蔽优先。
- 命令上限默认 5、批量订阅固定 3、AI 用 `ai_max_sources`，三者互不影响。

## 10. 留给实现者的决定

- 一次性告警集合放 `service.py` 模块级（单线程事件循环内 `set.add` 足够）；测试用 reset 函数隔离。
- 是否在 `/漫画 源` 输出中标记已置顶/屏蔽（可做可不做，不影响主流程）。
- 列表 textarea 的占位文案与顺序提示（建议在 hint 中给出本实例式示例）。
