# ADR-0164：工单列表与详情显示关联资产

## 背景

`create_ticket` 可以把工单关联到资产（`tickets.asset_id`，ADR-0029/0038），但 `_tickets_answer` 的列表只显示工单号、状态、优先级、标题、日期、问题摘要、处理人和完成日期；`_ticket_detail_answer` 也没有资产行。用户有多张相似工单时，无法从回答判断哪一张对应哪台设备。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 不显示资产，保持现状 | 工单号仍可通过详情查询，但列表/详情信息不完整 |
| 在列表与详情追加关联资产号 | 只读展示，数据已有，不改变工具参数/过滤/权限 |
| 按资产筛选工单 | 需要新增查询参数与规则计划词表，超出本次范围 |

## 决策

1. `_tickets_answer` 的列表行读取 `ticket["asset_id"]`；非空时追加 `；资产：{asset_id}`。
2. `_ticket_detail_answer` 在问题行之后、处理人之前增加 `资产：{asset_id}`；空值不显示。
3. 资产号来自工具返回的 `asset_id`，不做额外查询；不写「未关联」。
4. 不改变 `query_tickets` 的 schema、过滤、权限与排序；无迁移、无前端、无新接口。

## 后果

- 工单列表与详情都能直接看到关联资产，便于区分「打印机离线」和「显示器离线」等同标题工单。
- 回答更长；超出单行宽度时由前端换行。
- 没有资产号的旧工单保持原样。

## 验证

- 扩展 `server/tests/test_agent_graph.py::test_finalize_answers_ticket_status_from_tool_result`：列表工单 fixture 增加 `asset_id="PC-20481"`，断言回答含 `资产：PC-20481`。
- 扩展 `test_ticket_detail_query_by_ticket_id`：详情 fixture 增加同一资产号，断言详情行含 `资产：PC-20481`。
- `test_agent_graph.py` 34 passed；无新增测试函数，默认计数不变。
- 无迁移、无前端变更。

## 待定

- 是否在工单列表回答中显示资产类型/位置（需要额外 join 或冗余字段）。
- 是否支持「按资产查工单」（需要新过滤参数与规则词表）。
