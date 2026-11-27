# ADR-0137：恢复审计统计在窗口汇总中增加「未恢复置顶」总数

## 背景

ADR-0136 给恢复审计统计的 `daily` 每个日期增加了 `unrestored`（恢复但未置顶的会话数），
但窗口级 `summary` 仍只有 `restores`/`users`/`sessions`/`repinned`。调用方要知道整个
窗口的「恢复但未置顶」数，只能对 `daily` 求和；CSV 的 `summary` 段也缺这一项，第三方
解析时需要自己推导，口径容易漂移。

ADR-0136 的「待定」明确记录了这个缺口。

## 备选方案

| 方案 | 结论 |
|---|---|
| 保持前端用 `sessions - repinned` 相减 | 不采纳：API/CSV 调用方仍需重新实现；JSON 与 CSV 口径不一致 |
| 在 `summary` 加 `unrestored` 派生值 | **采纳**：与 `daily` 同一组记录求和，不新增存储 |
| 新增一行 `unrestored` 审计记录 | 不采纳：重复存储，且历史数据无法一致回填 |

## 决策

1. `SessionRestoreAuditStats` 增加 `unrestored: int = 0`，表示窗口内所有恢复行
   `restored_count - repinned_count` 之和；与 `daily[*].unrestored` 求和相等。
2. 内存实现对过滤后的记录累加；PG 在 summary 聚合中增加
   `coalesce(sum(restored_count - repinned_count), 0)`，与 `daily` 在同一
   `REPEATABLE READ` 只读快照内执行。
3. `SessionRestoreAuditStatsOut` 增加 `unrestored: int = 0`；`/admin/session-restores/stats`
   直接输出。
4. `GET /admin/session-restores/stats/export` 的 `summary` 段增加
   `("summary","unrestored","",stats.unrestored)`；CSV 仍是
   `section,key,day,value` 四列，不新增响应头。
5. 前端 `SessionRestoreAuditStats` 同步字段；本期不改变统计卡布局，仍可用
   `daily` 展示每日明细。
6. 无迁移：全部为现有 `restored_count`/`repinned_count` 的派生值；窗口、过滤、权限、
   游标和下载审计均不变。

## 后果

- API、CSV 与 `daily` 的「未恢复」口径统一，调用方不再各自相减。
- `summary.unrestored` 是窗口内所有恢复行的差值之和；并发写入不会破坏
  `sessions = repinned + unrestored`（见 ADR-0136 的只读快照）。
- 旧记录没有 `repinned_count` 时按 0 处理，`unrestored` 等于 `sessions`。
- 前端统计卡未新增一列；`unrestored` 仍通过最近活动日表展示。

## 验证

- 默认 `uv run pytest`：540 passed + 43 skipped。
- PG-only：580 passed + 3 skipped；PG+Redis：583 passed。
- `ruff check`、`ruff format --check` 211 files、`mypy app` 119 files。
- 恢复审计统计测试断言 7 天 `unrestored=2`、30 天 `unrestored=3`、按用户过滤为 1；
  统计 CSV 的 `summary` 含 `unrestored` 且与 `daily` 求和一致。
- 前端 `SessionRestoreAuditStats` 类型同步；测试/构建沿用 ADR-0136 基线。

## 待定

- 是否把 `unrestored` 展示到统计卡顶部：已由 ADR-0140 补上（顶部五项汇总）；统计卡提示改用服务端字段见 ADR-0138。
- 是否提供按用户/会话的「未恢复置顶」拆分。
