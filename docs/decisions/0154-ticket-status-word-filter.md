# ADR-0154：工单查询按状态词过滤

## 背景

`query_tickets` 的 schema 从 [ADR-0029](0029-ticket-self-service-query.md) 起就有可选
`status`（`open` / `in_progress` / `resolved` / `closed`），仓储、列表和回答层也都
按状态过滤。但 `rule_plan` 的工单分支只写 `{"limit": 5}`：mock 模式没有模型，
真实模式也只在模型主动传 `status` 时生效。用户问「我已解决的工单」时，列表仍会
列出名下全部工单，回答中的「共有 N 张」也不是该状态的 N 张。

## 备选方案

| 方案 | 结论 |
|---|---|
| 依赖模型传 `status` | 不采纳：mock 模式和模型降级路径没有模型，能力不可用 |
| 新加工单状态意图 | 不采纳：`query_tickets` 是同一个只读查询，拆意图只会让分类表更复杂 |
| 在 finalize 里按问句词过滤已取回的列表 | 不采纳：取回条数受 `limit` 限制，过滤后可能漏掉窗口外的记录；过滤应下推到查询 |
| 规则计划从问句显式状态词推断 `status` | 采纳 |

## 决策

1. `classify.py` 增加 `TICKET_STATUS_FILTERS`，按顺序匹配：
   - `closed`：已关闭 / 关闭了 / 关单了；
   - `resolved`：已解决 / 解决了 / 已完成 / 处理完了；
   - `in_progress`：处理中 / 正在处理 / 进行中 / 已受理；
   - `open`：待处理 / 未处理 / 还没处理 / 排队中。
2. 新增 `ticket_status_from_query(query)` 返回上述状态或 `None`。只收显式状态词，
   「处理到哪」「进度怎么查」不带状态，保持查全部。
3. `wants_ticket_status()` 在原有进度词之外，要求「显式状态词 + 工单语境
   （工单 / 报修 / 单号）」同时出现才视为查单意图；否则「我已解决的工单」不会被
   规则计划选中，而「如何处理中文字符」也不会误判成查工单。
4. `rule_plan` 的列表分支设置 `status`；有 `ticket_id` 时仍按单号查详情，
   `status` 不参与（工具 schema 只在列表模式使用它）。
5. 总数、空结果、完成日期、处理人、问题摘要等回答口径沿用 ADR-0150/0151/0152/0153；
   本次不改工具 schema、不改仓储、无迁移。

## 后果

- 「我已解决的工单」「处理中的工单」「待处理的工单」「已关闭的工单」会得到真正的
  状态过滤；回答中的总数也按该状态计数。
- 没有显式状态词的「我的工单处理到哪了」仍返回全部，不会把「处理到哪」误判为
  `in_progress`。
- 同一句里既有状态词又有明确开单动作时，仍按 `INTENT_TICKET` 走写操作（既有规则优先）。
- 未新增按状态排序、分页或状态中文标签的接口；工具 schema 的枚举仍是四个英文值。

## 验证

- `server/tests/test_agent_graph.py` 新增
  `test_rule_plan_filters_ticket_list_by_status_words`：四种状态词分别得到
  `resolved` / `in_progress` / `open` / `closed`，args 含 `limit=5` 和对应 `status`。
- 新增 `test_rule_plan_ignores_status_words_without_ticket_context`：没有「工单 /
  报修 / 单号」语境的「如何处理中文字符」「已完成的培训有哪些」不会被选中
  `query_tickets`。
- 原有「我的工单处理到哪了」用例仍断言 `args == {"limit": 5}`，锁定不带状态。
- 默认全量 **545 passed + 43 skipped**、PG-only **585 passed + 3 skipped**、
  PG+Redis **588 passed**；`ruff check` / `ruff format --check` 211 files、
  `mypy app` 119 files 通过；前端未改 42 files/212 tests、build 2960。

## 待定

- 是否支持「已解决且最近 7 天」这类组合条件；当前只支持单个状态。
- 是否把状态词写入回答的中文标签；当前沿用 `finalize` 的固定映射。
