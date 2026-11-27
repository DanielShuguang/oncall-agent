# ADR-0139 恢复审计统计导出补未恢复置顶响应头

## 背景

ADR-0137 已把窗口级 `unrestored` 放进 `/admin/session-restores/stats` 的 JSON 与 CSV `summary`，但统计导出的响应头仍只有 `X-Export-Days/Restores/Users/Sessions/Repinned`。前端下载提示与排障都依赖这些响应头；缺少 `unrestored` 会让「CSV 里有、响应头口径里没有」，两处不一致。

## 决策

- 统计导出增加 `X-Export-Unrestored: <int>`，与 `X-Export-Repinned` 并列。
- 前端 `SessionRestoreAuditStatsExport` 增加 `unrestored: number`，从响应头解析；旧后端缺头时按 0 处理。
- 不改变 CSV 内容、查询参数、窗口、权限或下载审计；无迁移。

## 后果

- 统计导出的响应头与 `summary`/`daily` 同口径；前端可只读响应头展示/日志。
- 旧后端没有该头时，前端显示 0，不影响下载。

## 验证

- `tests/test_admin_sessions.py` 统计导出断言 `x-export-unrestored == "1"`。
- `web/src/api/sessionAudits.test.ts` 断言响应头解析为 `unrestored: 3`。
- 前端 `pnpm test` 39 files/200 tests、tsc、oxlint、format、build 2957；后端定向测试、ruff/mypy 通过。

## 待定

- 是否把 `unrestored` 加到统计卡顶部的五项汇总；当前只在日表展示。
- 是否把导出响应头全部写进 CSV `meta` 便于离线核对（当前 `meta` 已有 days/since/until）。
