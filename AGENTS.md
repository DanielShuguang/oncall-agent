# AGENTS.md

> 面向在本仓库工作的 AI 编码助手（也适用于人类协作者）。
> 这不是背景介绍，**是约束清单**。冲突时以 `docs/` 为准，不以本文为准。

## 0. 30 秒上下文

**OnCall** = 可私有化部署的企业服务台 Agent：查资产 → 验权限 → 调工具 → 开单 → 审批 → 回填。
技术栈：Python 3.12 + FastAPI + 显式 8 节点状态机（LangGraph 可选，ADR-0012） ｜ React 19 + Vite + Tailwind CSS ｜ PostgreSQL + pgvector ｜ SSE。

当前状态：**W6 私有化交付代码完成（D26 评测 50 条 / D27 compose+压测 / D28 demo；D29 文档收尾；8C16G 与 ARM64 未验收；D25 嵌入形态暂缓）；W6 后补了 D11 分类评测（50 条）、审批决议事务原子性（ADR-0016）、孤儿 run 回收（ADR-0017）、引用跳全文（ADR-0018）、文档级可见性（ADR-0019）、多轮上下文（ADR-0020）、数据保留清理（ADR-0021）、回答内容回收（ADR-0022）、正文按时间保留（ADR-0023）、多轮评测（ADR-0024）、追问原句优先（ADR-0025）、按用户日预算（ADR-0026）、审批快照保留（ADR-0027）、预算可观测性（ADR-0028）、工单自助查询（ADR-0029）、会话列表（ADR-0030）、历史引用回放（ADR-0031）、PDF 解析子进程隔离（ADR-0032）、会话历史分页（ADR-0033）、资产查询接表（ADR-0034）、历史运行过程回放（ADR-0035）、批量会话详情（ADR-0036）、工具配置变更历史（ADR-0037）、工单详情查询（ADR-0038）、会话列表按标题搜索（ADR-0039）、会话重命名（ADR-0040）、会话从列表移除（ADR-0041）与历史引用回填（ADR-0042）、已移除会话的查看与恢复（ADR-0043）、运行过程载荷上限（ADR-0044）、运行过程筛选与耗时聚合（ADR-0045）、审批等待时长回放（ADR-0046）、已移除会话的分页与搜索（ADR-0047）与审批积压与等待统计（ADR-0048）、已移除会话批量恢复（ADR-0049）、审批统计按日趋势与时间窗口（ADR-0050）、审批统计按工具/审批人分组（ADR-0051）、审批列表游标分页（ADR-0052）与已办审批按决议时间排序（ADR-0053）、已办审批筛选（ADR-0054）、批量恢复逐条结果（ADR-0055）、审批列表导出 CSV（ADR-0056）、审批列表首屏总数（ADR-0057）与审批统计按小时分布（ADR-0058）、会话恢复审计（ADR-0059）与审计列表分页（ADR-0060）、恢复审计按 session 反查（ADR-0061）、恢复审计 CSV 导出（ADR-0062）与会话恢复审计管理页（ADR-0063）、会话恢复审计列表总数（ADR-0064）、会话恢复审计统计（ADR-0065）、恢复审计统计按过滤（ADR-0066）与会话恢复审计按日期范围（ADR-0067）、审批统计聚合导出（ADR-0068）、会话置顶（ADR-0069）与恢复审计统计导出（ADR-0070）、审计日期快捷预设（ADR-0071）与会话批量移除（ADR-0072）、会话置顶数量上限（ADR-0073）、置顶容量提示（ADR-0074）、记住审计日期预设（ADR-0075）、窄屏会话抽屉（ADR-0076）、抽屉焦点陷阱（ADR-0077）、记住审计过滤与统计窗口（ADR-0078）、刷新恢复上次会话（ADR-0079）、切换账号清理本地偏好（ADR-0080）、置顶审计（ADR-0081）、置顶审计分页（ADR-0082）、置顶审计保留清理（ADR-0083）、置顶审计 CSV 导出（ADR-0084）与置顶审计管理页（ADR-0085）、置顶审计日期过滤（ADR-0086）与置顶审计按日统计（ADR-0087）与置顶审计首屏总数（ADR-0088）、置顶审计统计跟随过滤（ADR-0089）、置顶审计统计 CSV 导出（ADR-0090）、置顶审计日期快捷预设（ADR-0091）、置顶审计按小时分布（ADR-0092）、置顶上限可配置（ADR-0093）、CSV 导出下载审计（ADR-0094）、导出审计保留清理（ADR-0095）、导出审计列表 CSV（ADR-0096）、导出 CSV 内容哈希（ADR-0097）、工具配置变更历史日期范围（ADR-0098）、工具变更历史 CSV 导出（ADR-0099）、工具配置变更历史分页与总数（ADR-0100）、工具配置变更历史按变更人/来源过滤（ADR-0101）、工具配置变更历史游标过期（ADR-0102）、工具历史游标过期后的重新加载（ADR-0103）、窄屏会话抽屉左滑关闭（ADR-0104）、工具历史游标 TTL 可配置（ADR-0105）、工具配置变更历史双向排序（ADR-0106）、导出审计日期快捷预设（ADR-0107）、恢复已移除会话时恢复置顶（ADR-0108）、恢复审计记录恢复置顶数（ADR-0109）、恢复审计统计的恢复置顶汇总（ADR-0110）、恢复审计统计未恢复置顶提示（ADR-0111）、工具配置变更历史回滚（ADR-0112）、回滚前差异预览（ADR-0113）、回滚来源独立（ADR-0114）、审批统计自动刷新（ADR-0115）、审批统计自动刷新开关与失败提示（ADR-0116）、回滚预览读取执行瞬间当前配置（ADR-0117）、置顶/导出审计页记住日期预设（ADR-0118）、置顶/导出审计页记住非日期过滤（ADR-0119）、回滚预览附带工具代码默认配置（ADR-0120）、工具配置变更历史批量回滚（ADR-0121）、审批统计自动刷新开关持久化（ADR-0122）、审批统计自动刷新间隔可配置（ADR-0123）、审批统计自定义刷新间隔（ADR-0124）、恢复审计统计按日恢复置顶数（ADR-0125）、置顶审计统计窗口按浏览器记住（ADR-0126）、审批统计窗口按浏览器记住（ADR-0127）、审批统计分组按浏览器记住（ADR-0128）、工具配置变更历史保留清理（ADR-0129）、工具历史保留清理时间索引（ADR-0130）、会话列表翻页去重（ADR-0131）、已移除会话列表显示移除时置顶（ADR-0132）、置顶超限提示（ADR-0133）、已移除会话列表首屏总数（ADR-0134）、已办审批筛选按浏览器记住（ADR-0135）、恢复审计统计按日未恢复置顶数（ADR-0136）、恢复审计统计未恢复置顶总数（ADR-0137）、恢复审计统计提示使用服务端未恢复数（ADR-0138）、恢复审计统计导出未恢复置顶响应头（ADR-0139）、恢复审计统计卡显示未恢复置顶（ADR-0140）、已移除会话按移除时置顶过滤（ADR-0141）、已移除会话过滤记忆（ADR-0142）、未恢复置顶解释按需显示（ADR-0143）、工具历史变更人前缀过滤（ADR-0144）、恢复审计统计卡活动日可展开（ADR-0145）、置顶/导出审计页记住手填日期范围（ADR-0146）、已移除会话搜索词按浏览器记住（ADR-0147）、工单创建收集问题描述（ADR-0148）、工单列表显示问题摘要（ADR-0149）、工单列表回答真实总数（ADR-0150）、工单空结果按状态说明（ADR-0151）、工单列表显示处理人（ADR-0152）、工单列表显示完成日期（ADR-0153）、工单查询按状态词过滤（ADR-0154）、工单查询索引（ADR-0155）、资产查询索引（ADR-0156）、资产列表显示真实总数（ADR-0157）、资产查询按状态词过滤（ADR-0158）、资产查询按类型词过滤（ADR-0159）、资产回答显示保修期（ADR-0160）、资产回答显示位置（ADR-0161）、工单列表按优先级过滤（ADR-0162）、工单列表按分类过滤（ADR-0163）、工单列表与详情显示关联资产（ADR-0164）、工单按关联资产过滤（ADR-0165）、工单关联资产查询索引（ADR-0166）、资产查询按保修状态过滤（ADR-0167）、资产查询按位置过滤（ADR-0168）、工单列表与详情显示分类（ADR-0169）、工单优先级中文标签（ADR-0170）、资产状态中文标签（ADR-0171）、资产类型中文标签（ADR-0172）、资产 IP 按需展示（ADR-0173）、保修在保/过保区分（ADR-0174）、工单列表按 UTC 日期范围过滤（ADR-0175）、资产查询按 IP 精确过滤（ADR-0176）、工单日期范围支持相对与显式日期（ADR-0177）、工单列表按数量词返回（ADR-0178）、资产列表按数量词返回（ADR-0179）、列表数量词支持全部/所有（ADR-0180）、工具历史筛选记忆（ADR-0181）、工单关键词过滤（ADR-0182）、资产查询按型号过滤（ADR-0183）、工单关键词按字段过滤（ADR-0184）**。
写代码前先确认你要做的是路线图里的哪一天（`docs/10-roadmap-6weeks.md`）。

## 1. 开始前必读（按顺序，别跳）

1. [docs/00-index.md](docs/00-index.md) —— 文档地图
2. [docs/03-api-contract.md](docs/03-api-contract.md) —— **前后端唯一契约**
3. [docs/06-tool-governance.md](docs/06-tool-governance.md) —— 本项目的核心价值
4. [docs/10-roadmap-6weeks.md](docs/10-roadmap-6weeks.md) —— 你该做哪一天的事
5. 对应模块文档：`01` 架构 / `02` 数据 / `04` Agent / `05` RAG / `07` 前端 / `08` 评测 / `09` 部署

**文档是契约。** 文档与代码冲突时：先改文档、再改代码，或明确提出问题；**不要默默改代码**。

## 2. 仓库地图（含禁止事项）

| 路径 | 职责 | 禁止 |
|---|---|---|
| `server/app/api/` | 参数校验、鉴权、调 service、返回/流式 | 放业务规则、写 SQL、拼提示词 |
| `server/app/core/` | 配置、日志、SSE 编码、存储、限流、预算 | 掺业务语义 |
| `server/app/agent/` | 状态机、节点、提示词 | 节点内直接调 HTTP / 写库 / 发事件 |
| `server/app/gateway/` | 模型选择、调用、计量、降级 | 做业务判断 |
| `server/app/tools/` | 工具注册、校验、权限、执行、超时 | 在 MCP server 里重复实现治理（MCP 传输尚未接入，目标边界） |
| `server/app/rag/` | 解析、切分、索引、检索、引用 | 在业务代码里直接写向量 SQL |
| `server/app/eval/` | 评测集与执行器 | 静默剔除失败用例 |
| `web/src/features/chat/` | 状态机、SSE 客户端、对话 UI | 用 boolean 拼状态 |
| `web/src/features/console/` | 管理后台 | 绕过治理直接调工具 |
| `web/src/components/ui/` | shadcn/ui 组件（源码复制，见 ADR-0008） | 手改样式时绕开设计令牌 |
| `web/src/styles/global.css` | Tailwind 入口与 `@theme` 设计令牌 | 写具体组件的样式 |
| `docs/` | 设计契约 | 与代码不一致却不更新 |

## 3. 命令（不要自己造脚本）

Windows 用 `pwsh -File scripts/dev.ps1 <target>`，其余用 `make <target>`，两者等价。

| 目标 | 作用 |
|---|---|
| `up` / `down` / `logs` | 起停 postgres + redis |
| `install` | `uv sync --all-extras` + `pnpm install` |
| `api` | `uvicorn app.main:app --reload --port 8000` |
| `web` | `vite`（5173，`/api` 已代理到 8000） |
| `fmt` | `ruff format` + `oxfmt` |
| `lint` | `ruff check` + `mypy app` + `oxlint` + `oxfmt --check` |
| `test` | `pytest` + `vitest` |
| `eval` / `eval-classify` / `eval-multiturn` / `seed` | RAG 评测基线 / 意图分类评测（D11）/ 多轮评测（追问指代 + 话题切换 + 隔离对照，ADR-0024/0025）/ 演示数据（W2 已实现，见 docs/05、docs/08） |
| `stack` / `stack-down` | 整栈容器化（api + web + 中间件，8080） |
| `images` | 导出离线镜像 tar |
| `loadtest` / `demo` | SSE 压测 / 三条演示剧本 |
| `reap` | 回收进程中断的 `running` run（只收敛状态，不重放写操作，ADR-0017） |
| `prune` | 清理超过保留期的事件、run 正文、审批快照与过期授权、模型计量、会话恢复审计、置顶审计、导出审计与工具历史（`--dry-run` 先看候选，ADR-0021/0023/0027/0059/0083/0095/0129） |
| `backfill-citations` | 为旧 run 从 `message.completed` 回填引用快照（`--dry-run` 先看候选，ADR-0042） |

单独跑：

```bash
cd server && uv run pytest -q
cd server && uv run ruff check . && uv run mypy app
cd web && pnpm exec tsc --noEmit && pnpm test && pnpm lint && pnpm format:check
```

## 4. 硬规则（R1–R13，review 时按编号提）

| # | 规则 | 为什么 |
|---|---|---|
| R1 | 事件类型**只增不改**，payload 只加可选字段 | 前端要兼容旧事件；改名等于破坏契约 |
| R2 | 事件**先落库、再推送** | 推送失败不能丢数据；回放依赖事件表 |
| R3 | 工具治理只写在 `tools/registry.py` | 换传输（stdio/HTTP）时不能重复实现 |
| R4 | `api/` 不写业务、不写 SQL | 路由薄层，便于替换传输层 |
| R5 | 节点**不发事件**，由 runtime 统一发 | 避免节点里到处 `yield`，也便于回放 |
| R6 | 金额一律用「分」整数；时间戳一律 UTC | 浮点误差、时区错乱都是线上事故 |
| R7 | `seq` 在单 run 内从 1 递增，**禁止按时间戳排序** | 同毫秒事件会乱序 |
| R8 | 前端遇到未知事件**必须忽略**，不能 throw | 后端加事件时旧前端不能白屏 |
| R9 | 身份字段（`user_id`/`role`/`tenant`…）只能来自服务端会话 | 模型入参里的身份一律拒绝（`RESERVED_ARGS`） |
| R10 | 写操作必须人工审批；写操作只在**声明幂等**后才允许重试 | 重试 = 重复开单 |
| R11 | 写进简历/README 的每个数字都要有口径（怎么测 / 测几次 / 什么条件） | 数字溯源，测不出来就删掉 |
| R12 | 不引入被否决的依赖 | 见第 7 节反模式 |
| R13 | 不提交 `.env`、密钥、真实客户数据 | — |

## 5. 常见任务 recipe

### 5.1 新增一个事件类型

1. 改 [docs/03-api-contract.md](docs/03-api-contract.md)：加 type + payload 表 + 前端动作
2. `server/app/schemas/event.py` → `EventType` 追加
3. `web/src/features/chat/types.ts` → `EventType` 联合追加
4. `web/src/features/chat/machine.ts` → `runtimeReducer` 加分支（**必须先想清楚非法转移**）
5. `web/src/features/chat/machine.test.ts` → 加一条归约测试
6. 若是状态转移触发条件，同步 `TRANSITIONS` 表

### 5.2 新增一个工具

1. 在 `tools/builtin.py` 注册 `ToolSpec`（治理逻辑仍只在 `tools/registry.py`）
2. 明确 `is_write` / `roles` / `retryable`
3. 决定降级行为，写进 [docs/06-tool-governance.md](docs/06-tool-governance.md) 的降级表
4. `server/tests/test_tools_guard.py` 至少覆盖：权限拒绝、保留字段、写操作挂起（+ 超时路径若适用）
5. 更新文档 8.3 工具清单表

### 5.3 新增一个 Agent 节点

1. 读 [docs/04-agent-design.md](docs/04-agent-design.md) 第 3 节，确认它属于「规则」还是「LLM」
2. 实现为纯函数 `(state, deps) -> dict`，放 `agent/nodes/`
3. 在 `agent/graph.py` 的 `NODES` / `SEQUENTIAL_EDGES` 加节点与边；条件边改 `next_node()`
4. **不改变**「8 节点只有 2 个调 LLM」的基线，若要改，先改 `docs/04`

### 5.4 改表结构

1. 改 `server/app/models/`
2. `uv run alembic revision --autogenerate -m "xxx"`，**人工审一遍**（autogenerate 会漏索引/CHECK）
3. 迁移必须写 `downgrade`
4. 同步 [docs/02-data-model.md](docs/02-data-model.md)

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

## 7. 反模式（明确不要做）

| 想做的事 | 为什么不行 | 正确做法 |
|---|---|---|
| 用 `AgentExecutor` 一把梭 | 黑盒，讲不清工具边界 | 自己写节点 + 显式状态机（ADR-0012） |
| 用 `EventSource` 收流 | 无法带 POST 与鉴权头 | `fetch` + `ReadableStream` |
| 上 LiteLLM 做网关 | 路由/降级/预算正是要讲的设计，不能被配置化 | 自研薄层（~300 行） |
| 让模型判断「这个操作安全」 | 可被提示词注入 | 审批 + 服务端权限判定 |
| 空检索结果直接喂给模型 | 幻觉头号来源 | 兜底话术 + 转人工 + 记 badcase |
| 引入 Milvus / 独立向量集群 | 私有化组件翻倍，5 万 chunk 用不上 | pgvector（见 ADR-0004） |
| 搞 pnpm workspace + turborepo | 6 周项目里边际收益极低 | 两目录各自管依赖，compose 编排 |
| 为了好看加动画/炫技组件 | 时间预算会崩 | 先保三条剧本能演示 |
| 重新拉回 antd / 组件库自带样式 | 与 Tailwind 抢样式优先级，改一处要翻两套文档 | shadcn 组件 + `@theme` 令牌（ADR-0008） |
| 跑 `shadcn add --all`，或改生成组件的硬编码主色 | 一次全加会把用不上的依赖和新 API 带进来；改主色等于长出第二套色板 | 只加需要的组件；颜色改 `global.css` 的令牌映射 |
| 用 CSS Modules / styled-components 写组件样式 | 与 utility 体系并存会产生第二套设计令牌 | Tailwind + `@theme`，见 ADR-0006 |
| 静默跳过失败用例 | 评测失去意义 | 原样展示，写进失败归因 |
| 在简历/README 写测不出的数字 | 被追问就穿 | 口径三件套，测不出就删 |

## 8. 完成标准（DoD）

- [ ] `make lint` 通过（ruff + mypy + oxlint + oxfmt --check）
- [ ] `make test` 通过（pytest + vitest）
- [ ] 涉及接口/事件 → `docs/03-api-contract.md` 已更新
- [ ] 涉及表 → alembic 迁移已生成并人工审过 + `docs/02` 已更新
- [ ] 涉及工具 → 治理测试已加 + `docs/06` 降级表已更新
- [ ] 涉及取舍 → 补一篇 `docs/decisions/`
- [ ] 没有新增 `TODO` 而不写归属里程碑

## 9. 当前待办（按路线图）

| 里程碑 | 事项 | 文件 |
|---|---|---|
| W1 D2 | ✅ 已完成：本地 JWT（CLI 签发 + Bearer 校验 + run 归属） | `core/security.py`, `api/deps.py`, `cli.py` |
| W1 D4 | ✅ 已完成：Postgres store + alembic 0001 + `Last-Event-ID` 续传 | `core/store.py`, `migrations/` |
| W1 D5 | ✅ 已完成：手写运行时 + 规则节点 + `query_cmdb` 走治理层 | `agent/runtime.py`, `agent/nodes/*`, `tools/builtin.py` |
| W2 | ✅ 已完成：50 篇 seed + 解析/切分 + pgvector/tsvector + 混合检索/引用 + 20 条评测 | `rag/*`, `seed/*`, `eval/*` |
| W3 | ✅ 已完成：8 节点图 + 审批闭环（显式转移表，ADR-0012） | `agent/graph.py`, `agent/nodes/*`, `approvals/*` |
| W4 | ✅ 已完成：模型网关 + 成本看板 + 运行回放（ADR-0013） | `gateway/*`, `core/limits.py`, `api/cost.py` |
| W5 | ✅ 已完成：后台四页 + 工具配置覆盖（ADR-0014）；D24 引用跳全文与多轮上下文在 W6 后补完（ADR-0018 / ADR-0020），可见性在 ADR-0019 收紧为文档级；D25 iframe 暂缓 | `web/src/features/console/*`, `tools/policy.py`, `features/chat/CitationPreviewDialog.tsx` |
| W6 | ✅ 代码完成：50 条评测、整栈 compose/离线镜像、压测、demo（D29 文档收尾；8C16G/ARM64 未验收）；W6 后补 D11 分类评测、审批事务 [ADR-0016](docs/decisions/0016-approval-decision-transaction.md)、孤儿 run 回收 [ADR-0017](docs/decisions/0017-stale-run-recovery.md)、引用跳全文 [ADR-0018](docs/decisions/0018-citation-fulltext-preview.md)、文档级可见性 [ADR-0019](docs/decisions/0019-document-level-access.md)、多轮上下文 [ADR-0020](docs/decisions/0020-multi-turn-context.md)、数据保留清理 [ADR-0021](docs/decisions/0021-data-retention.md)、回答内容回收 [ADR-0022](docs/decisions/0022-run-content-visibility.md) 与正文按时间保留 [ADR-0023](docs/decisions/0023-run-content-retention.md)、多轮评测 [ADR-0024](docs/decisions/0024-multiturn-eval.md)、追问原句优先 [ADR-0025](docs/decisions/0025-followup-original-first.md)、按用户日预算 [ADR-0026](docs/decisions/0026-user-daily-budget.md)、审批快照保留 [ADR-0027](docs/decisions/0027-approval-snapshot-retention.md)、预算可观测性 [ADR-0028](docs/decisions/0028-budget-observability.md)、工单自助查询 [ADR-0029](docs/decisions/0029-ticket-self-service-query.md)、会话列表 [ADR-0030](docs/decisions/0030-session-list.md)、历史引用回放 [ADR-0031](docs/decisions/0031-run-citations-replay.md)、PDF 解析子进程隔离 [ADR-0032](docs/decisions/0032-pdf-parse-subprocess.md)、会话历史分页 [ADR-0033](docs/decisions/0033-session-history-pagination.md)、资产查询接表 [ADR-0034](docs/decisions/0034-cmdb-assets-table.md) 与历史运行过程回放 [ADR-0035](docs/decisions/0035-run-timeline-replay.md)、批量会话详情 [ADR-0036](docs/decisions/0036-session-detail-batch.md)、工具配置变更历史 [ADR-0037](docs/decisions/0037-tool-setting-history.md)、工单详情查询 [ADR-0038](docs/decisions/0038-ticket-detail.md)、会话列表按标题搜索 [ADR-0039](docs/decisions/0039-session-search.md)、会话重命名 [ADR-0040](docs/decisions/0040-session-rename.md) 与会话从列表移除 [ADR-0041](docs/decisions/0041-session-remove.md)、历史引用回填 [ADR-0042](docs/decisions/0042-citation-backfill.md)、已移除会话的查看与恢复 [ADR-0043](docs/decisions/0043-hidden-session-restore.md)、运行过程载荷上限 [ADR-0044](docs/decisions/0044-timeline-payload-cap.md)、运行过程筛选与耗时聚合 [ADR-0045](docs/decisions/0045-timeline-filter-summary.md)、审批等待时长回放 [ADR-0046](docs/decisions/0046-approval-wait.md)、已移除会话分页与搜索 [ADR-0047](docs/decisions/0047-hidden-session-pagination.md)、审批积压与等待统计 [ADR-0048](docs/decisions/0048-approval-stats.md)、已移除会话批量恢复 [ADR-0049](docs/decisions/0049-hidden-session-batch-restore.md)、审批统计按日趋势 [ADR-0050](docs/decisions/0050-approval-trend.md)、审批统计按工具/审批人分组 [ADR-0051](docs/decisions/0051-approval-stats-groups.md)、审批列表游标分页 [ADR-0052](docs/decisions/0052-approval-list-pagination.md)、已办审批按决议时间排序 [ADR-0053](docs/decisions/0053-resolved-approval-order.md)、已办审批筛选 [ADR-0054](docs/decisions/0054-approval-list-filters.md)、批量恢复逐条结果 [ADR-0055](docs/decisions/0055-hidden-restore-results.md)、审批列表导出 CSV [ADR-0056](docs/decisions/0056-approval-export-csv.md)、审批列表首屏总数 [ADR-0057](docs/decisions/0057-approval-list-total.md)、审批统计按小时分布 [ADR-0058](docs/decisions/0058-approval-hourly-distribution.md)、会话恢复审计 [ADR-0059](docs/decisions/0059-session-restore-audit.md)、会话恢复审计列表分页 [ADR-0060](docs/decisions/0060-session-restore-audit-pagination.md)、恢复审计按 session 反查 [ADR-0061](docs/decisions/0061-session-restore-audit-session-filter.md)、恢复审计 CSV 导出 [ADR-0062](docs/decisions/0062-session-restore-audit-export.md)、会话恢复审计管理页 [ADR-0063](docs/decisions/0063-session-restore-audit-console.md)、会话恢复审计列表总数 [ADR-0064](docs/decisions/0064-session-restore-audit-total.md)、会话恢复审计统计 [ADR-0065](docs/decisions/0065-session-restore-audit-stats.md)、恢复审计统计按过滤 [ADR-0066](docs/decisions/0066-session-restore-audit-stats-filters.md)、会话恢复审计按日期范围 [ADR-0067](docs/decisions/0067-session-restore-audit-date-range.md)、审批统计聚合导出 [ADR-0068](docs/decisions/0068-approval-stats-export.md)、会话置顶 [ADR-0069](docs/decisions/0069-session-pin.md)、恢复审计统计导出 [ADR-0070](docs/decisions/0070-session-restore-audit-stats-export.md)、审计日期快捷预设 [ADR-0071](docs/decisions/0071-audit-date-presets.md)、会话批量移除 [ADR-0072](docs/decisions/0072-session-batch-hide.md)、会话置顶数量上限 [ADR-0073](docs/decisions/0073-session-pin-limit.md)、置顶容量提示 [ADR-0074](docs/decisions/0074-session-pin-capacity.md)、记住审计日期预设 [ADR-0075](docs/decisions/0075-audit-preset-memory.md)、窄屏会话抽屉 [ADR-0076](docs/decisions/0076-session-drawer.md)、抽屉焦点陷阱 [ADR-0077](docs/decisions/0077-session-drawer-focus-trap.md)、记住审计过滤与统计窗口 [ADR-0078](docs/decisions/0078-audit-filter-memory.md)、刷新恢复上次会话 [ADR-0079](docs/decisions/0079-last-session-restore.md)、切换账号清理本地偏好 [ADR-0080](docs/decisions/0080-local-preferences-on-account-switch.md)、置顶审计 [ADR-0081](docs/decisions/0081-session-pin-audit.md)、置顶审计分页 [ADR-0082](docs/decisions/0082-session-pin-audit-pagination.md)、置顶审计保留清理 [ADR-0083](docs/decisions/0083-session-pin-audit-retention.md)、置顶审计 CSV 导出 [ADR-0084](docs/decisions/0084-session-pin-audit-export.md) 与置顶审计管理页 [ADR-0085](docs/decisions/0085-session-pin-audit-console.md)、置顶审计日期过滤 [ADR-0086](docs/decisions/0086-session-pin-audit-date-range.md)、置顶审计按日统计 [ADR-0087](docs/decisions/0087-session-pin-audit-stats.md)、置顶审计首屏总数 [ADR-0088](docs/decisions/0088-session-pin-audit-total.md)、置顶审计统计跟随过滤 [ADR-0089](docs/decisions/0089-session-pin-audit-stats-filters.md)、置顶审计统计 CSV 导出 [ADR-0090](docs/decisions/0090-session-pin-audit-stats-export.md)、置顶审计日期快捷预设 [ADR-0091](docs/decisions/0091-pin-audit-date-presets.md)、置顶审计按小时分布 [ADR-0092](docs/decisions/0092-session-pin-audit-hourly.md)、置顶上限可配置 [ADR-0093](docs/decisions/0093-session-pin-limit-config.md)、CSV 导出下载审计 [ADR-0094](docs/decisions/0094-export-download-audit.md)、导出审计保留清理 [ADR-0095](docs/decisions/0095-export-audit-retention.md)、导出审计列表 CSV [ADR-0096](docs/decisions/0096-export-audit-list-export.md)、导出 CSV 内容哈希 [ADR-0097](docs/decisions/0097-export-content-hash.md)、工具配置变更历史日期范围 [ADR-0098](docs/decisions/0098-tool-history-date-range.md)、工具变更历史 CSV 导出 [ADR-0099](docs/decisions/0099-tool-history-export.md)、工具配置变更历史分页与总数 [ADR-0100](docs/decisions/0100-tool-history-pagination.md)、工具配置变更历史按变更人/来源过滤 [ADR-0101](docs/decisions/0101-tool-history-filters.md)、工具配置变更历史游标过期 [ADR-0102](docs/decisions/0102-tool-history-cursor-expiry.md)、工具历史游标过期后的重新加载 [ADR-0103](docs/decisions/0103-tool-history-cursor-reload.md)、窄屏会话抽屉左滑关闭 [ADR-0104](docs/decisions/0104-session-drawer-swipe-close.md)、工具历史游标 TTL 可配置 [ADR-0105](docs/decisions/0105-tool-history-cursor-ttl-config.md)、工具配置变更历史双向排序 [ADR-0106](docs/decisions/0106-tool-history-order.md)、导出审计日期快捷预设 [ADR-0107](docs/decisions/0107-export-audit-date-presets.md)、恢复已移除会话时恢复置顶 [ADR-0108](docs/decisions/0108-hidden-restore-pin.md)、恢复审计记录恢复置顶数 [ADR-0109](docs/decisions/0109-restore-repinned-count.md)、恢复审计统计的恢复置顶汇总 [ADR-0110](docs/decisions/0110-restore-audit-repinned-stats.md)、恢复审计统计未恢复置顶提示 [ADR-0111](docs/decisions/0111-restore-audit-unrestored-hint.md)、工具配置变更历史回滚 [ADR-0112](docs/decisions/0112-tool-setting-rollback.md)、回滚前差异预览 [ADR-0113](docs/decisions/0113-rollback-preview.md)、回滚来源独立 [ADR-0114](docs/decisions/0114-tool-rollback-source.md)、审批统计自动刷新 [ADR-0115](docs/decisions/0115-approval-stats-auto-refresh.md)、审批统计自动刷新开关与失败提示 [ADR-0116](docs/decisions/0116-approval-stats-auto-refresh-toggle.md)、回滚预览读取执行瞬间当前配置 [ADR-0117](docs/decisions/0117-rollback-current-preview.md)、置顶/导出审计页记住日期预设 [ADR-0118](docs/decisions/0118-audit-preset-memory.md)、置顶/导出审计页记住非日期过滤 [ADR-0119](docs/decisions/0119-audit-page-filter-memory.md)、回滚预览附带代码默认 [ADR-0120](docs/decisions/0120-rollback-code-default.md)、工具配置变更历史批量回滚 [ADR-0121](docs/decisions/0121-tool-history-batch-rollback.md)、审批统计自动刷新开关持久化 [ADR-0122](docs/decisions/0122-approval-refresh-preference.md)、审批统计自动刷新间隔可配置 [ADR-0123](docs/decisions/0123-approval-refresh-interval.md)、审批统计自定义刷新间隔 [ADR-0124](docs/decisions/0124-approval-refresh-custom-interval.md)、恢复审计统计按日恢复置顶数 [ADR-0125](docs/decisions/0125-restore-audit-daily-repinned.md)、置顶审计统计窗口按浏览器记住 [ADR-0126](docs/decisions/0126-pin-audit-stats-window.md)、审批统计窗口按浏览器记住 [ADR-0127](docs/decisions/0127-approval-stats-window.md)、审批统计分组按浏览器记住 [ADR-0128](docs/decisions/0128-approval-stats-group.md)、工具配置变更历史保留清理 [ADR-0129](docs/decisions/0129-tool-history-retention.md)、工具历史保留清理时间索引 [ADR-0130](docs/decisions/0130-tool-history-time-index.md)、会话列表翻页去重 [ADR-0131](docs/decisions/0131-session-page-dedup.md)、已移除会话列表显示移除时置顶 [ADR-0132](docs/decisions/0132-hidden-session-pin-flag.md)、置顶超限提示 [ADR-0133](docs/decisions/0133-pin-overflow-hint.md)、已移除会话列表首屏总数 [ADR-0134](docs/decisions/0134-hidden-session-total.md)、已办审批筛选按浏览器记住 [ADR-0135](docs/decisions/0135-approval-filter-memory.md)、恢复审计统计按日未恢复置顶数 [ADR-0136](docs/decisions/0136-restore-audit-unrestored.md)、恢复审计统计未恢复置顶总数 [ADR-0137](docs/decisions/0137-restore-audit-unrestored-total.md)、恢复审计统计提示使用服务端未恢复数 [ADR-0138](docs/decisions/0138-restore-audit-unrestored-source.md)、恢复审计统计导出未恢复置顶响应头 [ADR-0139](docs/decisions/0139-restore-stats-unrestored-header.md)、恢复审计统计卡显示未恢复置顶 [ADR-0140](docs/decisions/0140-restore-audit-card-unrestored.md)、已移除会话按移除时置顶过滤 [ADR-0141](docs/decisions/0141-hidden-session-pin-filter.md)、已移除会话过滤记忆 [ADR-0142](docs/decisions/0142-hidden-pin-filter-memory.md)、未恢复置顶解释按需显示 [ADR-0143](docs/decisions/0143-unrestored-explanation-conditional.md)、工具历史变更人前缀过滤 [ADR-0144](docs/decisions/0144-tool-history-prefix-filter.md)、恢复审计统计卡活动日可展开 [ADR-0145](docs/decisions/0145-restore-audit-days-expand.md)、置顶/导出审计页记住手填日期范围 [ADR-0146](docs/decisions/0146-audit-custom-date-memory.md)、已移除会话搜索词记忆 [ADR-0147](docs/decisions/0147-hidden-session-query-memory.md)、工单创建收集问题描述 [ADR-0148](docs/decisions/0148-create-ticket-description.md)、工单列表显示问题摘要 [ADR-0149](docs/decisions/0149-ticket-list-description.md)、工单列表回答真实总数 [ADR-0150](docs/decisions/0150-ticket-list-total.md)、工单空结果按状态说明 [ADR-0151](docs/decisions/0151-ticket-empty-filtered-answer.md)、工单列表显示处理人 [ADR-0152](docs/decisions/0152-ticket-list-assignee.md)、工单列表显示完成日期 [ADR-0153](docs/decisions/0153-ticket-list-resolved-at.md)、工单查询按状态词过滤 [ADR-0154](docs/decisions/0154-ticket-status-word-filter.md)、工单查询索引 [ADR-0155](docs/decisions/0155-ticket-query-indexes.md)、资产查询索引 [ADR-0156](docs/decisions/0156-asset-owner-index.md)、资产列表显示真实总数 [ADR-0157](docs/decisions/0157-asset-total.md)、资产列表按状态词过滤 [ADR-0158](docs/decisions/0158-asset-status-filter.md)、资产列表按类型词过滤 [ADR-0159](docs/decisions/0159-asset-type-filter.md)、资产回答显示保修期 [ADR-0160](docs/decisions/0160-asset-warranty-answer.md)、资产回答显示位置 [ADR-0161](docs/decisions/0161-asset-answer-location.md)、工单列表按优先级过滤 [ADR-0162](docs/decisions/0162-ticket-priority-filter.md)、工单列表按分类过滤 [ADR-0163](docs/decisions/0163-ticket-category-filter.md)、工单列表与详情显示关联资产 [ADR-0164](docs/decisions/0164-ticket-list-asset.md)、工单按关联资产过滤 [ADR-0165](docs/decisions/0165-ticket-asset-filter.md)、工单关联资产查询索引 [ADR-0166](docs/decisions/0166-ticket-asset-query-index.md)、资产查询按保修状态过滤 [ADR-0167](docs/decisions/0167-asset-warranty-filter.md)、资产查询按位置过滤 [ADR-0168](docs/decisions/0168-asset-location-filter.md)、工单列表与详情显示分类 [ADR-0169](docs/decisions/0169-ticket-list-category.md)、工单优先级中文标签 [ADR-0170](docs/decisions/0170-ticket-priority-label.md)、资产状态中文标签 [ADR-0171](docs/decisions/0171-asset-status-label.md)、资产类型中文标签 [ADR-0172](docs/decisions/0172-asset-type-label.md)、资产 IP 按需展示 [ADR-0173](docs/decisions/0173-asset-ip-answer.md)、保修在保/过保区分 [ADR-0174](docs/decisions/0174-asset-warranty-expired.md)、工单日期范围 [ADR-0175](docs/decisions/0175-ticket-date-range.md)、资产 IP 过滤 [ADR-0176](docs/decisions/0176-asset-ip-filter.md)、工单日期支持相对与显式日期 [ADR-0177](docs/decisions/0177-ticket-date-relative.md)、工单列表按数量词返回 [ADR-0178](docs/decisions/0178-ticket-list-limit.md)、资产列表按数量词返回 [ADR-0179](docs/decisions/0179-asset-list-limit.md)、列表数量词支持全部/所有（ADR-0180）、工具历史筛选记忆（ADR-0181） | `server/Dockerfile`, `web/Dockerfile`, `docker-compose*.yml`, `app/eval/classify.py`, `app/approvals/store.py`, `app/runs/recovery.py`, `app/runs/retention.py`, `app/runs/content.py`, `app/runs/timeline.py`, `app/rag/preview.py`, `app/rag/access.py`, `app/rag/pdf_isolation.py`, `app/api/kb.py`, `app/budgets/*`, `app/api/admin_budgets.py`, `app/core/limits.py`, `app/core/csv.py`, `app/tools/tickets.py`, `app/tools/assets.py`, `app/tools/policy.py`, `app/models/tool_setting.py`, `app/models/session_title.py`, `app/models/session_hidden.py`, `app/models/session_restore_audit.py`, `app/models/session_pin.py`, `app/models/session_pin_audit.py`, `app/models/export_audit.py`, `app/models/business.py`, `app/api/export_audits.py`, `app/api/runs.py`, `app/api/admin_sessions.py`, `app/api/admin_pins.py`, `app/api/admin_tools.py`, `app/runs/citation_backfill.py` |

> 迁移现在到 0032（kb + assets/tickets + approvals + 授权按用户隔离 + model_calls + tool_settings + 文档可见性 + 会话索引 + 事件清理标记/索引 + 回答引用快照 + 正文清理标记/索引 + 按用户日预算覆盖 + 回答引用快照回放 `runs.citations` + 工具配置变更历史 `tool_setting_changes` + 会话显示标题 `session_titles` + 从列表移除的会话 `hidden_sessions` + 已办审批决议时间索引 `idx_approvals_resolved` + 会话恢复审计 `session_restore_audits` + 恢复审计按 session 反查索引 `idx_session_restore_audits_sessions` + 会话置顶 `pinned_sessions` + 置顶审计 `session_pin_audits` + CSV 导出下载审计 `export_audits` + 导出审计资源 CHECK 扩展（ADR-0096）+ 导出内容哈希 `export_audits.content_sha256`（ADR-0097）+ 导出审计资源 CHECK 扩为 8 种（ADR-0099）+ `hidden_sessions.was_pinned`（ADR-0108）+ `session_restore_audits.repinned_count`（ADR-0109）+ 工具历史保留清理时间索引 `idx_tool_setting_changes_time`（ADR-0130）+ 工单查询索引 `idx_tickets_requester_created` / `idx_tickets_requester_status_created`（ADR-0155）+ 资产 owner_id 索引 `idx_assets_owner`（ADR-0156）+ 工单关联资产索引 `idx_tickets_requester_asset_created`（ADR-0166））；审批快照清理用 `state = '{}'` 做标记、不需要迁移（ADR-0027）；改检索参数/语料必须跑 `make eval` 并对比
> `docs/eval/baseline-v1.md`（回归超过 -3pp 不合并）。

## 10. 不确定时

不要猜。三种选择，按优先级：

1. 查 `docs/`，尤其 `decisions/` 里已记录过的取舍
2. 把问题写成 `docs/decisions/000X-*.md` 的「待定」段落并说明候选方案
3. 直接问人

**宁可停下来问，也不要写一段"看起来能跑但说不清为什么"的代码** —— 这个项目的全部价值就在于每个决策都能讲清楚。
