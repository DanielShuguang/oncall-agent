# 常见任务 recipe 与代码风格

> 从 [AGENTS.md](../../AGENTS.md) 拆出：§5 常见任务 recipe、§6 代码风格。

## 5. 常见任务 recipe

### 5.1 新增一个事件类型

1. 改 [docs/03-api-contract.md](../03-api-contract.md)：加 type + payload 表 + 前端动作
2. `server/app/schemas/event.py` → `EventType` 追加
3. `web/src/features/chat/types.ts` → `EventType` 联合追加
4. `web/src/features/chat/machine.ts` → `runtimeReducer` 加分支（**必须先想清楚非法转移**）
5. `web/src/features/chat/machine.test.ts` → 加一条归约测试
6. 若是状态转移触发条件，同步 `TRANSITIONS` 表

### 5.2 新增一个工具

1. 在 `tools/builtin.py` 注册 `ToolSpec`（治理逻辑仍只在 `tools/registry.py`）
2. 明确 `is_write` / `roles` / `retryable`
3. 决定降级行为，写进 [docs/06-tool-governance.md](../06-tool-governance.md) 的降级表
4. `server/tests/test_tools_guard.py` 至少覆盖：权限拒绝、保留字段、写操作挂起（+ 超时路径若适用）
5. 更新文档 8.3 工具清单表

### 5.3 新增一个 Agent 节点

1. 读 [docs/04-agent-design.md](../04-agent-design.md) 第 3 节，确认它属于「规则」还是「LLM」
2. 实现为纯函数 `(state, deps) -> dict`，放 `agent/nodes/`
3. 在 `agent/graph.py` 的 `NODES` / `SEQUENTIAL_EDGES` 加节点与边；条件边改 `next_node()`
4. **不改变**「8 节点只有 2 个调 LLM」的基线，若要改，先改 `docs/04`

### 5.4 改表结构

1. 改 `server/app/models/`
2. `uv run alembic revision --autogenerate -m "xxx"`，**人工审一遍**（autogenerate 会漏索引/CHECK）
3. 迁移必须写 `downgrade`
4. 同步 [docs/02-data-model.md](../02-data-model.md)

### 5.5 改检索参数 / 提示词 / 多轮历史

必须跑 `make eval` 并与基线对比；动了 `app/agent/history.py`（追问判定、`topic_head`、
`context_query`、历史预算）、`app/agent/nodes/retrieve.py` 的原句优先判定，还要跑
`make eval-multiturn`（`coref_acc` 与 `shift_acc` 各 ≥ 85%，见 docs/08 §3.2）。
回归超过 -3pp 不允许合并（见 `docs/08` 第 6 节）。

## 6. 代码风格

**Python**：ruff（line 100）+ mypy；`app/agent`、`app/tools` 开严格模式；异常在工具边界必须兜住；注释只写「为什么」。
**TypeScript**：`strict: true`；禁 `any`，用 `unknown` + 收窄；状态逻辑写成纯函数以便测试。
**样式**：一律 Tailwind CSS utility class；色值/字号只从 `web/src/styles/global.css` 的 `@theme` 令牌取（`bg-panel`/`text-muted`），不写内联 `style`、不新增 `.oncall-xxx` 全局类。
**组件**：通用组件用 shadcn（`pnpm dlx shadcn@latest add <name>` → `src/components/ui/`），不手写 Dialog/Select/Table；改外观走令牌映射，不改组件主色（ADR-0008）。
**代码约束**：oxc 系（`oxlint` 查问题 + `oxfmt` 格式化），不再使用 Biome；新增 lint 规则改 `web/.oxlintrc.json` 并说明理由。
**提交信息**：`feat(agent): …` / `fix(tools): …` / `docs: …` / `chore: …`。
