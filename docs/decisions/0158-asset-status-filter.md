# ADR-0158：资产查询按状态词过滤

## 背景

`query_cmdb` 的 schema 只支持 `asset_id`，规则计划也只按资产号缩小范围。用户问
「我名下离线的资产」「维修中的设备」时，回答仍是名下全部资产，再逐条列出状态；
对 20 台以内的列表噪声很大，也无法让回答直接说明「离线 N 台」。

工单查询已经在 ADR-0154 做了显式状态词到 `status` 的推导，资产查询缺少对应能力。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 前端/回答层过滤 | 工具返回的 20 台只是子集，过滤后仍可能漏；且 `total` 与列表口径不一致 |
| 让模型自由填 `status` | 模型可能填不存在的状态，schema enum 能挡，但规则计划仍然不生效 |
| 规则计划按状态词推导并传给仓储 | 与工单状态词一致；只在资产意图下生效，误判面小；选它 |

## 决策

1. `query_cmdb` 的 schema 增加可选 `status`，enum 为 `online`/`offline`/`repairing`；
   `owner_id` 仍不在 schema 中，由 ToolGuard 注入。
2. `asset_status_from_query` 只映射明确状态词：
   - `repairing`：维修中/维修/报修中/故障/坏了/损坏；
   - `offline`：离线/不在线/掉线/断网；
   - `online`：在线/正常/可用；但只在**未被否定**时生效（「不正常」「不可用」「不太正常」
     不算 online，回退到不带状态，列出全部并展示状态）。
3. 只在 `intent == asset_check` 时调用该函数；状态词本身不升级意图。因此
   「如何处理中文字符」不会被当成资产查询。
4. `AssetRepository.list_for_owner` / `count_for_owner` 增加 `status` 过滤，内存/PG
   同口径；`total` 与列表使用同一状态条件。
5. 工具结果带 `status`；`finalize` 的资产前缀用「你名下「维修中」资产」限定，
   空结果写「没有查到「维修中」资产」；无状态时保留原文案。
6. 不加索引：`idx_assets_owner` 已覆盖 owner 过滤，当前资产量下 status 过滤成本可接受；
   不新增迁移。

## 后果

- 规则计划可以回答「我名下离线的资产」；模型计划也可显式传 `status`。
- 状态词是启发式，同义词/英文状态不覆盖；`status` 值以 assets 表的
  `online/offline/repairing` 为准。online 的肯定词做了否定消歧，但
  「不是离线」这类双重否定仍可能误判。
- 只做单状态过滤，不做多状态/类型/日期组合。
- 无 API/前端变更。

## 验证

- `test_assets.py`：内存仓储按 `status=repairing` 列表/计数；`offline` 为 0。
- `test_assets_pg.py`：PG 仓储同过滤。
- `test_agent_graph.py`：
  - 规则计划把「离线的资产 / 维修中的设备 / 在线的资产」映射为对应 status；
  - 「不正常」「不可用」「不太正常」不推导 online（否定词消歧）；
  - 空结果回答「你名下没有查到「离线」资产」。
- 默认 **549 passed + 43 skipped**；PG-only **589 passed + 3 skipped**；
  PG+Redis **592 passed**；`ruff check`/`ruff format --check` 213 files；
  `mypy app` 119 files；前端未改 42 files/212 tests、build 2960。

## 待定

- 资产类型/位置/保修期组合过滤；
- 多状态（如离线+维修中）；
- 状态词的同义词与英文别名。
