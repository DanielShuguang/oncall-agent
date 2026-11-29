# ADR-0159：资产查询按类型词过滤

## 背景

`query_cmdb` 的 schema 只支持 `asset_id` 与 `status`，规则计划也不会从问句推导
资产类型。用户问「我的打印机」「维修中的显示器」时，工具返回名下全部资产，
回答只能列出所有设备；资产多时无关信息占满前三行。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 回答层过滤 | 只过滤已返回的 20 台，可能漏掉类型匹配但排在后面的资产；`total` 也与列表不一致 |
| 让模型自由填 `asset_type` | schema enum 能挡非法值，但规则计划仍不生效 |
| 规则计划按明确设备名推导并传仓储 | 与状态词一致；只映射明确设备名；选它 |

## 决策

1. `query_cmdb` 的 schema 增加可选 `asset_type`，enum 为
   `laptop/desktop/monitor/printer/server`；`owner_id` 仍由 ToolGuard 注入。
2. `asset_type_from_query` 只映射明确设备名：
   - `printer`：打印机；
   - `monitor`：显示器；
   - `laptop`：笔记本；
   - `desktop`：台式机/台式电脑；
   - `server`：服务器。
   「电脑」不映射：可能是笔记本或台式机，宁可不过滤。
   类型词还必须出现在「我的/我名下」之后（向前看 6 个字符，覆盖
   「我名下的一台」），或句子里同时有状态词；否则「我电脑连不上打印机」
   里的「打印机」只是连接对象，不是要查的设备类型。
3. 只在 `intent == asset_check` 时调用；类型词本身不升级意图。
4. `AssetRepository.list_for_owner` / `count_for_owner` 增加 `asset_type` 过滤，
   与列表同口径；`total` 与列表使用同一条件。
5. 工具结果带 `asset_type`；`finalize` 的 scope 支持「状态 + 类型」组合：
   - 只有状态：`你名下「维修中」资产`；
   - 只有类型：`你名下「打印机」资产`；
   - 两者：`你名下「维修中」的「打印机」资产`；
   - 空结果同样按 scope 说明。
6. 不新增迁移/索引：资产量小，`idx_assets_owner` 足够；类型过滤是 owner 后的
   小范围过滤。

## 后果

- 规则计划可以回答「我的打印机」「维修中的显示器」；模型计划也可显式传
  `asset_type`。
- 类型词是启发式；`server` 在 seed 中占比低，空结果是合法结果。
- 只做单类型；不做位置/保修期组合、多类型、分页。
- 无 API/前端变更。

## 验证

- `test_assets.py`：内存仓储按 `asset_type=laptop/monitor/printer` 列表/计数。
- `test_assets_pg.py`：PG 仓储同过滤。
- `test_agent_graph.py`：
  - 规则计划把「打印机/笔记本/显示器」映射为对应 `asset_type`；
  - 「维修中的显示器」同时带 `status=repairing` 与 `asset_type=monitor`；
  - 空结果回答「你名下没有查到「打印机」资产」。
- 默认 **551 passed + 43 skipped**；PG-only **591 passed + 3 skipped**；
  PG+Redis **594 passed**；`ruff check`/`ruff format --check` 213 files；
  `mypy app` 119 files；前端未改 42 files/212 tests、build 2960。

## 待定

- 位置/保修期/多类型组合；
- 资产分页/搜索；
- 共享设备（owner 之外的授权）权限模型。
