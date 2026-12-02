# ADR-0166：工单按关联资产查询索引

## 背景

ADR-0165 给 `query_tickets` 增加了 `asset_id` 过滤，列表与 `count_for_requester` 都按 `requester + asset_id + created_at DESC` 查询。`tickets` 现有索引：

- `idx_tickets_requester_created (requester, created_at DESC)`（ADR-0155）
- `idx_tickets_requester_status_created (requester, status, created_at DESC)`（ADR-0155）

按资产过滤时只能先走 `requester` 前缀，再回表过滤 `asset_id`；同一用户工单多时仍会多读。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 不加索引 | 小数据量可接受，但新增过滤没有对应索引 |
| 只加 `(asset_id)` | 查询总是带 requester，前缀不匹配 |
| 加 `(requester, asset_id, created_at DESC)` | 与查询列序一致，列表/count 都能用 |

## 决策

1. 在 `tickets` 增加复合索引 `idx_tickets_requester_asset_created (requester, asset_id, created_at DESC)`。
2. 迁移 `0032` 只创建/删除索引，不改表结构。
3. 不改变 API、规则计划或回答；仅查询计划。

## 后果

- 按资产查本人工单与计数走复合索引，避免在 `requester` 前缀后过滤。
- 索引增加一次写入成本与存储；`tickets` 量级小，可接受。
- `asset_id` 可为空（无关联资产），索引对 NULL 也生效；查询 `asset_id IS NULL` 不在此次范围。

## 验证

- 迁移 `0032`：`upgrade → alembic check → downgrade 0031 → upgrade` 通过。
- 默认 561+43、PG-only 601+3（同套件跳过 3 条 Redis 用例推得）、PG+Redis 604；ruff 214 / format 214 / mypy 119；前端未改 42/212、build 2960。

## 待定

- 是否增加 `asset_id IS NULL` 过滤（无关联资产）。
- 按资产 + 状态/优先级的更宽复合索引；当前查询组合下未验证收益。
