# ADR-0146：置顶 / 导出审计页记住手填日期范围

## 背景

ADR-0118 给置顶审计页与导出审计页加了五个 UTC 日期预设，并把预设 ID 存到浏览器；页面刷新后只恢复“上次预设”。如果管理员手填的是非预设区间（例如 5 月 3 日到 5 月 17 日），刷新会回到无日期过滤。

ADR-0119 又把用户 / 会话 / 动作 / 资源过滤存进 `oncall.pin-audit-filters.v1` 与 `oncall.export-audit-filters.v1`，但明确“不存日期”，日期仍由 ADR-0118 管理。结果两页只记住预设，不记住同一页的手填日期。

## 备选方案

| 方案 | 结论 |
|---|---|
| 只保留预设 | 不采纳：非预设窗口刷新即丢，与恢复审计页 ADR-0078 的“记住过滤”不一致 |
| 新增第三个日期 key | 不采纳：每页已有过滤 key，再加日期 key 会出现两套日期来源、清理路径分叉 |
| 把日期并入现有过滤 key，预设 key 优先 | **采纳**：复用 ADR-0119 的 memory，预设仍由 ADR-0118 单独管理；两套 key 只在一个初始化函数里合并 |

## 决策

1. `PinAuditFilterMemory` / `ExportAuditFilterMemory` 增加可选 `createdFrom` / `createdTo`；两端必须同时存在，否则读取时丢弃。
2. 日期只接受 `YYYY-MM-DD`；非法值忽略，不写入。
3. 读取顺序：先读 ADR-0118 的预设 key；有有效预设时用预设区间覆盖过滤 memory 中的日期；否则用 memory 中的手填日期。
4. 写入：`commitFilters` 通过日期校验后，把当前 `draft.from/to`（导出页 `createdFrom/createdTo`）写进过滤 memory；同时按是否精确等于预设写 / 清预设 key。
5. 清除：`clearFilters` 同时删除预设 key 与过滤 key；切换账号时 `clearLocalPreferences` 继续删除两套 key。
6. 不新增 API / 后端 / 迁移；查询契约仍是 `created_from` / `created_to`。

## 后果

- 手填非预设区间刷新后恢复；精确等于预设时仍由预设 key 恢复，过滤 memory 中冗余存一份日期，读取时以预设为准。
- 旧版本写入的过滤 memory 没有日期字段，读取按“无日期过滤”处理，不会报错。
- 日期格式只做语法校验，不校验真实日历日；手工篡改 localStorage 的非法日期仍由后端 422 兜底。
- 两页仍是独立 key，互不覆盖。

## 验证

- `auditPageFilterMemory.test.ts` 新增成对日期 roundtrip、单端日期丢弃、只有单端日期时不返回记忆对象用例。
- 前端 `pnpm test` 41 files / 209 tests；`tsc`、`oxlint` 0/0（165 files）、`oxfmt --check` 173 files、`pnpm build` 2959 modules。
- 后端未改，沿用 541+43 / 581+3 / 584。

## 待定

- 是否把手填日期同步到“恢复审计页”的同一记忆 key（三页共用）：当前不做，避免跨页覆盖。
- 日期范围超过 365 天仍由后端 422 拒绝；前端只做格式校验。
