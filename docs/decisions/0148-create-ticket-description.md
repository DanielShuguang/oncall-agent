# ADR-0148：工单创建收集问题描述

- 状态：已接受
- 日期：2026-11-28
- 关联：ADR-0029（工单自助查询）、ADR-0038（工单详情）、`docs/02` §2.7、`docs/06` §8

## 背景

`create_ticket` 的工具参数只有 `title` / `category` / `priority` / `asset_id`；
`tickets.description` 列存在，但创建时永远写 `NULL`。因此用户开单后按单号查详情时，
`finalize` 只能显示标题、状态与优先级，README 与 `docs/06` 都明确写了
「自建工单的详情没有『问题』行」。

但服务台的派单与复盘需要问题现象、范围、已尝试步骤。标题被截到 100 字，且往往只是
「帮我申请安装设计软件」这类动作话术，不足以让 IT 处理。

## 备选方案

| 方案 | 结果 |
|---|---|
| 继续只写 `NULL` | 详情永远缺问题描述，IT 只能回问用户 |
| 从 `title` 复制到 `description` | 重复且信息量不增加；标题是动作，不是现象 |
| 由 `finalize` 把回答拼进去 | 回答是生成物，不是用户原话；且开单在审批前，回答可能尚未生成 |
| 新增必填 `description` 参数 | 现有模型计划可能不传，导致规则/模型计划全部 400；对旧前端不兼容 |
| **新增可选 `description`，规则/模型计划默认用用户原句补齐** | 兼容旧调用；有内容时详情可读；用户原句已经在 `title` 里承担同样的隐私边界 |

## 决策

1. `create_ticket` 的 `input_schema` 增加可选 `description`：
   `string`、`minLength=1`、`maxLength=500`；不放进 `required`。
2. `create_ticket` handler 把 `description` 原样传给 `TicketRepository.create`；
   内存与 Postgres 实现都写入 `tickets.description`。
3. 规则计划（mock/降级）把 `query[:500]` 放进 `description`；模型计划在缺省、空白或
   非字符串时用 `state["query"][:500]` 补齐，显式字符串超过 500 字则截断，避免因
   schema 上限丢弃整条模型调用。标题同理：缺失/空白/非字符串回退 `query[:100]`，
   显式超长截断到 100 字。
4. 字数只做 schema 上限，不做内容过滤/脱敏；与 `title` 使用同一边界：
   模型参数来自用户原句，治理层仍拒绝 `user_id` 等身份字段（R9）。
5. 已有工单的 `description` 保持 `NULL`，不回填；旧数据详情仍不显示「问题」行。
6. 不新增迁移：`tickets.description` 列早已存在（`docs/02` §2.7）。

## 后果

- 新开单的详情会显示「问题：…」；列表在标题后展示 60 字摘要（ADR-0149）。
- 审批快照的 `args` 会包含 `description`，审批人能看到提交内容；快照保留期沿用
  ADR-0027，不新增字段。
- 描述最多 500 字，`finalize` 详情仍只展示前 200 字；用户可在工单系统看全文
  （本仓库没有工单管理端的编辑/查看页）。
- 旧工单不会突然出现「问题」行；这是有意的兼容口径。
- 规则计划在开单意图下把原句同时当标题与描述；标题已截断，描述保留更多上下文。
- 模型计划的标题/描述都先归一化再校验；不会再因为标题为 `null` 或超长而丢掉整条计划。

## 验证

- `server/tests/test_tickets.py` 新增 `test_create_persists_description`：
  创建带描述→返回值与 `get_for_requester` 都能读到。
- `server/tests/test_tickets_pg.py` 的创建用例改为带 `description`，详情断言
  来自创建时写入的值；处理人仍由后续 IT 更新。
- `server/tests/test_agent_graph.py` 断言规则计划的 `description` 为用户原句。
- `server/tests/test_playbooks.py` 在审批通过后断言落库工单的 `description`
  等于「帮我申请开通 VPN 权限」。
- `server/tests/test_agent_llm.py` 新增 `test_plan_normalizes_ticket_description`：
  模型描述为空白时回退原句、600 字时截到 500 字；标题为 `null` 时回退原句、120 字时
  截到 100 字，且仍走模型计划。
- 默认 `uv run pytest` 通过（新增 2 个测试函数，543+43 / 583+3 / 586）；`ruff check` / `ruff format --check` /
  `mypy app` 通过；PG 工单集成用例在有测试库时通过。

## 待定

- 是否允许用户编辑已创建工单的描述：属于写操作，需要审批/权限模型，未做。
- 描述是否要做敏感信息脱敏：当前与标题同边界，未做额外过滤。
- 工单管理端（IT 编辑描述/处理人/状态）不在本仓库范围。
