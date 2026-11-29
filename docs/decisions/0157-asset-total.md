# ADR-0157：资产列表回答显示真实总数

## 背景

`query_cmdb` 只返回当前用户最多 20 台资产（ADR-0034）。`finalize` 的资产前缀用
`len(assets)` 写「你名下 N 台资产」；当用户资产超过 20 台时，这句话会少报总数，
用户不知道还有更多。工单列表已在 ADR-0150 用 `count_for_requester` 解决同类问题。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 不显示总数，保持 20 台上限 | 实现最小；但用户不知道还有没有更多，回答会误导 |
| 一次查询取回全部资产再在内存计数 | 资产多时浪费内存/带宽，失去 limit 意义 |
| 列表照旧、另发 count 查询 | 与工单列表一致；只多一次轻量 `COUNT`，**采纳** |
| 分页/游标返回全部资产 | 回答场景不需要翻页，工具也还没有会话级游标；范围过大 |

## 决策

1. `AssetRepository` 增加 `count_for_owner(owner_id, *, asset_id=None)`，与
   `list_for_owner` 使用同一 owner/资产号过滤。
2. `query_cmdb` 返回 `{"assets": [...], "count": len(assets), "total": total}`；
   只有列表取满 20 台时才查询总数，少于 20 台直接用 `len(assets)`，避免每次多查。
3. `finalize` 的资产前缀在 `total > len(assets)` 时写
   「你名下共有 N 台资产，先列 M 台（按资产号），例如：…」，否则保留原文案。
4. 单台资产、空结果、工具失败路径不变；不改 API/前端/表结构，无迁移。

## 后果

- 资产超过 20 台时，回答说明总数，不再把 20 台说成全部。
- `COUNT` 与列表是两次查询，理论上可能相差一条并发写入；只在
  `total > len(assets)` 时采用，异常时回退到 `len(assets)`，不会多报。
- 资产分页/搜索、共享设备权限仍不做。

## 验证

- `test_assets.py` / `test_assets_pg.py` 覆盖 owner 与 `asset_id` 同过滤计数。
- `test_agent_graph.py` 覆盖 `total > len(assets)` 的「共有 N 台 / 先列 M 台」。
- 默认 **546 passed + 43 skipped**、PG-only **586 passed + 3 skipped**、
  PG+Redis **589 passed**；ruff/format 213 files、mypy 119 files；前端未改
  42/212、build 2960。

## 待定

- 资产分页/搜索、共享设备权限、按类型/状态过滤。
