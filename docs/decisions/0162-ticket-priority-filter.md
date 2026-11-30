# ADR-0162：工单列表按优先级过滤

## 背景

`query_tickets` 的 schema 已支持 `status`，但用户问「我的高优先级工单」「P0 的工单」时，
规则计划仍会列出名下全部工单；列表回答虽然显示每条优先级，却不能按优先级收窄。
优先级是工单最常用的筛选维度之一，且数据已在 `tickets.priority`，不需要新表。

## 备选方案

1. **只在前端/回答层过滤**：工具仍返回最多 5 条，前端再筛会漏掉不在前 5 的高优先级单。
2. **新增独立查询工具**：会重复分页、身份注入与权限边界，收益低。
3. **在 `query_tickets` 增加 `priority` 过滤**（采纳）：与 `status` 同层，仓储 list/count 同口径。
4. **按优先级排序而不过滤**：能先看到高优单，但用户明确说「只看 P1」时仍然混入其他单。

## 决策

1. `query_tickets` 增加可选 `priority`，枚举 `P0/P1/P2/P3`；只在列表模式生效，
   给 `ticket_id` 时仍查单张详情。
2. 仓储 `list_for_requester` 与 `count_for_requester` 增加 `priority`：
   内存按 `ticket["priority"] == priority`；PG `where(Ticket.priority == priority)`；
   列表仍按 `created_at DESC, id DESC`。
3. 规则计划从问句推导优先级：
   - `P0`–`P3` 直接匹配（大小写不敏感）；中文紧邻的「P0工单」也算，
     但排除 `IP0` / `P10` 这类相邻 ASCII/数字；
   - 「最高优先级 / 非常紧急 / 特别紧急」→ `P0`；
   - 「高优先级 / 高优 / 紧急」→ `P1`；
   - 「普通优先级 / 中优先级 / 普通」→ `P2`；
   - 「低优先级 / 低优」→ `P3`。
4. 优先级词只在出现「工单」或「单号」时才算列表查询；「紧急报修打印机」更像开单，
   不能仅凭「紧急」变成查询。
5. 回答层按已应用的状态+优先级拼 scope：单条件「你名下「高优先级」工单」，
   双条件「你名下「已解决」的「高优先级」工单」；空结果用同一 scope。
6. 无迁移；不加多优先级、按优先级排序、日期范围或工单标题搜索。

## 后果

- 「我的高优先级工单」「P0 工单」能直接收窄，且总数与列表同过滤。
- 「紧急」是模糊词，统一映射 `P1`；如果生产语义不同，需要在这里调整并补 ADR。
- 优先级词必须带「工单/单号」，避免「紧急报修」被抢走成查询；代价是
  「我的紧急报修」这种省略「工单」的说法仍按开单处理。
- 不改变既有按状态过滤、单号详情与回答格式。

## 验证

- `test_tickets.py::test_list_for_requester_filters_priority`：内存 P1 列表/计数，P0 为空。
- `test_tickets_pg.py`：PG list/count 按 `priority=P1`。
- `test_agent_graph.py::test_rule_plan_filters_ticket_list_by_priority_words`：
  高优/紧急/最高/P3 分别得到 P1/P1/P0/P3。
- `test_agent_graph.py::test_priority_words_without_ticket_context_are_not_list_queries`：
  「紧急报修打印机」不命中，「我的紧急工单」命中；`P0工单` 命中，`IP0` 不命中。
- `test_finalize_handles_empty_and_failed_ticket_query`：空结果按 `priority=P1` 写
  「没有查到「高优先级」工单」。
- 默认全量 557 passed + 43 skipped；PG+Redis 600 passed；PG-only 597+3 由同一套件跳过
  3 条 Redis 用例推得（未单独重跑）；ruff 213 / format 213 / mypy 119。

## 待定

- 多优先级（如 P0+P1）、按优先级排序、优先级+日期范围组合。
- 「紧急」与组织内 P 级语义的映射是否需要配置。
