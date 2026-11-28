# ADR-0150：工单列表回答显示真实总数

## 背景

`query_tickets` 的列表路径只返回 `{"tickets": rows, "count": len(rows)}`。`count`
是本次返回条数，受 `limit`（默认 5、上限 20）影响；finalize 却把它当“名下工单总数”，
回答会写成“最近有 5 张”，即使用户有 50 张。

## 备选方案

1. **继续用 `count` 并改文案为“先列最近 N 张”**：不误导，但用户问“我有几张”时仍答不出。
2. **在 finalize 再调用一次 query_tickets**：浪费工具调用，且仍受 limit 影响。
3. **新增仓储计数并用 `total` 返回（采纳）**：一次列表 + 一次轻量 count，总数与列表同过滤。

## 决策

1. `TicketRepository` 增加 `count_for_requester(requester, *, status=None)`；内存与 PG 同口径过滤。
2. `query_tickets` 列表结果增加 `total` 与 `status`；`count` 保持“本次返回条数”，不改变旧字段语义。
3. finalize 优先用整数 `total`，并在有 `status` 时给总数加状态限定（避免把“符合条件的 N 张”说成“全部 N 张”）：
   - `total > len(shown)` 时 `你名下「已解决」工单共有 N 张，先列最近 M 张：`（无 status 为 `你名下共有 N 张工单`）；
   - `total == len(shown)` 时同理；
   - 缺少 `total`（旧工具结果/测试夹具）时保留旧文案，兼容回放。
4. 只读、身份仍只来自 `identity.user_id`；不新增 API/迁移。

## 后果

- 列表回答的总数不再受 `limit` 影响；旧回放结果仍可渲染。
- 每次列表多一次 `count` 查询；`tickets.requester` 是现有过滤列，5 万工单内可接受。
- 详情路径不返回 `total`。

## 验证

- `test_tickets.py` 覆盖内存计数与 status 过滤；`test_tickets_pg.py` 覆盖 PG 计数。
- `test_agent_graph.py` 的 cap 用例断言“共有 10 张”且只列 5 行；另断言 `status=resolved` 时“你名下「已解决」工单共有 3 张”。
- `test_tools_guard.py` 断言列表结果带 `total`，未过滤时 `status` 为 `None`。
- 默认 543+43 / PG 583+3 / PG+Redis 586；ruff 211 / format 211 / mypy 119。

## 待定

- 是否给 `query_tickets` 增加 created_at 日期范围过滤；
- 是否在回答中列出状态/优先级分布。
