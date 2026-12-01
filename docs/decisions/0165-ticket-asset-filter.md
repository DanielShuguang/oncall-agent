# ADR-0165：工单列表按关联资产过滤

## 背景

`tickets.asset_id` 早已保存工单关联的资产（ADR-0029/0038），回答也会显示资产号（ADR-0164）；但 `query_tickets` 只能按状态/优先级/分类过滤，用户问「PC-20481 的工单」仍会拿到全部工单。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 只在回答里显示资产，不提供过滤 | 用户仍要自己从列表里找 |
| 增加 `asset_id` 过滤参数 | 仓储、工具、规则计划各加一层，数据已有、无迁移 |
| 按资产类型/位置查工单 | 需要额外 join 与规则词表，超出本次范围 |

## 决策

1. `TicketRepository.list_for_requester`/`count_for_requester` 增加 `asset_id: str | None = None`；内存与 PG 都在 requester 条件后追加等值过滤。
2. `query_tickets` 增加 `asset_id` 参数与 schema（1–32 字），列表/计数同条件；有 `ticket_id` 时仍只查详情，不叠加资产过滤。
3. 规则计划新增 `ticket_asset_id_from_query`：只识别「2–4 位字母 + 连字符 + 至少 3 位数字」的资产号（如 `PC-20481`），排除工单号 `TCK-…`；必须在「工单/报修/单号」语境下才算查单意图。
4. `finalize` 的 scope 增加「资产 {asset_id} 的」，空结果与总数标题一致。
5. 无迁移、无前端、无新工具。

## 后果

- 「PC-20481 的工单」只返回该资产的本人历史工单；计数与列表同过滤。
- 资产号识别是规则词表，非标准格式（如纯数字、含下划线）不会被提取；模型计划仍可显式传 `asset_id`。
- 资产号与工单号共用连字符格式，靠「字母 + 纯数字」与 `TCK-` 排除区分。

## 验证

- `test_tickets.py` 新增 `test_list_for_requester_filters_asset`：两张不同资产 + 一张无资产，按 `PC-20481` 只命中一张，count 一致。
- `test_tickets_pg.py` 的列表用例给第二张单 `asset_id="PC-20481"`，断言 PG 列表/计数与不存在资产为 0。
- `test_agent_graph.py` 的分类测试补 `PC-20481 的工单` → `query_tickets` + `asset_id`；空结果用例断言「没有查到资产 PC-20481 的工单」。
- 默认 561+43、PG-only 601+3（同套件跳过 3 条 Redis 用例推得）、PG+Redis 604；ruff 213 / format 213 / mypy 119；前端未改 42/212、build 2960。

## 待定

- 是否支持按资产类型/位置查工单。
- 资产号格式放宽/校验（当前仅规则提取，模型可传任意 1–32 字）。
