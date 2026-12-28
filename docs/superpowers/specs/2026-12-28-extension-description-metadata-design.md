# 清理扩展简介中的 tachiyomix 1.7 回退元数据

## 背景与目标

keiyoushi 扩展已迁移到 tachiyomix 1.7 的结构化漫画字段（`altTitles`、`rating`、`stats`、`extraInfo`、`externalLinks` 等）。当宿主（Suwayomi-Server 目前仍为 Extension API 1.6）缺少这些字段时，扩展核心 `keiyoushi.source.model.SManga.libDescription()` 会用 `MarkdownDescription` 将这些字段拼回 `description`：

- 开头：评分行（`★★★★✬ 8.6 (12)`）与/或统计行（`👁 808,601 · 🔖 11,087`）
- 中间：原始简介
- 结尾：`**Label:** value` 额外信息段、`**Alternative Names:**` 列表、`**Links:**` 列表

目标：在插件展示/摘要层只保留简介正文，不修改 Suwayomi 返回的原始 `Manga.description`，且在 Suwayomi 未来支持 1.7 字段（description 不再含元数据）或部分支持时保持兼容（无标记时原样返回）。

## 方案选择

1. **在展示层按已知 fallback 格式剥离元数据（选用）**：纯函数解析，卡片与 AI 摘要共用；不依赖新接口，向前兼容。
2. 解析成结构化字段再分别展示（未选）：依赖扩展文本格式，较脆弱，且当前需求只需干净简介。
3. 等待 Suwayomi 升级 1.7（未选）：目前无可见实现/时间表。

## 设计

新增 `suwayomi/description.py`，提供：

- `extract_synopsis(text: Any) -> str`

处理规则（保守、幂等）：

1. 统一换行并去掉首尾空白。
2. 删除文末已知的 fallback 段落（可组合，顺序为额外信息、别名、链接）：
   - `**Links:**` + 后续 `- ...` 列表项；
   - `**Alternative Names:**` + 后续 `- ...` 列表项；
   - 单行/段落形式的 `**Label:** value` 字段（多个字段以 ` · ` 连接）。
3. 删除开头的评分行和/或统计行；仅当其后为段落边界或文本结束时才删除，避免误伤正文首行。
4. 返回剩余简介（可为空字符串）。

调用点：

- `suwayomi/cards.py::clean_description`：先调用 `extract_synopsis`，再执行现有 HTML 清理、空白折叠和截断。
- `suwayomi/ai_service.py::manga_to_agent_dict`：使用净化后的简介并按现有规则截断到 500 字。
- `Manga.description` 保持原始值，便于未来 Suwayomi 暴露结构化字段时扩展。

## 测试

- 新增 `tests/test_description.py`：覆盖真实漫画 103 格式、评分+统计、仅统计、额外信息/别名/链接组合、仅元数据、干净简介不变、幂等、CRLF、非开头统计文本不误删等。
- 更新 `tests/test_cards.py`：卡片 `clean_description` 去除元数据后渲染干净简介。
- 更新 `tests/test_ai_service.py`：`manga_to_agent_dict` 返回净化后的简介。
