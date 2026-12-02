# ADR-0167：资产查询按保修状态过滤

## 背景

`query_cmdb` 已经支持按资产号、状态和类型缩小范围（ADR-0157/0158/0159），
资产回答也能在用户问「保修/过保/到期」时显示 `warranty_until`（ADR-0160）。
但过滤层没有保修状态：用户问「我名下过保的资产」「在保的笔记本」时，
规则计划只能把类型词传下去，过保/在保仍是返回全部资产。

`assets.warranty_to` 是可空日期列；没有终保日期的资产既不是「在保」也不是
「已过保」，不能被归入任一桶。当前资产量小，按日期比较不需要新增索引或迁移。

## 备选方案

| 方案 | 结论 |
|---|---|
| 只在回答层过滤 | 不采纳：列表上限 20 台时会把「过保」资产截掉，`total` 也会不准 |
| 新增 `warranty_bucket` 列 | 不采纳：派生列会与 `warranty_to` 漂移，还需要回填 |
| 用 SQL `CURRENT_DATE` 与 UTC 日期比较 | 采纳：`warranty_to < today` 为已过保，`>= today` 为在保；按 UTC 自然日 |

## 决策

1. `AssetRepository.list_for_owner`/`count_for_owner` 增加可选
   `warranty: str | None`，取值 `expired` 或 `active`。
2. 语义以 UTC 当天为界：
   - `expired`：`warranty_to < 今天`；
   - `active`：`warranty_to >= 今天`；
   - `warranty_to IS NULL` 不进入任一分桶。
3. `query_cmdb` 的 schema 增加 `warranty` enum，列表、总数与 count 共用同一条件。
4. 规则计划新增 `asset_warranty_from_query`：`未过保/在保/保修中` → `active`，
   `已过保/过保/保修过期/保修到期` → `expired`；先匹配 active，避免「未过保」
   被「过保」抢先命中。
5. 回答层把 `warranty` 映射为「已过保/在保」，与状态、类型一起组成回答 scope；
   `warranty_until` 是否展示仍由 ADR-0160 的触发词决定，两者互不替代。
6. 无迁移；不在本次增加索引、分页、位置/保修期组合或租户维度。

## 后果

- 「我名下过保的资产」「在保的笔记本」能真正收窄列表和总数。
- 没有终保日期的资产不会被错误归入过保或在保；用户问「过保」时看不到它们。
- 过滤日期以应用 UTC 日为准，跨时区午夜附近可能与用户本地日期差一天；
  当前按 R6 统一 UTC。
- 回答 scope 变长（如「已过保」的「笔记本」），但仍是确定性模板。

## 验证

- `test_assets.py`：内存仓储 `expired`/`active` 列表与 count；无保修日期资产不进入两桶；`warranty_to == 今天` 计入在保。
- `test_assets_pg.py`：PG 同过滤（过去/未来/空日期）。
- `test_agent_graph.py`：规则计划「过保/在保」传 `warranty`；空结果按「已过保」说明。
- 默认 **564 passed + 44 skipped**（608 tests）；PG-only **605 passed + 3 skipped**；
  PG+Redis **608 passed**；`ruff check` / `ruff format --check` 214 files /
  `mypy app` 119 files 通过。

## 待定

- 是否支持「下月过保」这类相对时间窗口；
- 是否为 `warranty_to` 增加索引（当前资产量小，按 owner 过滤后比较足够）；
- 资产位置/保修期/类型/状态的多条件组合是否需要专门的交互入口。
