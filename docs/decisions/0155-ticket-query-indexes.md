# ADR-0155：工单查询按 requester 建索引

## 背景

`query_tickets` 的两种读法都按 `requester = 当前用户` 过滤，按 `created_at DESC`
取最近 N 条；`count_for_requester` 还要按可选 `status` 计数。`tickets` 表只有主键，
500 条演示数据下没问题，但每次查询都会顺序扫描，数据量上来后列表与总数会一起变慢。

`assets.owner_id` 也没有索引，但资产目前只按 `owner_id` 查、没有排序需求，收益较小；
本轮先处理工单。

## 备选方案

| 方案 | 结论 |
|---|---|
| 只加 `(requester)` | 能过滤，但排序仍需 sort，列表取最近 N 条收益有限 |
| 加 `(requester, created_at DESC)` | 采纳，覆盖无 status 的列表与计数 |
| 再加 `(requester, status, created_at DESC)` | 采纳，覆盖按状态过滤的列表与计数 |
| 加 `(requester, status)` 单列组合 | 排序仍要 sort，不如带上 `created_at` |
| 等数据量上来再做 | 迁移成本不会更低，且演示数据外的真实部署会先遇到 |

## 决策

1. `tickets` 增加两个索引：
   - `idx_tickets_requester_created (requester, created_at DESC)`
   - `idx_tickets_requester_status_created (requester, status, created_at DESC)`
2. 迁移 `0030` 只创建/删除索引，不改表结构、不改 API、不改回答。
3. 不新增缓存/物化视图；查询仍走仓储，索引对上层透明。
4. 迁移会短暂持有 `SHARE` 锁、阻塞 `tickets` 写入；500 条演示数据可忽略，真实部署
   表大时安排维护窗口。

## 后果

- 工单列表（无状态/按状态）与 `count_for_requester` 都能走索引前缀，避免全表扫描。
- 写入多维护两个 B-tree，`create_ticket` 的写入成本略增。
- 索引不改变查询语义；`status IS NULL` 的工单仍按 `requester` 走第一个索引。
- 资产 `owner_id` 索引仍未做，留作后续。

## 验证

- 迁移 `0030` 的 `upgrade → alembic check → downgrade 0029 → upgrade` 往返通过。
- 默认全量 545+43；PG+Redis 588（本轮实测）；PG-only 585+3（同一套件跳过 3 条 Redis 用例，未单独重跑）；ruff 212 / format 212 / mypy 119。
- 前端未改，42 files/212 tests、build 2960。

## 待定

- 是否需要 `(requester, status, created_at)` 的覆盖索引加 `INCLUDE (title, priority)`
  以消除回表；数据量小，暂不。
- 资产 `owner_id` 索引是否值得单独一个迁移；等资产查询出现排序/分页需求再评估。
