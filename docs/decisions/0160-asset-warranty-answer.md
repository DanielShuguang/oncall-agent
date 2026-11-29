# ADR-0160 资产回答显示保修期

## 背景

`query_cmdb` 返回的资产行已包含 `warranty_until`（来自 `assets.warranty_to`），但
`finalize` 的资产回答只写型号、资产号和状态；用户问「我的电脑保修到什么时候」时，
回答没有保修日期。该问句本身已被分类为 `asset_check`（`test_classify_personal_warranty_stays_asset_check`），
所以缺的是回答内容，不是检索能力。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 所有资产回答都追加保修期 | 信息更全，但「打印机离线」这类故障问答会多出一行无关日期，回答变长 |
| 只在问句含保修相关词时追加 | 保留上下文，回答只补用户真正问的字段；规则简单可测 |
| 新增 `query_asset_warranty` 工具 | 多一次工具调用，且数据已在 `query_cmdb` 结果里 |

选择「只在问句含保修相关词时追加」。

## 决策

1. `finalize` 从 `state["query"]` 判断是否含 `保修`/`过保`/`到期`/`保质`；命中时给单台与列表资产追加 `保修至 YYYY-MM-DD`。
2. 保修日期只使用工具结果里的 `warranty_until`；为空不显示，不伪造「未知」。
3. 单台与列表共用同一判断，避免同一问题因资产数量不同而答案不一致。
4. 不改 `query_cmdb` 参数、不新增过滤、不改 schema、无迁移。
5. 问「公司电脑保修几年」这类政策问题仍由分类守卫走知识问答，不会因此新增资产查询。

## 后果

- 个人保修问题能直接答到日期；故障/状态问题不多出无关信息。
- `warranty_until` 为空（旧数据/未登记）时回答仍只给状态，用户可能继续追问；不补推测。
- 保修期**过滤**（如「下个月过保的电脑」）仍未支持；本 ADR 只补展示。

## 验证

- `server/tests/test_agent_graph.py`：列表资产增加 `warranty_until` 并断言 `保修至 2027-03-31`；新增 `test_finalize_single_asset_includes_warranty` 覆盖单台分支。
- 默认全量 **552 passed + 43 skipped**（tests=595）；PG/PG+Redis 未重跑（仅回答层改动，无存储/迁移）。
- `ruff check` / `ruff format --check` / `mypy app` 通过；前端未改。

## 待定

- 是否在列表每行都展示保修期（当前只在保修类问句展示）。
- 保修期过滤/「即将过保」排序是否值得单独做。
