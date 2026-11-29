# ADR-0156：资产查询 owner_id 索引

## 背景

`query_cmdb` 从 `assets` 表按 `owner_id` 查询本人资产（ADR-0034）。`assets` 原先只有主键，
没有 `owner_id` 索引；seed 200 条时全表扫描可接受，真实 CMDB 同步后资产量会增长。
`README` 的已知局限与 ADR-0034 都记着「`owner_id` 暂不加索引」。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 不建索引，维持现状 | 小数据量可接受；数据量上来后每次资产查询都全表扫描 |
| 建 `(owner_id)` 单列索引 | 只服务按本人查资产，索引小、写放大低；**采纳** |
| 建 `(owner_id, status)` 组合索引 | 当前查询没有按 `status` 过滤，组合索引只会增加写成本 |
| 按 `type`/`location` 等建索引 | 这些不是查询入口；无证据前不预建 |

## 决策

1. `assets` 增加 `idx_assets_owner (owner_id)` 单列索引，迁移 `0031`。
2. 索引只服务 `query_cmdb` 的 `owner_id` 过滤；不改 API、schema、回答或前端。
3. 不建组合索引；后续若出现「本人 + 状态/类型」的稳定查询，再按真实计划决定。
4. 与 ADR-0155 一致：迁移只创建/删除索引，不改表结构；升级期间 `CREATE INDEX`
   会短暂持 `SHARE` 锁、阻塞 `assets` 写入。表大时安排维护窗口。

## 后果

- 按 `owner_id` 查资产可用索引，避免全表扫描；写入多维护一棵索引。
- 资产分页/搜索、共享设备权限仍不做。
- 旧资产数据不需要回填；索引由 PostgreSQL 自动填充。

## 验证

- 迁移 `0031`：`upgrade → alembic check → downgrade 0030 → upgrade` 通过，无漂移。
- 默认全量 **545 passed + 43 skipped**；PG+Redis **588 passed**；`ruff`/`format` 213 files、`mypy` 119 files；前端未改 42/212、build 2960。

## 待定

- 资产分页/搜索、共享设备权限、按 `type`/`status` 的组合索引。
