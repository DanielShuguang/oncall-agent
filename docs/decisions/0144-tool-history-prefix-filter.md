# ADR-0144：工具配置变更历史按变更人前缀过滤

## 背景

ADR-0101 的 `changed_by` 是精确等值匹配：管理页只能输入完整 `user_id`，记不全或只记得
部门/工号前缀时只能翻页找。工具历史是审计用途，用户更常需要「这个人的全部变更」，而不是
一次精确命中。

## 决策

1. `changed_by` 查询改为**前缀匹配**：store 内存用 `startswith`，PG 用
   `LIKE :prefix%` 并 `autoescape`（`%`/`_` 作为字面量）。
2. 输入完整 `user_id` 时仍是自身前缀，原有精确查询语义仍可用；返回范围可能变宽，属于
   审计搜索的预期行为。
3. 游标指纹、`total`、导出的 `filters` 不变，仍绑定同一个 `changed_by` 字符串；
   换前缀后复用旧游标继续返回 `400 INVALID_CURSOR`。
4. 不做多选、不做全文模糊、不加索引；前缀仍可利用现有
   `(tool_name, changed_at DESC)` 索引先按工具缩小范围。
5. 空串继续由 `Query(min_length=1)` 拒绝为 422，store 只把 `None` 当作未提供。

## 后果

- 管理页「变更人」输入改为「变更人（前缀）」，提示前缀匹配；输入 `admin` 可匹配
  `admin`、`admin_1`、`admin_ops`。
- 前缀过短（如单个字符）会返回更多记录，仍受 `limit`/keyset 分页约束。
- 与 ADR-0101 的精确匹配相比，这是有意的语义放宽；历史数据无需迁移。

## 验证

- 内存/PG store 的前缀过滤、`count_history` 同口径。
- API：`changed_by=admin_` 返回全部匹配项；`changed_by=admin_1` 仍返回精确前缀；
  旧游标跨前缀复用 400；导出按前缀过滤。
- 前端 `tsc`/`oxlint`/`test`/`build`；后端 `pytest`/`ruff`/`mypy`。

## 待定

- 是否需要多选变更人、大小写不敏感、按部门目录匹配；当前只做大小写敏感前缀。
