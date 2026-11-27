# ADR-0138：恢复审计统计提示使用服务端未恢复数

- 状态：已采纳（2026-11-27）
- 相关：[ADR-0111](0111-restore-audit-unrestored-hint.md)、[ADR-0137](0137-restore-audit-unrestored-total.md)

## 背景

ADR-0137 在 `/admin/session-restores/stats` 的窗口 `summary` 增加了 `unrestored`，
口径是 `restored_count - repinned_count` 的窗口求和。ADR-0111 的统计卡提示此前用
`max(0, sessions - repinned)` 在前端派生同一个数值。

两处都能得到结果，但存在两个问题：

1. 服务端字段已经是对外契约，前端再派生一次，后续若修改聚合口径（例如按过滤后的
   会话去重），两边容易漂移；
2. 前端派生无法表达「服务端判定为 0」与「服务端缺字段」的差异，旧后端返回的
   `undefined` 会被当成 0 或派生值，语义不明确。

## 备选方案

- 保持前端派生：不改代码，保留两套口径；不采纳。
- 删除前端 helper：`AuditStatsCard` 直接读 `stats.unrestored`，旧后端缺字段时
  显示为 `undefined`；不采纳，部署窗口内会闪空。
- 服务端另加一个布尔字段说明「是否有值」：字段冗余，不采纳。

## 决策

1. `countUnrestoredPins(stats)` 优先使用 `stats.unrestored`；仅当字段不存在或
   不是有限数字时，回退到 `max(0, sessions - repinned)`。
2. 服务端返回 0 时显示 0，不再走派生逻辑；负数仍夹到 0，防御脏数据。
3. 不改变 API、统计卡布局或提示文案；只把数值来源收敛到服务端契约。
4. 保留 helper 和单测，避免页面内联分支；回退路径覆盖滚动升级中的旧后端。

## 后果

- 新后端下统计卡与 API / CSV 使用同一 `unrestored`，不会再出现两处口径不一致。
- 旧后端或字段损坏时仍有可用的派生值，不会白屏或显示 `NaN`。
- 该字段仍只表示「恢复但未置顶」，不区分「原本未置顶」和「容量不足」。

## 验证

- `restoreAuditStats.test.ts` 5 用例：派生、全置顶、异常大 `repinned`、优先服务端值、
  服务端 `NaN` 回退。
- 前端 `pnpm test` 39 files / 200 tests；`tsc --noEmit`；`oxlint` 0/0（161 files）；
  `oxfmt --check` 169 files；`pnpm build` 2957 modules。
- 后端未改：默认 540+43 / PG 580+3 / PG+Redis 583；`ruff` 211 / `mypy` 119。

## 待定

- 统计卡是否增加「原因拆分」（原本未置顶 / 容量不足）仍需要逐条恢复意图，当前数据
  不记录该信息。
