# OnCall

**私有化企业智能体工作台** —— 查资产 → 验权限 → 调工具 → 开单 → 审批 → 回填，全链路可控、可审计、可计量。

面向企业 IT 服务台 / 售后工单场景：Agent 可以直接查 CMDB、检索知识库、调用诊断工具、生成工单，但**任何写操作都必须经过人工审批**，每一次对话都能算清 token 成本与引用来源。

> 这个项目同时是一份求职作品：用真实的工程取舍回答"你如何让 Agent 在生产环境里可控"。

---

## 为什么是它

| 问题 | 常见做法 | 本项目做法 |
|---|---|---|
| 模型能不能直接写库？ | 能，Demo 里很常见 | 不能。权限、写库、金额、审批全部由业务代码判定，模型只产出意图与参数 |
| 工具调用失败怎么办？ | 加重试 | 按错误类型决定是否重试 + 指数退避 + 抖动 + 业务降级 |
| 回答错了怎么查？ | 看日志 | 每个答案带原文引用；运行可按事件完整回放（事件默认保留 180 天）；引用文档收权后旧回答不再展示 |
| 花了多少钱？ | 月底看账单 | 单次对话实时计量，按 run / 天 / 模型聚合 |
| 能不能私有化？ | 依赖云 API | 本地模型（vLLM / Ollama）+ docker-compose 一键部署；资源目标 8C16G，当前只完成开发机链路验证 |

## 核心能力

1. **RAG 知识库**：混合检索（BM25 + 向量 + RRF）+ rerank + 引用溯源（可跳全文）+ 文档级可见范围（公开 / 指定角色，召回前过滤）+ 无命中兜底
2. **工具层**：统一 `ToolSpec` 注册 + 治理；传输可替换（当前进程内调用，MCP/HTTP 传输未接）
3. **Agent 运行时**：显式 8 节点状态机（LangGraph 可选），只有 2 个节点调 LLM（规则优先）；多轮上下文由服务端按会话注入（3 轮，追问自动拼最近几轮的检索词），客户端不传历史
4. **工具治理**：白名单、会话级权限、单工具超时、错误分类重试、业务降级、保留字段拒绝
5. **人工审批**：写操作必须确认，支持"本会话内允许"
6. **模型网关**：多模型接入、规则路由、限流、每日预算（全局 + 按用户）、成本埋点
7. **可观测与保留**：事件落库、断线续跑、按 run 回放、成本与质量看板；事件/计量/问答正文按保留期清理（默认 180 天），run 摘要保留；回答内容按**当前**文档可见性回收，撤权立即生效
8. **私有化交付**：docker-compose + 离线镜像 + mock 模式（不填模型 key 也能演示）

## 架构

```
企业微信 / Web 门户
        │  SSE
┌───────▼────────────────────────────────────┐
│  Web 前端（React 19 + TS + Tailwind CSS）     │
│  对话流 / 工具卡片 / 工单卡 / 审批 / 成本看板   │
└───────┬────────────────────────────────────┘
        │  HTTP + SSE
┌───────▼────────────────────────────────────┐
│  FastAPI 网关                                 │
│  鉴权 / 会话 / 限流 / 预算 / 事件落库          │
└───┬──────────────┬──────────────┬───────────┘
    │              │              │
┌───▼────┐   ┌─────▼──────┐  ┌────▼─────────┐
│显式状态机│   │ 模型网关     │  │ 工具运行时     │
│ 状态机  │   │ 路由/降级/成本│  │ 工具注册 + 治理│
└───┬────┘   └─────┬──────┘  └────┬─────────┘
    │              │              │
┌───▼──────────────▼──────────────▼───────────┐
│ Postgres(+pgvector) / Redis / 事件表          │
│ CMDB · 工单系统 · 知识库（可对接或模拟）        │
└──────────────────────────────────────────────┘
```

详细设计见 [docs/01-architecture.md](docs/01-architecture.md)。

## 快速开始

### 方式 A：整栈容器（第一次跑推荐）

```bash
cp .env.example .env
docker compose --profile full up -d --build
# 打开 http://127.0.0.1:8080
```

首次启动会执行迁移并灌演示数据（50 篇知识库 / 200 资产 / 500 工单），
无需模型 key：默认 `ONCALL_MOCK_MODE=true`，规则引擎 + 确定性哈希检索也能跑完三条剧本。
健康检查 `curl http://127.0.0.1:8000/api/health`；停止用
`docker compose --profile full down`（清数据加 `-v`）。

> 生产/客户环境必须改 `ONCALL_SESSION_SECRET`、设 `ONCALL_ENV=prod` 与
> `ONCALL_SEED_DEMO=false`，详见 [docs/09-deploy-private.md](docs/09-deploy-private.md)。

### 方式 B：本地开发

##### 0. 前置

- Docker Desktop（含 Compose）
- Python 3.12 + [uv](https://docs.astral.sh/uv/)
- Node.js 20+ + pnpm

#### 1. 起中间件```bash
cp .env.example .env
docker compose up -d          # postgres:16 + pgvector, redis:7
```

#### 2. 起后端

```bash
cd server
uv sync --extra rag        # rag = pypdf + python-docx；不装则只能上传 MD/TXT
uv run alembic upgrade head
uv run python -m app.seed.generate --db   # 50 篇知识库 / 200 资产 / 500 工单
uv run uvicorn app.main:app --reload --port 8000
# 打开 http://127.0.0.1:8000/docs
```

> `seed --db` 需要 Postgres 已启动（第 1 步）且迁移已执行；只想看生成的文件可省略 `--db`。
> 默认 embedding 是确定性哈希（无模型依赖）；接 bge-m3 见 `.env.example` 的 `ONCALL_EMBEDDING_*`。

#### 3. 签发本地 token

v1 不接 SSO，除 `/api/health` 与 OpenAPI 文档外，业务接口都要求 Bearer token（见 [docs/11](docs/11-dev-setup.md) §2.1）。仍在 `server/` 目录执行：

```bash
uv run python -m app.cli token --user u_102 --roles employee
# 复制输出，粘到前端右上角「设置 Token」

# 管理知识库时需要 admin 角色
uv run python -m app.cli token --user admin_1 --roles admin

# 审批写操作需要 approver 角色（不能用发起人自己的 token 自批）
uv run python -m app.cli token --user u_900 --roles approver
```

> 演示审批：用员工 token 发「帮我开一张报修工单」→ 页面出现审批卡 →
> 换 approver token 在 `POST /api/approvals/{id}/resolve` 提交批准（或直接调接口）。
> 前端审批卡按钮走当前 token，所以审批人要用 approver token 登录。

#### 4. 起前端

```bash
cd web
pnpm install
pnpm dev
# 打开 http://127.0.0.1:5173
```

前端已配置 `/api` 代理到 `http://127.0.0.1:8000`。

> `/api/chat/stream` 已由真实运行时驱动：8 节点状态机 → 混合检索（pgvector + tsvector）→
> `query_cmdb`（走治理层）→ 带引用的回答。写操作会挂起成审批卡，批准后从快照恢复执行
> 并真正落工单。三条剧本：打印机离线 / 申请 VPN 权限（含审批）/ VPN 知识问答。

## 目录

```
oncall/
├─ docs/          # 设计文档（先读 00-index.md）
├─ server/        # FastAPI + LangGraph
└─ web/           # React 19 + Vite + Tailwind CSS
```

## 文档

| 文档 | 内容 |
|---|---|
| [00-index](docs/00-index.md) | 文档索引与阅读顺序 |
| [01-architecture](docs/01-architecture.md) | 系统架构、模块职责、核心时序 |
| [02-data-model](docs/02-data-model.md) | 数据表设计、事件模型、索引 |
| [03-api-contract](docs/03-api-contract.md) | REST 接口 + SSE 事件协议 |
| [04-agent-design](docs/04-agent-design.md) | 8 节点状态机、规则优先策略 |
| [05-rag-design](docs/05-rag-design.md) | 解析、切分、混合检索、引用 |
| [06-tool-governance](docs/06-tool-governance.md) | 工具协议、白名单、权限、超时、审批 |
| [07-frontend-design](docs/07-frontend-design.md) | 路由、状态机、组件、交互 |
| [08-eval-metrics](docs/08-eval-metrics.md) | 评测集与指标口径 |
| [09-deploy-private](docs/09-deploy-private.md) | 私有化、离线镜像、信创 |
| [10-roadmap-6weeks](docs/10-roadmap-6weeks.md) | 30 天逐日计划与验收 |
| [11-dev-setup](docs/11-dev-setup.md) | 环境搭建与排错 |

> 用 AI 编码助手改这个仓库时，先让它读 [AGENTS.md](AGENTS.md)——那是约束索引，正文在 [docs/agents/](docs/agents/)（硬规则、recipe、反模式），不是背景介绍。

## 状态

| 模块 | 状态 | 验证方式 |
|---|---|---|
| 文档（12 篇 + 184 篇 ADR + 评测基线） | ✅ 完成 | — |
| 前端骨架（状态机 / SSE 客户端 / 页面 / 审批卡 / 运行回放 / 成本页） | ✅ 可用 | `tsc --noEmit`、`oxlint 0`、`oxfmt --check` 通过；`vitest` 43 files / 218 tests；`pnpm build` 成功（2961 modules） |
| 后端骨架（事件契约 / SSE / 健康检查） | ✅ 可运行 | 默认 `pytest` **576 passed + 44 skipped**；设 `ONCALL_TEST_DATABASE_URL`（指向一个可清空的库）后 **617 passed + 3 skipped**（2026-12-29 重跑确认），再加 `ONCALL_TEST_REDIS_URL` 为 **620 passed**（同次重跑）（含并发 seq、pgvector 检索、可见性矩阵、会话历史隔离、审批并发与事务回滚、孤儿回收并发、保留清理契约与审批快照、引用快照与内容回收、个人预算与账本快照、工单自助查询、工单详情、会话列表/标题搜索/分页/重命名/移除/恢复/置顶、资产查询接表、运行过程回放与载荷上限、批量会话详情、工具配置变更历史、历史引用回填、已移除会话分页与搜索、已移除会话批量恢复、批量恢复逐条结果、会话恢复审计、会话恢复审计分页、恢复审计按 session 反查、恢复审计 CSV 导出、恢复审计列表总数、恢复审计统计、恢复审计统计按过滤、恢复审计按日期范围、审批积压与等待统计、审批统计分组、审批列表分页、已办审批按决议时间排序、已办审批筛选、审批列表导出 CSV、审批列表首屏总数、审批统计按小时分布、审批统计聚合导出、恢复审计统计导出、会话批量移除、会话置顶上限、置顶容量提示、置顶审计与分页、置顶审计日期过滤、置顶审计保留清理、置顶审计 CSV 导出、置顶审计统计、置顶审计统计跟随过滤、置顶审计统计 CSV 导出、置顶审计首屏总数、记住审计过滤与统计窗口、CSV 导出下载审计、计量一致性） |
| 本地 JWT（W1 D2） | ✅ 已完成 | `tests/test_auth.py` 20 条：签发/验签、过期、alg=none、401 JSON、OpenAPI Bearer、run 归属隔离 |
| 事件落库 + 断线续传（D4） | ✅ 已完成 | `alembic upgrade head` + `alembic check` 无漂移；`tests/test_store_contract.py`（内存 + Postgres 契约）、`tests/test_chat_stream.py`（落库、幂等回放、503 语义） |
| 最小 Agent 运行时（W1 D5） | ✅ 已完成 | `tests/test_agent_runtime.py` 9 条：工具真实执行、检索引用、写操作挂起审批、工具失败降级、步数/时长上限 |
| RAG 全链路（W2 D6–D10） | ✅ 已完成 | 50 篇 seed 知识库（含过期版本/冲突/噪声）；解析→切分→pgvector+tsvector→RRF→阈值→引用；`tests/test_rag_parse.py`、`test_rag_retrieve.py`、`test_rag_pg.py`、`test_kb_api.py`；评测基线 [docs/eval/baseline-v1](docs/eval/baseline-v1.md)（50 条，recall@5 100%、cite_acc 97.1%） |
| 工具治理五道闸门 + 超时重试 | ✅ 已实现 | `tests/test_tools_guard.py` 22 条：权限/保留字段/入参白名单/enum/超时重试/身份注入/伪造身份/工单只查本人 |
| 8 节点图 + 审批闭环（W3 D11–D15） | ✅ 已完成 | `tests/test_agent_graph.py`、`test_approvals.py`（审批/越权/幂等/超时/503）、`test_approvals_pg.py`（含并发与授权隔离）、`test_playbooks.py`、`test_classify_eval.py`（50 条意图分类，规则路径 50/50，样本内）；审批通过后工单真正落库 |
| 模型网关 + 成本看板 + 回放（W4 D16–D20） | ✅ 已完成 | `gateway/` 规则路由 / OpenAI 兼容 + Ollama / failover；`model_calls` 与 `runs` 同事务计量；`tests/test_gateway.py`、`test_agent_llm.py`、`test_metrics_pg.py`；前端 `/runs`、`/runs/:id`、`/console/cost` |
| 管理后台（W5 D21–D24） | ✅ 已完成 | 知识库上传/切片/重建索引；工具启用/试调用；角色矩阵；审批中心；`tool_settings`（迁移 0007）与 `tools/policy.py`；`tests/test_admin_tools.py`、`test_tools_policy_pg.py` |
| 私有化交付（W6 D26–D28） | ✅ 已完成 | 50 条 RAG 评测 + 50 条意图分类评测与归因报告；api/web Dockerfile + compose `full` profile + 离线 compose；SSE 压测脚本；三条剧本 demo 脚本；D29 文档收尾中 |
| 孤儿 run 回收（W6 后加固） | ✅ 已完成 | 进程崩溃后停在 `running` 的 run，超过 `ONCALL_STALE_RUN_MIN`（默认 10 分钟）无事件即追加 `run.failed(RUN_INTERRUPTED)`；后台任务 + `make reap`；`tests/test_recovery.py`、`test_recovery_pg.py`（并发只写一条）；[ADR-0017](docs/decisions/0017-stale-run-recovery.md) |
| 引用跳全文（W5 D24 收尾） | ✅ 已完成 | 引用角标打开全文：`GET /kb/documents/{id}/preview` 登录即可（与检索同一可见性），`chunk_id` 优先/`ord` 兜底定位并高亮；`tests/test_rag_preview.py`、`test_kb_preview.py`（员工可读/404/401）；[ADR-0018](docs/decisions/0018-citation-fulltext-preview.md) |
| 文档级可见性（W6 后补） | ✅ 已完成 | `visibility=public / roles` + `allowed_roles`（迁移 0008）；召回 SQL 在 `LIMIT` 前过滤、预览同一规则、不可见 404；上传带范围、`PATCH .../access` 只改范围（`chunk_id` 不变）；`tests/test_rag_acl.py`、`test_rag_pg.py`（4×6 可见性矩阵）、`test_kb_api.py`、`test_kb_preview.py`；[ADR-0019](docs/decisions/0019-document-level-access.md) |
| 多轮上下文（W6 后补） | ✅ 已完成 | `RunStore.recent_turns` 按「用户 + `session_id`」取最近 3 轮（迁移 0009 索引），3 轮 / 1200 字预算；追问拼进 `context_query`，引用仍只来自本轮检索；「清空对话」换新 `session_id`；`tests/test_history.py`、`test_agent_runtime.py`、`test_store_contract.py`、`test_chat_stream.py`（同会话追问引用 VPN / 换会话拒答）；[ADR-0020](docs/decisions/0020-multi-turn-context.md) |
| 数据保留清理（W6 后补） | ✅ 已完成 | 终态 run 超过 `ONCALL_EVENT_RETENTION_DAYS`（默认 180 天）后按 run 整场删除事件并写 `events_pruned_at`（迁移 0010）；`model_calls` 按 `ONCALL_MODEL_CALL_RETENTION_DAYS` 删明细、`runs` 汇总保留；后台每 6 小时、单轮最多 10 批（事件与计量各 200 行/批）+ `make prune` / `prune --dry-run`；回放页标明事件已清理并从 `run.output` 兜底展示最终回答；`tests/test_retention.py`、`test_store_contract.py`（`_exercise_prune`）、`test_runs_api.py`、`test_metrics_pg.py`；[ADR-0021](docs/decisions/0021-data-retention.md) |
| 回答内容回收（W6 后补） | ✅ 已完成 | 回答引用快照落 `runs.cited_document_ids`（迁移 0011，含存量回填）；读详情/事件/幂等重放/多轮历史时按**当前**可见性校验，任一篇不可见就整场回收（fail-closed，`admin` 除外，恢复范围自动恢复）；`tests/test_runs_content.py`、`test_runs_api.py`、`test_chat_stream.py`、`test_rag_acl.py`、`test_rag_pg.py`、`test_store_contract.py`；[ADR-0022](docs/decisions/0022-run-content-visibility.md) |
| run 正文按时间保留（W6 后补） | ✅ 已完成 | 终态 run 超过 `ONCALL_RUN_CONTENT_RETENTION_DAYS`（默认 180 天）后清空 `runs.input/output` 并写 `content_pruned_at`（迁移 0012），只留状态/计量/失败归因/引用快照；强制正文保留期 ≥ 事件保留期（事件里是同一段正文）；详情返回空正文 + 标记、幂等重放 `410 CONTENT_EXPIRED`、多轮历史自然剔除；`tests/test_retention.py`、`test_store_contract.py`（`_exercise_prune_contents`）、`test_runs_api.py`、`test_chat_stream.py`、`test_runs_content.py`、`test_config.py`；[ADR-0023](docs/decisions/0023-run-content-retention.md) |
| 多轮评测（W6 后补） | ✅ 已完成 | `make eval-multiturn`：`app/eval/multiturn.py` + 17 条用例（12 指代 + 4 话题切换 + 1 诊断），只判最后一轮；指代轮要求引用命中标注文档且**空会话隔离对照**成立，切换轮要求命中新话题且不含上一轮话题、单独提问必须也能命中；门槛 `coref_acc` / `shift_acc` 各 ≥ 85%，诊断项不计入；评测顺带修好连续追问丢话题锚点（按时间累积最近 3 轮问题）与「那 + 新话题」被稀释（追问原句优先，ADR-0025）；`tests/test_multiturn_eval.py`、`test_history.py`、`test_rag_retrieve.py`；[ADR-0024](docs/decisions/0024-multiturn-eval.md)、[ADR-0025](docs/decisions/0025-followup-original-first.md) |
| 个人日预算（W6 后补） | ✅ 已完成 | `user_budgets` 表（迁移 0013）+ `GET/PUT/DELETE /admin/budgets`；网关在模型调用前先扣全局、再扣个人，个人不足时把全局预扣还回去再 `run.failed(BUDGET_EXCEEDED)`（不花钱、不占全局额度）；`ONCALL_USER_DAILY_BUDGET_CNY` 默认 0 = 不限，覆盖 2s 缓存、改完不重启；成本页新增「个人日预算」卡片；`tests/test_budgets.py`、`test_budgets_pg.py`；[ADR-0026](docs/decisions/0026-user-daily-budget.md) |
| 审批快照保留（W6 后补） | ✅ 已完成 | 已决议审批的 `state` 按 `ONCALL_RUN_CONTENT_RETENTION_DAYS`（默认 180 天）清空为 `{}`，挂起的不清；参数/理由/决议人保留，无迁移、幂等；`approval_grants` 过期即删；清理任务与 `prune --dry-run` 输出 `approval_snapshots` / `approval_grants`；`tests/test_retention.py`、`test_approvals_pg.py`；[ADR-0027](docs/decisions/0027-approval-snapshot-retention.md) |
| 预算可观测性（W6 后补） | ✅ 已完成 | 全局与个人账本加只读快照；预扣时间戳写进同一个 reservations hash（旧副本无 ts → 年龄未知、不报 stale），用户用当日集合枚举；`GET /admin/budgets/usage` 返回已用、未结算笔数/金额与 300 秒判据下的卡住笔数，账本故障 503 不降级；成本页合并配置与账本（未知花费显示「—」）；`tests/test_budget_usage.py`；[ADR-0028](docs/decisions/0028-budget-observability.md) |
| 工单自助查询与详情（W6 后补） | ✅ 已完成 | `query_tickets` 注册为只读工具（2000ms、身份注入、只查 `requester=当前用户`，创建时间倒序取最近 N 条）；「我的工单/工单进度/修好了吗」等状态问法保持 `knowledge`（不再被「报修」误判成写操作），规则计划选中该工具，`finalize` 以工单表作答、不拼知识库引用；按 [ADR-0038](docs/decisions/0038-ticket-detail.md) 支持可选 `ticket_id`：按 `requester` 过滤的单条详情（描述/处理人/解决时间），查不到返回 null、不泄露存在性；`tests/test_tickets.py`、`test_tools_guard.py`、`test_agent_graph.py`；[ADR-0029](docs/decisions/0029-ticket-self-service-query.md) |
| 审批积压与等待统计（W6 后补） | ✅ 已完成 | `GET /approvals/stats?days=7`（1–90，仅审批人）：待审数/最久已等 + 窗口内 `approved`/`rejected` 的已决议数、平均/最长等待；统计前先 `expire_due()`，过期不计入人工等待，负数归零；内存一次遍历、Postgres 两条聚合，不拉全表；审批中心顶部四张卡与 7/30/90 天窗口，响应另带 UTC 日稀疏 `daily`（ADR-0050）供按日趋势卡；可选 `group_by=tool|approver` 分组（前 20 组，[ADR-0051](docs/decisions/0051-approval-stats-groups.md)）；决议后刷新；无迁移、不返回逐条审批人；`tests/test_approval_stats.py`、`test_approvals_pg.py`；[ADR-0048](docs/decisions/0048-approval-stats.md) |
| 审批列表游标分页（W6 后补） | ✅ 已完成 | `GET /approvals` 增加 `cursor`：按 `(expires_at, created_at, approval_id)` keyset 升序，`limit` 仍 1–200 默认 50；取满才给 `next_cursor`，非法游标 400 `INVALID_CURSOR`；游标只配合同一 `status`，翻页期间决议可能重复/跳过、刷新即回第一页；前端审批表底部「加载更多」，切状态/刷新带请求 token；无迁移、无新索引；`tests/test_approvals.py`、`test_approvals_pg.py`；[ADR-0052](docs/decisions/0052-approval-list-pagination.md) |
| 已办审批按决议时间排序（W6 后补） | ✅ 已完成 | `GET /approvals` 的 `approved`/`rejected`/`expired` 改按 `(resolved_at, id)` 倒序，最近决议在前；`pending` 仍按 `(expires_at, created_at, id)` 升序。游标形状随状态（待办 `{e,c,i}`、已办 `{s,r,i}`），按 `status` 解码，混用 400；迁移 0018 新增部分索引 `idx_approvals_resolved`；前端已办表头「决议时间」；不做筛选/总数/导出；`tests/test_approvals.py`、`test_approvals_pg.py`；[ADR-0053](docs/decisions/0053-resolved-approval-order.md) |
| 已办审批筛选（W6 后补） | ✅ 已完成 | `GET /approvals` 的已办支持 `tool`、`resolved_by`、`resolved_from`、`resolved_to`；UTC 自然日半开区间，起止倒置 422；带筛选的已办游标加 `f` 指纹，换筛选复用旧游标 400 `INVALID_CURSOR`；无迁移、无新索引；前端已办筛选卡，应用/清除后重置列表；`tests/test_approvals.py`、`test_approvals_pg.py`、`web/src/api/approvals.test.ts`；[ADR-0054](docs/decisions/0054-approval-list-filters.md) |
| 批量恢复逐条结果（W6 后补） | ✅ 已完成 | `POST /sessions/hidden/restore` 保留 `restored`/`requested`，新增 `items: [{session_id, restored}]`，顺序与去重后的请求一致；`restored: false` 合并不存在/属于别人/本来没移除，不泄露存在性；`RunStore.unhide_sessions` 返回恢复 id 集合，前端折叠区显示部分成功提示；无迁移；`tests/test_sessions_api.py`、`test_store_contract.py`；[ADR-0055](docs/decisions/0055-hidden-restore-results.md) |
| 审批列表导出 CSV（W6 后补） | ✅ 已完成 | `GET /approvals/export` 按状态与已办筛选（工具/审批人/决议日期）导出；最多 5000 条，`X-Export-Count`/`X-Export-Truncated` 告知截断；不导出 `args`，UTF-8 BOM + CRLF，`= + - @` 等开头前置单引号防公式注入；前端带 Bearer `fetch` 下载 Blob 并提示行数；无迁移；`tests/test_approvals.py`；[ADR-0056](docs/decisions/0056-approval-export-csv.md) |
| 审批列表首屏总数（W6 后补） | ✅ 已完成 | `GET /approvals` 第一页返回 `total`（同 status、已办筛选与身份范围），后续页为 `null`；服务端 `ApprovalStore.count`，列表后 `count_for(expire=False)` 避免重复收敛；首屏多一次 COUNT，无迁移/新索引；前端顶部「共 N 条」，加载更多显示已显示条数；`tests/test_approvals.py`、`test_approvals_pg.py`；[ADR-0057](docs/decisions/0057-approval-list-total.md) |
| 审批统计按小时分布（W6 后补） | ✅ 已完成 | `GET /approvals/stats` 响应新增 `hourly`：窗口内按 UTC 小时（0–23）的稀疏分布，含单数与平均等待；与 `daily` 同口径，只统计 approved/rejected；PG 用 `date_part('hour', timezone('UTC', resolved_at))`；前端新增「按小时分布」卡；无迁移、无新索引；`tests/test_approval_stats.py`、`test_approvals_pg.py`；[ADR-0058](docs/decisions/0058-approval-hourly-distribution.md) |
| 已移除会话恢复审计（W6 后补） | ✅ 已完成 | 新增 `session_restore_audits`（迁移 0019）：一次恢复一行，`session_ids` 只存真正恢复的 id，`requested_count` 为去重后的请求数，CHECK 保证计数与数组一致；删除 `hidden_sessions` 与插入审计同事务，无恢复不写；`GET /admin/session-restores` 管理员只读、按用户过滤、`limit` 1–200；独立 365 天保留，接入 `RetentionSweeper`/`prune`；管理页见 ADR-0063；`tests/test_store_contract.py`、`test_retention.py`、`test_admin_sessions.py`；[ADR-0059](docs/decisions/0059-session-restore-audit.md) |
| 会话恢复审计分页（W6 后补） | ✅ 已完成 | `GET /admin/session-restores` 增加 `cursor`：按 `(restored_at, id)` 倒序 keyset，响应 `next_cursor`；游标 base64url `{t,i,u}` 并绑定 `user_id`，切换过滤或非法游标 400 `INVALID_CURSOR`；取满才给 `next_cursor`；未取满时为 `null`（已到最后一页）；无迁移、无新索引；总数见 ADR-0064，页面见 ADR-0063，导出见 ADR-0062；`tests/test_admin_sessions.py`、`test_store_contract.py`；[ADR-0060](docs/decisions/0060-session-restore-audit-pagination.md) |
| 恢复审计按 session 反查（W6 后补） | ✅ 已完成 | `GET /admin/session-restores` 增加 `session_id`（1–64），PG `session_ids @>`、内存数组包含；迁移 `0020` 加 `jsonb_path_ops` GIN；带 `session_id` 过滤时游标增加 `s` 并绑定该过滤（无过滤仍是 `{t,i,u}`），换过滤 400；旧 `{t,i,u}` 只兼容无 session 过滤；总数见 ADR-0064，页面见 ADR-0063；`tests/test_admin_sessions.py`、`test_store_contract.py`；[ADR-0061](docs/decisions/0061-session-restore-audit-session-filter.md) |
| 恢复审计 CSV 导出（W6 后补） | ✅ 已完成 | `GET /admin/session-restores/export` 按 `user_id`/`session_id` 过滤，同步导出最多 5000 条；`X-Export-Count`/`X-Export-Truncated` 告知截断；CSV 六列，`session_ids` 为 JSON 数组，不含正文；BOM/CRLF/ISO UTC/公式注入防护；抽出 `app/core/csv.py` 与审批导出共用；无迁移；`tests/test_admin_sessions.py`；[ADR-0062](docs/decisions/0062-session-restore-audit-export.md) |
| 恢复审计管理页（W6 后补） | ✅ 已完成 | 管理后台新增 `/console/audits`：复用审计列表/导出接口，按用户/会话精确过滤、20 条/页「加载更多」、导出当前过滤结果；只读、首屏总数见 ADR-0064、无后端/迁移；非管理员请求返回 403；`web/src/api/sessionAudits.test.ts`；[ADR-0063](docs/decisions/0063-session-restore-audit-console.md) |
| 恢复审计列表总数（W6 后补） | ✅ 已完成 | `GET /admin/session-restores` 第一页附 `total`（同 `user_id`/`session_id` 过滤，后续页 `null`）；`RunStore.count_session_restore_audits` 内存/PG 同口径；计数失败 503，不用 0 冒充；无迁移；管理页首屏「共 N 条」+ 已加载条数；无页码/跳页；`tests/test_admin_sessions.py`、`test_store_contract.py`；[ADR-0064](docs/decisions/0064-session-restore-audit-total.md) |
| 会话恢复审计统计（W6 后补） | ✅ 已完成 | `GET /admin/session-restores/stats?days=` 返回窗口内恢复操作数、去重用户数、恢复会话总数与 UTC 稀疏日趋势；`days` 1–365 默认 30；默认全局，可按 `user_id`/`session_id` 过滤（ADR-0066）；无迁移、复用时间索引；管理页新增近 7/30/90 天统计卡并跟随已应用过滤；`tests/test_admin_sessions.py`、`test_store_contract.py`；[ADR-0065](docs/decisions/0065-session-restore-audit-stats.md)、[ADR-0066](docs/decisions/0066-session-restore-audit-stats-filters.md) |
| 恢复审计统计按过滤（W6 后补） | ✅ 已完成 | `GET /admin/session-restores/stats` 增加可选 `user_id`/`session_id`（1–64），汇总与 `daily` 同列表口径，`users` 为过滤后去重；无过滤保持全局；无迁移；前端统计卡跟随下方已应用过滤，无过滤显示「全部用户」；`tests/test_admin_sessions.py`、`test_store_contract.py`、`web/src/api/sessionAudits.test.ts`；[ADR-0066](docs/decisions/0066-session-restore-audit-stats-filters.md) |
| 恢复审计按日期范围（W6 后补） | ✅ 已完成 | 列表/导出/统计共用 `restored_from`/`restored_to`（UTC 自然日闭区间，两端同时提供，最多 365 天，越界 422 `INVALID_RANGE`）；统计 `days` 与日期范围二选一，返回闭区间天数；列表游标按需加 `d` 并绑定范围，旧形状兼容；无迁移、复用时间索引；管理页日期输入与统计跟随已应用过滤；`tests/test_admin_sessions.py`、`test_store_contract.py`、`web/src/api/sessionAudits.test.ts`；[ADR-0067](docs/decisions/0067-session-restore-audit-date-range.md) |
| 审批统计聚合导出 CSV（W6 后补） | ✅ 已完成 | `GET /approvals/stats/export?days=&group_by=` 输出长表（`section,key,day,hour,count,avg_wait_ms,max_wait_ms,value`），含 `meta`/`summary`/`daily`/`hour`/`group`；与统计接口同窗口、同分组、仅审批人；分组最多 20 组，截断在内容与响应头显式告知；复用 `csv_document`（BOM/CRLF/公式防护）；无迁移；审批页「导出统计」跟随当前 7/30/90 天窗口与分组；`tests/test_approval_stats.py`、`web/src/api/approvals.test.ts`；[ADR-0068](docs/decisions/0068-approval-stats-export.md) |
| 会话置顶（W6 后补） | ✅ 已完成 | 旁挂 `pinned_sessions`（迁移 0021，`(user_id, session_id)` 主键、无外键/额外索引）：`POST/DELETE /sessions/{id}/pin` 204 幂等，别人/不存在/已移除 404；`GET /sessions` 先置顶、组内按 `(updated_at, session_id)` 倒序，搜索同样适用；游标 `{t,s,p}`，旧 `{t,s}` 缺 `p` 按 false；隐藏会话同事务清置顶并记 `was_pinned`，恢复时按容量尽力恢复（ADR-0108）；前端行内 Pin 按钮，旧后端无 `pinned` 字段时隐藏；`tests/test_sessions_api.py`、`test_store_contract.py`、`web/src/api/sessions.test.ts`；[ADR-0069](docs/decisions/0069-session-pin.md) |
| 恢复审计统计导出（W6 后补） | ✅ 已完成 | `GET /admin/session-restores/stats/export` 与 `/stats` 同窗口/同过滤，同步导出 `section,key,day,value` 长表（`meta`/`summary`/`daily`）；`X-Export-Days/Restores/Users/Sessions` 告知口径；复用 `csv_document`（BOM/CRLF/公式防护）；无迁移；管理页统计卡「导出统计」跟随当前窗口/过滤；`tests/test_admin_sessions.py`、`web/src/api/sessionAudits.test.ts`；[ADR-0070](docs/decisions/0070-session-restore-audit-stats-export.md) |
| 审计日期范围快捷预设（W6 后补） | ✅ 已完成 | 审计页筛选卡新增「快捷日期」：近 7/30/90 天（含今天）、本月（月初至今天）、上月（完整上一 UTC 月，处理闰年）；点击即按 UTC 自然日闭区间应用，保留用户/会话草稿过滤；纯前端纯函数（`now` 可注入）+ 单测，不改后端/契约、无迁移；`tests/auditDatePresets.test.ts`；[ADR-0071](docs/decisions/0071-audit-date-presets.md) |
| 会话批量移除（W6 后补） | ✅ 已完成 | `POST /sessions/hide` 接收 1–50 个会话 id，去重保序、逐条返回 `hidden`；只处理本人会话，不存在/别人的 `hidden:false`（不区分），重复移除幂等；同事务写 `hidden_sessions` 并清置顶；无迁移/审计；前端会话列表「管理」模式勾选当前已加载页，全选仅当前已加载页，二次确认后一次请求；`tests/test_sessions_api.py`、`test_store_contract.py`、`web/src/api/sessions.test.ts`；[ADR-0072](docs/decisions/0072-session-batch-hide.md) |
| 会话置顶数量上限（W6 后补） | ✅ 已完成 | 默认每用户最多 50 个置顶；已置顶幂等，新增第 51 个返回 `409 PIN_LIMIT_REACHED`；内存/Postgres 同口径计数；PG 按用户串行化置顶检查，并发也不会突破上限，既有超限数据不回溯；无迁移；前端沿用置顶按钮与错误提示；[ADR-0073](docs/decisions/0073-session-pin-limit.md) |
| 置顶容量提示（W6 后补） | ✅ 已完成 | `GET /sessions` 每页返回 `pinned_count`/`pin_limit`，计数覆盖当前用户全部置顶、不受搜索/游标影响；前端达到 `pin_limit` 时禁用未置顶行的置顶按钮并提示，已置顶行仍可取消；旧后端无字段时回退 409；无迁移；[ADR-0074](docs/decisions/0074-session-pin-capacity.md) |
| 置顶上限可配置（W6 后补） | ✅ 已完成 | `ONCALL_SESSION_PIN_LIMIT`（默认 50）经 `build_store` 传给内存/Postgres；列表返回 store 的实际 `pin_limit`，409 用实际上限；配置 <1 启动即拒绝；改后重启生效；无迁移；`test_config.py`、`test_sessions_api.py`、`test_store_contract.py`；[ADR-0093](docs/decisions/0093-session-pin-limit-config.md) |
| CSV 导出下载审计（W6 后补） | ✅ 已完成 | 迁移 `0023` 新增 `export_audits`；审批列表/统计、恢复审计列表/统计、置顶审计列表/统计 6 个业务端点成功生成 CSV 后记录操作人/资源/过滤条件/行数/是否截断；导出审计列表自身也可导出 CSV 并记录（ADR-0096）；审计写入失败导出 503（fail closed），不返回无法留痕的文件；管理员 `GET /admin/export-audits` 按用户/资源/UTC 日期过滤、keyset 翻页、首屏 total；无编辑/删除/下载文件回放，保留 365 天（ADR-0095）；`tests/test_export_audits.py`、`test_store_contract.py`、`web/src/api/exportAudits.test.ts`；[ADR-0094](docs/decisions/0094-export-download-audit.md) |
| 导出审计保留清理（W6 后补） | ✅ 已完成 | `ONCALL_EXPORT_AUDIT_RETENTION_DAYS`（默认 365 天）独立于事件/正文/恢复/置顶审计；`RetentionSweeper` 按 `created_at` 分批删除，`RetentionResult`/`prune` CLI/日志增加计数，dry-run 只计数；无迁移（仍 0023）；`tests/test_retention.py`、`test_config.py`、`test_store_contract.py`；[ADR-0095](docs/decisions/0095-export-audit-retention.md) |
| 导出审计列表 CSV（W6 后补） | ✅ 已完成 | 新增第 7 种资源 `export_audits`；`GET /admin/export-audits/export` 与列表同过滤、最多 5000 行，CSV 列为时间/操作人/资源/行数/截断/过滤条件/内容哈希；导出自身也写一条审计，写失败 503；迁移 `0024` 只扩展 CHECK；[ADR-0096](docs/decisions/0096-export-audit-list-export.md) |
| 导出审计日期快捷预设（W6 后补） | ✅ 已完成 | 导出审计页复用 ADR-0071 的五个 UTC 日期预设，点击即按当前草稿（用户/资源/日期）提交；高亮只由已应用过滤反推，手填日期未筛选不提前高亮；记住上次预设（ADR-0118）、无后端/迁移；筛选卡抽到 `ExportAuditFilterBar`，页面回到 300 行内；`web/src/features/console/exportAuditDraft.ts`、`ExportAuditFilterBar.tsx`；[ADR-0107](docs/decisions/0107-export-audit-date-presets.md) |
| 恢复已移除会话时恢复置顶（W6 后补） | ✅ 已完成 | `hidden_sessions.was_pinned` 记录移除时是否置顶（迁移 `0027`）；恢复在用户 advisory lock 内先删隐藏行并 `RETURNING was_pinned`，再按请求顺序、当前 `pin_limit` 容量尽力恢复；容量不足仍恢复但不置顶；恢复触发的置顶不写显式置顶审计；旧隐藏行默认 `false`，升级后不自动置顶；`tests/test_store_contract.py`、`test_sessions_api.py`；[ADR-0108](docs/decisions/0108-hidden-restore-pin.md) |
| 恢复审计记录恢复置顶数（W6 后补） | ✅ 已完成 | `session_restore_audits.repinned_count`（迁移 `0028`）记录恢复时实际恢复的置顶数（`0..restored_count`）；列表 JSON/CSV 与审计页展示，旧行 0；不新增端点、不改保留期；[ADR-0109](docs/decisions/0109-restore-repinned-count.md) |
| 恢复审计统计的恢复置顶汇总（W6 后补） | ✅ 已完成 | `GET /admin/session-restores/stats` 增加窗口内 `repinned` 总和，CSV `summary` 与 `X-Export-Repinned` 同步；审计页统计卡增加「恢复置顶」；无迁移，旧行按 0；[ADR-0110](docs/decisions/0110-restore-audit-repinned-stats.md) |
| 恢复审计统计未恢复置顶提示（ADR-0111） | ✅ 已完成 | 恢复审计统计卡按 `max(0, sessions - repinned)` 显示「其中 N 个恢复会话未恢复置顶（原本未置顶或容量不足）」；仅前端派生、无 API/迁移；`restoreAuditStats.test.ts` 3 用例；[ADR-0111](docs/decisions/0111-restore-audit-unrestored-hint.md) |
| 工具配置变更历史回滚（ADR-0112） | ✅ 已完成 | `POST /admin/tools/{name}/history/{change_id}/rollback` 读取该条 `before` 快照写回：`before=null` 删除覆盖，代码禁用工具不能回滚开启；有变化才追加一条 `source="rollback"` 新历史（ADR-0114），不改旧记录；前端历史行「回滚」先打开差异预览确认框（ADR-0113）后执行，并刷新列表/历史；无迁移；[ADR-0112](docs/decisions/0112-tool-setting-rollback.md) |
| 回滚前差异预览（ADR-0113） | ✅ 已完成 | 历史行「回滚」打开确认 Dialog，展示记录时配置、回滚目标与「实际 before 可能不同」；取消不写，确认后执行；纯前端，无迁移；[ADR-0113](docs/decisions/0113-rollback-preview.md) |
| 回滚来源独立（ADR-0114） | ✅ 已完成 | 回滚追加 `source="rollback"`；普通 PATCH 仍 `tool`、矩阵仍 `matrix`；历史/导出 `source` 枚举扩为 3 种；旧回滚记录保持 `tool`，不回填；无迁移；[ADR-0114](docs/decisions/0114-tool-rollback-source.md) |
| 审批统计自动刷新（ADR-0115） | ✅ 已完成 | 审批统计在页面可见时默认每 30 秒自动刷新（可配 15/30/60 秒，ADR-0123），重新可见立即补拉；显示「更新于 HH:mm:ss」与手动「刷新」；自动刷新失败保留上一份统计，手动失败才清空；无后端/迁移；[ADR-0115](docs/decisions/0115-approval-stats-auto-refresh.md) |
| 审批统计自动刷新开关与失败提示（ADR-0116） | ✅ 已完成 | 统计区增加「自动刷新：开/关」，关闭时移除定时器与可见性监听，重开立即补拉；自动刷新失败显示提示并保留旧统计，手动失败才清空；开关按浏览器记住（ADR-0122）；无后端/迁移；[ADR-0116](docs/decisions/0116-approval-stats-auto-refresh-toggle.md) |
| 回滚预览读取执行瞬间当前配置（ADR-0117） | ✅ 已完成 | 新增只读 `GET /admin/tools/{name}/history/{change_id}/preview`，返回当前覆盖、回滚目标、是否变化、是否可回滚与原因；Dialog 打开即读，读取中/失败/相同/不可回滚时禁用确认；执行仍重新读取；无迁移；[ADR-0117](docs/decisions/0117-rollback-current-preview.md) |
| 置顶/导出审计页记住日期预设（ADR-0118） | ✅ 已完成 | 两页各自使用独立 `localStorage` key（`oncall.pin-audit-date-preset.v1`、`oncall.export-audit-date-preset.v1`），打开即应用上次预设；只存预设 ID，手填非预设窗口/清除删除；三页互不覆盖，切换账号时统一清理；无后端/迁移；[ADR-0118](docs/decisions/0118-audit-preset-memory.md) |
| 置顶/导出审计页记住非日期过滤（ADR-0119） | ✅ 已完成 | 两页各用独立 `localStorage` key（`oncall.pin-audit-filters.v1`、`oncall.export-audit-filters.v1`）；置顶页记住用户/会话/动作，导出页记住用户/资源；不存日期，日期仍由 ADR-0118 管理；trim/长度/枚举校验，损坏数据忽略；打开即合并预设与过滤，清除/切账号清理；无后端/迁移；[ADR-0119](docs/decisions/0119-audit-page-filter-memory.md) |
| 回滚预览附带代码默认（ADR-0120） | ✅ 已完成 | 回滚预览响应增加 `code_default`（启用状态与代码角色，`[]` 表示所有登录用户）；Dialog 展示代码默认，`current=null` 时解释为「无覆盖，按代码默认生效」；只读，无迁移；[ADR-0120](docs/decisions/0120-rollback-code-default.md) |
| 批量回滚（ADR-0121） | ✅ 已完成 | 历史多选后回滚到最早选中记录的 `before`；只追加一条 `source="rollback"` 历史，不做逐条部分成功；无迁移；[ADR-0121](docs/decisions/0121-tool-history-batch-rollback.md) |
| 审批统计自动刷新开关持久化（ADR-0122） | ✅ 已完成 | `localStorage` 记 `oncall.approval-stats-auto-refresh.v1`（`on`/`off`），缺失/损坏按开启；切换账号清理；只影响本浏览器，不跨设备；无后端/迁移；[ADR-0122](docs/decisions/0122-approval-refresh-preference.md) |
| 审批统计自动刷新间隔可配置（ADR-0123） | ✅ 已完成 | 统计区增加 15/30/60 秒快捷档，默认 30 秒；`localStorage` 记 `oncall.approval-stats-refresh-interval.v1`，非法/损坏回退 30；只重启本地定时器，不立即请求；切换账号清理；无后端/迁移；[ADR-0123](docs/decisions/0123-approval-refresh-interval.md) |
| 审批统计自定义刷新间隔（ADR-0124） | ✅ 已完成 | 快捷档之外可填 5–300 秒整数；同一 `localStorage` key；非法/越界恢复当前值，读取时回退 30；只重启定时器，不立即请求；切换账号清理；无后端/迁移；[ADR-0124](docs/decisions/0124-approval-refresh-custom-interval.md) |
| 恢复审计统计按日恢复置顶（ADR-0125） | ✅ 已完成 | 恢复审计统计 `daily` 增加 `repinned`；统计 CSV 每个 UTC 日期多一行；审计页统计卡展示最近 7 个活动日恢复/会话/置顶；总数与日汇总同口径；无迁移；[ADR-0125](docs/decisions/0125-restore-audit-daily-repinned.md) |
| 置顶审计统计窗口记忆（ADR-0126） | ✅ 已完成 | PinAuditPage 的 7/30/90 天统计窗口存 `oncall.pin-audit-stats-window.v1`，刷新/重开保持；默认 30 天不写，清除/切账号回默认；日期范围仍优先；纯前端、无迁移；[ADR-0126](docs/decisions/0126-pin-audit-stats-window.md) |
| 审批统计窗口记忆（ADR-0127） | ✅ 已完成 | ApprovalsPage 的 7/30/90 天统计窗口存 `oncall.approval-stats-window.v1`，刷新/重开保持；默认 7 天不写，切换账号回默认；自动刷新开关/间隔仍由 ADR-0122/0124 的 key 负责；纯前端、无迁移；[ADR-0127](docs/decisions/0127-approval-stats-window.md) |
| 审批统计分组记忆（ADR-0128） | ✅ 已完成 | ApprovalsPage 的不分组/按工具/按审批人存 oncall.approval-stats-group.v1，刷新/重开保持；默认不分组不写，非法值按不分组处理并删除，切换账号回默认；统计卡与统计导出共用；纯前端、无迁移；[ADR-0128](docs/decisions/0128-approval-stats-group.md) |
| 工具配置变更历史保留清理（ADR-0129） | ✅ 已完成 | 新增 `ONCALL_TOOL_HISTORY_RETENTION_DAYS`（默认 365）；`RetentionSweeper` 按 `changed_at` 独立清理 `tool_setting_changes`，支持 dry-run 与批量；`prune` JSON/日志含 `tool_history_before`/`tool_history`；无迁移；[ADR-0129](docs/decisions/0129-tool-history-retention.md) |
| 工具历史保留清理时间索引（ADR-0130） | ✅ 已完成 | 新增 `idx_tool_setting_changes_time (changed_at, id)`（迁移 `0029`），让跨工具保留清理走索引而不是全表扫描/排序；保留 `(tool_name, changed_at DESC)` 服务管理页；无 API/前端变更；[ADR-0130](docs/decisions/0130-tool-history-time-index.md) |
| 会话列表翻页去重（ADR-0131） | ✅ 已完成 | 游标翻页期间实时聚合/置顶变化可能让已加载会话再次出现在后续页；`mergeSessionPage` 保留首次位置，较新 `updated_at` 的后页副本覆盖字段；不解决跳过，刷新仍重置；无后端/迁移；[ADR-0131](docs/decisions/0131-session-page-dedup.md) |
| 已移除会话显示移除时置顶（ADR-0132） | ✅ 已完成 | `GET /sessions/hidden` 返回只读 `was_pinned`，并支持按该字段过滤（ADR-0141）；折叠区提示「移除时置顶（恢复按容量尽力）」；无迁移；[ADR-0132](docs/decisions/0132-hidden-session-pin-flag.md) |
| 置顶超限提示（ADR-0133） | ✅ 已完成 | 配置调小后 `pinned_count > pin_limit`，侧栏显示「已置顶 X 个，超过上限 Y 个；新置顶已禁用」；不自动清理，取消置顶后恢复；纯前端；[ADR-0133](docs/decisions/0133-pin-overflow-hint.md) |
| 已移除会话列表首屏总数（ADR-0134） | ✅ 已完成 | `GET /sessions/hidden` 第一页带 `total`，后续页为 `null`；计数与列表同口径，`total < len(items)` 降级；无迁移；[ADR-0134](docs/decisions/0134-hidden-session-total.md) |
| 已办审批筛选按浏览器记住（ADR-0135） | ✅ 已完成 | 已办列表记住工具/审批人/UTC 日期筛选；待办始终空筛选，切回已办恢复；不记状态、不跨设备；仅 localStorage，无后端/迁移；[ADR-0135](docs/decisions/0135-approval-filter-memory.md) |
| 恢复审计统计按日未恢复置顶（ADR-0136） | ✅ 已完成 | 恢复审计统计 `daily` 增加 `unrestored`（`restored_count - repinned_count` 的日求和）；CSV 每个日期多一行；审计页最近活动日表增加「未恢复」；无迁移；[ADR-0136](docs/decisions/0136-restore-audit-unrestored.md) |
| 恢复审计统计未恢复置顶总数（ADR-0137） | ✅ 已完成 | 窗口 `summary` 增加 `unrestored`（`restored_count - repinned_count` 的窗口求和）；`/stats` JSON 与 CSV `summary` 同口径；无迁移；[ADR-0137](docs/decisions/0137-restore-audit-unrestored-total.md) |
| 恢复审计统计提示使用服务端未恢复数（ADR-0138） | ✅ 已完成 | 统计卡提示优先使用服务端 `unrestored`，旧后端/异常值回退 `max(0, sessions - repinned)`；纯前端、无迁移；[ADR-0138](docs/decisions/0138-restore-audit-unrestored-source.md) |
| 恢复审计统计导出补未恢复置顶响应头（ADR-0139） | ✅ 已完成 | `GET /admin/session-restores/stats/export` 增加 `X-Export-Unrestored`，前端解析；旧后端缺头按 0；CSV/查询/窗口/权限/下载审计不变；无迁移；[ADR-0139](docs/decisions/0139-restore-stats-unrestored-header.md) |
| 恢复审计统计卡显示未恢复置顶（ADR-0140） | ✅ 已完成 | 统计卡顶部五项汇总增加「未恢复置顶」，优先使用服务端 `unrestored`，旧后端回退 `sessions - repinned`；提示只解释原因；[ADR-0140](docs/decisions/0140-restore-audit-card-unrestored.md) |
| 已移除会话按移除时置顶过滤（ADR-0141） | ✅ 已完成 | `GET /sessions/hidden?was_pinned=true|false`；list/count/total 同口径；带过滤的游标 `w` 绑定过滤，过滤变化旧游标 400；前端折叠区「全部/已置顶/未置顶」；无迁移 |
| 已移除会话过滤记忆（ADR-0142） | ✅ 已完成 | 折叠区记住「移除时是否置顶」；`oncall.hidden-pin-filter.v1` 只存 true/false；hidden.reset 保留过滤、切换账号清除；无迁移 |
| 未恢复置顶解释按需显示（ADR-0143） | ✅ 已完成 | 恢复审计统计卡只在「未恢复置顶」大于 0 时显示原因解释；0 时仍保留指标，避免暗示异常；纯前端、无迁移 |
| 工具历史变更人前缀过滤（ADR-0144） | ✅ 已完成 | `changed_by` 由精确等值改为前缀匹配（PG `LIKE ... ESCAPE`、内存 `startswith`）；完整 id 仍匹配自身；游标/total/导出 filters 口径不变；无迁移 |
| 恢复审计统计卡活动日可展开（ADR-0145） | ✅ 已完成 | 默认最近 7 个活动日；超过 7 个时「查看全部 N 个活动日」，展开后可收回；纯前端、无接口/迁移；[ADR-0145](docs/decisions/0145-restore-audit-days-expand.md) |
| 置顶/导出审计页记住手填日期范围（ADR-0146） | ✅ 已完成 | 日期并入 ADR-0119 的过滤 key；与预设重叠时预设 key 优先；两端日期才保存；清除/切账号清理；纯前端、无接口/迁移；[ADR-0146](docs/decisions/0146-audit-custom-date-memory.md) |
| 已移除会话搜索词按浏览器记住（ADR-0147） | ✅ 已完成 | 独立 localStorage key；trim/最长 100 字；空搜索删除；刷新/收起/隐藏后保留；切换账号清理；无接口/迁移；[ADR-0147](docs/decisions/0147-hidden-session-query-memory.md) |
| 工单创建收集问题描述（ADR-0148） | ✅ 已完成 | `create_ticket` 增加可选 `description`（1–500 字）；规则/模型计划缺省时用用户原句补齐；`tickets.description` 落库，详情可展示；旧工单不回填；无迁移；[ADR-0148](docs/decisions/0148-create-ticket-description.md) |
| 工单列表显示问题摘要（ADR-0149） | ✅ 已完成 | `query_tickets` 的列表回答在标题后追加 `问题：` 摘要（空白折叠、前 60 字）；描述与标题相同不重复；纯回答层，无迁移；[ADR-0149](docs/decisions/0149-ticket-list-description.md) |
| 工单列表回答显示真实总数（ADR-0150） | ✅ 已完成 | `query_tickets` 列表结果增加 `total` 与 `status`；finalize 用真实总数并在状态过滤时标注「已解决」等限定，`count` 仍是本次返回条数；无迁移；[ADR-0150](docs/decisions/0150-ticket-list-total.md) |
| 工单空结果按状态说明（ADR-0151） | ✅ 已完成 | 状态过滤下没有结果时回答「你名下没有查到「已解决」工单」，不再暗示名下完全没有工单；无迁移；[ADR-0151](docs/decisions/0151-ticket-empty-filtered-answer.md) |
| 工单列表显示处理人（ADR-0152） | ✅ 已完成 | 列表行在问题摘要后追加已分配处理人；未分配不显示；无迁移；[ADR-0152](docs/decisions/0152-ticket-list-assignee.md) |
| 工单列表显示完成日期（ADR-0153） | ✅ 已完成 | 列表行在创建日期后，若 `resolved_at` 非空追加「完成：YYYY-MM-DD」；未解决不显示；纯回答层，无迁移；[ADR-0153](docs/decisions/0153-ticket-list-resolved-at.md) |
| 工单查询按状态词过滤（ADR-0154） | ✅ 已完成 | 规则计划从「已解决/处理中/待处理/已关闭」等显式状态词推导 `query_tickets.status`；「处理到哪」等模糊进度仍查全部；无迁移；[ADR-0154](docs/decisions/0154-ticket-status-word-filter.md) |
| 工单查询索引（ADR-0155） | ✅ 已完成 | `tickets` 增加 `(requester, created_at DESC)` 与 `(requester, status, created_at DESC)` 两条索引（迁移 `0030`），覆盖 `query_tickets` 列表与 `count_for_requester`；无 API/前端变更；[ADR-0155](docs/decisions/0155-ticket-query-indexes.md) |
| 资产查询索引（ADR-0156） | ✅ 已完成 | `assets` 增加 `idx_assets_owner (owner_id)` 单列索引（迁移 `0031`），覆盖按本人查资产；无 API/前端变更；[ADR-0156](docs/decisions/0156-asset-owner-index.md) |
| 资产列表总数（ADR-0157） | ✅ 已完成 | `query_cmdb` 返回 `count`/`total`；仓储 `count_for_owner` 与列表同过滤；回答在超过 20 台时说明「共有 N 台，先列 M 台（按资产号）」；无 API/前端/迁移；[ADR-0157](docs/decisions/0157-asset-total.md) |
| 资产列表状态过滤（ADR-0158） | ✅ 已完成 | `query_cmdb` 支持 `status=online/offline/repairing`；规则计划按「离线/维修/在线」等显式状态词传入；回答按状态限定；无 API/前端/迁移；[ADR-0158](docs/decisions/0158-asset-status-filter.md) |
| 资产列表类型过滤（ADR-0159） | ✅ 已完成 | `query_cmdb` 支持 `asset_type=laptop/desktop/monitor/printer/server`；规则计划按打印机/显示器/笔记本/台式机/服务器等明确设备名传入；回答支持状态+类型 scope；无 API/前端/迁移；[ADR-0159](docs/decisions/0159-asset-type-filter.md) |
| 资产回答显示保修期（ADR-0160） | ✅ 已完成 | 问句含保修/过保/到期/保质时，单台与列表资产回答在状态后附 `保修至 YYYY-MM-DD`；`warranty_until` 为空不显示；故障问句不追加；无 API/前端/迁移；[ADR-0160](docs/decisions/0160-asset-warranty-answer.md) |
| 资产回答显示位置（ADR-0161） | ✅ 已完成 | 问句含「在哪/位置/放在/位于/工位」时，单台与列表资产回答附 `位置 <location>`；空值不显示；无 API/前端/迁移；[ADR-0161](docs/decisions/0161-asset-answer-location.md) |
| 工单列表按优先级过滤（ADR-0162） | ✅ 已完成 | `query_tickets` 增加 `priority`（P0/P1/P2/P3）；规则计划按最高/高/普通/低优先级、紧急与 P 级词传入；必须带「工单/单号」语境，「紧急报修」仍按开单；回答按状态+优先级拼 scope；无迁移；[ADR-0162](docs/decisions/0162-ticket-priority-filter.md) |
| 工单列表按分类过滤（ADR-0163） | ✅ 已完成 | `query_tickets` 增加 `category`（hardware/network/software/account）；规则计划只在分类词 + 「工单」语境传入，「打印机坏了」不误查单；回答按状态/优先级/分类拼 scope；无迁移；[ADR-0163](docs/decisions/0163-ticket-category-filter.md) |
| 工单列表与详情显示关联资产（ADR-0164） | ✅ 已完成 | 工单列表行与详情按需显示 `asset_id`（`资产：PC-20481`）；空值不显示；无迁移/前端；[ADR-0164](docs/decisions/0164-ticket-list-asset.md) |
| 工单按关联资产过滤（ADR-0165） | ✅ 已完成 | `query_tickets` 增加 `asset_id`（1–32 字）；仓储 list/count 同过滤；规则计划从 `PC-20481` 格式 + 工单语境提取；回答 scope 带资产；无迁移；[ADR-0165](docs/decisions/0165-ticket-asset-filter.md) |
| 工单关联资产查询索引（ADR-0166） | ✅ 已完成 | `tickets` 增加 `idx_tickets_requester_asset_created (requester, asset_id, created_at DESC)`；迁移 `0032` 只建/删索引；无 API/前端变更；[ADR-0166](docs/decisions/0166-ticket-asset-query-index.md) |
| 资产查询按保修状态过滤（ADR-0167） | ✅ 已完成 | `query_cmdb` 支持 `warranty=expired/active`；按 UTC 今天比较 `warranty_to`，空日期不进两桶；规则计划按「过保/在保」传入；回答 scope 标注；无 API/前端/迁移；[ADR-0167](docs/decisions/0167-asset-warranty-filter.md) |
| 资产查询按位置过滤（ADR-0168） | ✅ 已完成 | `query_cmdb` 支持 `location`；按 `-` 分段匹配 `3F`/`东区`/`3F-东区`，`13F` 不误中 `3F`；规则计划从楼层/区域词传入；回答 scope/空结果标注；无 API/前端/迁移；[ADR-0168](docs/decisions/0168-asset-location-filter.md) |
| 工单列表与详情显示分类（ADR-0169） | ✅ 已完成 | 工单列表行与详情标题在状态/优先级后显示分类标签，空值显示「未分类」；只改回答层，无迁移；[ADR-0169](docs/decisions/0169-ticket-list-category.md) |
| 工单优先级中文标签（ADR-0170） | ✅ 已完成 | 工单列表行与详情标题的 `P0`–`P3` 改为「最高/高/普通/低优先级」；只改回答层，筛选仍传代码；无迁移；[ADR-0170](docs/decisions/0170-ticket-priority-label.md) |
| 资产状态中文标签（ADR-0171） | ✅ 已完成 | 单台/列表资产回答的 `online`/`offline`/`repairing` 改为「在线/离线/维修中」，与筛选口径一致；无 API/迁移/前端改动；[ADR-0171](docs/decisions/0171-asset-status-label.md) |
| 资产类型中文标签（ADR-0172） | ✅ 已完成 | 单台/列表资产回答在资产号后显示「笔记本/台式机/显示器/打印机/服务器」；无 API/迁移/前端改动；[ADR-0172](docs/decisions/0172-asset-type-label.md) |
| 资产 IP 按需展示（ADR-0173） | ✅ 已完成 | 问句含 `IP`/`ip地址`/`网络地址` 时，单台/列表资产回答追加 `IP x.x.x.x`；无 API/迁移/前端改动；[ADR-0173](docs/decisions/0173-asset-ip-answer.md) |
| 保修在保/过保区分（ADR-0174） | ✅ 已完成 | 问保修时，`warranty_until` 早于 UTC 今天显示「已过保（日期）」，否则「保修至 日期」；无 API/迁移/前端改动；[ADR-0174](docs/decisions/0174-asset-warranty-expired.md) |
| 工单列表日期范围（ADR-0175） | ✅ 已完成 | `query_tickets` 支持 UTC 自然日闭区间；规则计划识别「今天/昨天/最近 N 天/本周/本月」；仓储 list/count 同过滤；无迁移；[ADR-0175](docs/decisions/0175-ticket-date-range.md) |
| 工单日期范围（相对与显式日期，ADR-0177） | ✅ 已完成 | `ticket_created_range_from_query` 支持「上周/上个月」「今年/去年」「本季度/上季度」、滚动「近一周/近一个月/近三个月/近半年」与显式 `YYYY-MM-DD`/区间；相对周月年用 UTC 自然边界，滚动窗口含今天，显式日期需含「工单」；无迁移；[ADR-0177](docs/decisions/0177-ticket-date-relative.md) |
| 工单列表按数量词返回（ADR-0178） | ✅ 已完成 | `ticket_limit_from_query` 解析「最近/最新/前/查看/查 N 张工单」，夹 1–20；规则计划用于 `limit`；「最近 N 天」仍走日期范围；无迁移；[ADR-0178](docs/decisions/0178-ticket-list-limit.md) |
| 资产列表按数量词返回（ADR-0179） | ✅ 已完成 | `query_cmdb` 增加 `limit` 1–50（默认 20）；`asset_limit_from_query` 解析资产数量词，规则计划只在显式数量词时传；无迁移；[ADR-0179](docs/decisions/0179-asset-list-limit.md) |
| 列表数量词支持全部/所有（ADR-0180） | ✅ 已完成 | 工单「全部/所有」→ 20，资产「全部/所有」→ 50；仍受工具上限，状态/类型/位置/日期过滤照常叠加；无迁移；[ADR-0180](docs/decisions/0180-list-all-limit.md) |
| 工具历史筛选记忆（ADR-0181） | ✅ 已完成 | 工具配置变更历史 Dialog 按工具记住日期/变更人/来源/排序（`oncall.tool-history-filters.v1`），最多 20 个工具；切换账号清理；纯前端；[ADR-0181](docs/decisions/0181-tool-history-filter-memory.md) |
| 工单关键词过滤（ADR-0182） | ✅ 已完成 | `query_tickets` 支持 `keyword`（2–40 字，标题/描述不区分大小写包含）；规则计划按「标题/描述/问题 + 包含/含 有/提到」传参；PG `ilike` 转义通配符；回答 scope「关于「X」的」；无迁移；[ADR-0182](docs/decisions/0182-ticket-keyword-filter.md) |
| 资产型号过滤（ADR-0183） | ✅ 已完成 | `query_cmdb` 支持 `model`（1–64 字，大小写不敏感包含）；显式「型号/机型 + 是/为/：」才传；回答 scope「型号「X」的」；无迁移/索引；[ADR-0183](docs/decisions/0183-asset-model-filter.md) |
| 工单关键词按字段过滤（ADR-0184） | ✅ 已完成 | `query_tickets` 支持 `keyword_field=title|description`；不传字段时标题或描述任一命中；规则计划按「标题/描述/问题」映射；回答 scope 标注字段；无迁移；[ADR-0184](docs/decisions/0184-ticket-keyword-field.md) |
| 资产按 IP 过滤（ADR-0176） | ✅ 已完成 | `query_cmdb` 增加 `ip` 精确过滤；规则计划在 IP + 资产语境下传参；仅本人资产、无迁移；[ADR-0176](docs/decisions/0176-asset-ip-filter.md) |
| 导出 CSV 内容哈希（W6 后补） | ✅ 已完成 | `export_audits.content_sha256` 记录服务端返回 CSV 的 SHA-256（含 BOM/CRLF），迁移 `0025` 只加可空列；管理员列表、审计 CSV 与页面短值展示；旧记录为空；不做 HMAC/签名、不在响应头返回哈希；[ADR-0097](docs/decisions/0097-export-content-hash.md) |
| 工具变更历史日期范围（W6 后补） | ✅ 已完成 | `GET /admin/tools/{name}/history` 支持 `changed_from`/`changed_to`（UTC 自然日，两端同时、最多 365 天）；`[from 00:00Z, to+1d 00:00Z)` 窗口；内存/PG 同口径，无迁移；ToolsPage 历史 Dialog 增加应用/清除日期；[ADR-0098](docs/decisions/0098-tool-history-date-range.md) |
| 工具变更历史 CSV 导出（W6 后补） | ✅ 已完成 | `GET /admin/tools/{name}/history/export` 与历史同日期窗口、最多 5000 行；CSV 六列、BOM/CRLF/公式防护；导出自身写 `resource=tool_setting_history` 下载审计（`row_count`/`content_sha256`），失败 503；`export_audits` CHECK 扩为 8 种（迁移 `0026`）；前端使用已应用日期并丢弃过期响应；[ADR-0099](docs/decisions/0099-tool-history-export.md) |
| 工具变更历史分页与总数（W6 后补） | ✅ 已完成 | `GET /admin/tools/{name}/history` 增加 keyset `cursor`（`(changed_at,id)` 降序，绑定工具+日期指纹）与首屏 `total`；后续页 total=null，取满且有更多才给 `next_cursor`；非法/跨筛选游标 400；前端「共 N 条 · 已加载 M 条」与「加载更多」；无迁移；[ADR-0100](docs/decisions/0100-tool-history-pagination.md) |
| 工具历史变更人/来源过滤（W6 后补） | ✅ 已完成 | `/history` 与 `/history/export` 增加 `changed_by`（前缀匹配）与 `source`（`tool|matrix`）；列表 total、keyset 游标与导出审计 filters 都绑定完整筛选；前端变更人输入/来源下拉，应用/清除同时作用于列表与导出；无迁移；[ADR-0101](docs/decisions/0101-tool-history-filters.md) |
| 审计日期预设记忆（W6 后补） | ✅ 已完成 | 只把快捷预设 ID 存浏览器 `localStorage`（`oncall.audit-date-preset.v1`），打开审计页自动应用；改动手填日期或清除会移除记忆，只改用户/会话过滤则保留；无效值与存储不可用静默回退；不跨设备、不记用户/会话过滤；无后端/迁移；[ADR-0075](docs/decisions/0075-audit-preset-memory.md) |
| 窄屏会话抽屉（W6 后补） | ✅ 已完成 | `<640px` 标题栏菜单按钮打开复用的 `SessionList` 抽屉；遮罩/Escape/X/选择或新会话关闭；≥640px 恢复常驻侧栏；不复制列表状态、不持久化抽屉开合；焦点与滚动见 ADR-0077，左滑关闭见 ADR-0104；无过渡动画；无后端/迁移；[ADR-0076](docs/decisions/0076-session-drawer.md) |
| 窄屏抽屉焦点陷阱（W6 后补） | ✅ 已完成 | 打开聚焦 X、Tab/Shift+Tab 在抽屉内循环、焦点在外时拉回；`overflow:hidden` + 遮罩 `touch-none`/抽屉 `overscroll-contain` 锁定背景滚动；窄屏 `role=dialog`+`aria-modal`；变宽自动关闭并把焦点移回搜索框；`nextFocusTarget` 纯函数 + 4 tests；不引依赖/无迁移；[ADR-0077](docs/decisions/0077-session-drawer-focus-trap.md) |
| 记住审计过滤与统计窗口（W6 后补） | ✅ 已完成 | `localStorage` 键 `oncall.audit-filters.v1` 记住 `userId`/`sessionId`/`statsDays`；首屏恢复过滤与窗口，点「筛选」/切窗口写入，「清除」或默认值删除并恢复默认 30 天；按浏览器、不跨设备；无后端/迁移；[ADR-0078](docs/decisions/0078-audit-filter-memory.md) |
| 刷新恢复上次会话（W6 后补） | ✅ 已完成 | `localStorage` 键 `oncall.last-session.v1` 只存 session_id；首屏列表确认仍在当前用户第一页且未手选/未发送时恢复；竞态 ref 防迟到响应覆盖；新会话/隐藏当前会话清除；仅首屏 20 条、不跨设备、无后端/迁移；[ADR-0079](docs/decisions/0079-last-session-restore.md) |
| 切换账号清理本地偏好（W6 后补） | ✅ 已完成 | TokenDialog 保存时解析 JWT `sub`（不验签），subject 变化（含从无 token 到有 subject）清空 `oncall.last-session.v1`、`oncall.audit-filters.v1`、`oncall.audit-date-preset.v1`；同 subject 续签保留偏好；token 字符串变化后整页刷新，其它标签页收到 `storage` 的 `oncall.token` 事件也刷新，避免旧账号页面数据残留；清空 token 不主动清，但之后即使同账号重登也会清一次；无后端/迁移；`web/src/api/tokenSubject.test.ts`、`web/src/lib/localPreferences.test.ts`；[ADR-0080](docs/decisions/0080-local-preferences-on-account-switch.md) |
| 置顶审计与分页（W6 后补） | ✅ 已完成 | 旁挂 `session_pin_audits`（迁移 0022，无外键）：只记显式 `pin`/`unpin`，重复置顶/取消、隐藏导致置顶清理不写；审计与置顶行同事务；管理端 `GET /admin/session-pins` 按 `user_id`/`session_id`/`action` 过滤，`limit` 1–200 默认 50，按 `(created_at, id)` 倒序；keyset 游标 `{t,i,f?}`（`f` 为过滤条件指纹，不存原始 id）绑定过滤条件、取满才给 `next_cursor`、换过滤复用 400；CSV 导出见 ADR-0084，管理页见 ADR-0085，日期范围见 ADR-0086，按日统计见 ADR-0087，统计跟随过滤见 ADR-0089，首屏总数见 ADR-0088，保留清理见 ADR-0083；`tests/test_admin_pins.py`、`test_store_contract.py`；[ADR-0081](docs/decisions/0081-session-pin-audit.md)、[ADR-0082](docs/decisions/0082-session-pin-audit-pagination.md) |
| 置顶审计保留清理（W6 后补） | ✅ 已完成 | `ONCALL_SESSION_PIN_AUDIT_RETENTION_DAYS`（默认 365 天）独立于事件/正文/恢复审计；`RetentionSweeper` 按 `created_at` 分批删除，`RetentionResult`/`prune` CLI/日志增加计数，dry-run 只计数；无迁移（仍 0022）；`tests/test_retention.py`、`test_config.py`、`test_store_contract.py`；[ADR-0083](docs/decisions/0083-session-pin-audit-retention.md) |
| 置顶审计 CSV 导出（W6 后补） | ✅ 已完成 | `GET /admin/session-pins/export`，与列表相同的 `user_id`/`session_id`/`action` 过滤；最多 5000 条，`X-Export-Count`/`X-Export-Truncated` 告知截断；CSV 五列元数据，复用 `csv_document` 的 BOM/CRLF/公式防护；同步、无迁移；下载审计见 ADR-0094，日期范围见 ADR-0086；`tests/test_admin_pins.py`；[ADR-0084](docs/decisions/0084-session-pin-audit-export.md) |
| 置顶审计管理页（W6 后补） | ✅ 已完成 | ConsolePage「置顶审计」只读页（`/console/pins`）：用户/会话/动作/日期范围过滤、20 条/页 keyset「加载更多」、按已应用过滤导出 CSV；应用/清除过滤立即清旧行并失效在途请求；顶部统计卡跟随已应用过滤（无过滤时 7/30/90 天，ADR-0087/0089）；首屏总数见 ADR-0088，无编辑删除/会话详情跳转；无后端/迁移；日期范围见 ADR-0086；`web/src/api/pinAudits.ts`、`web/src/features/console/PinAuditPage.tsx`；[ADR-0085](docs/decisions/0085-session-pin-audit-console.md) |
| 置顶审计按日期范围（W6 后补） | ✅ 已完成 | 列表与导出增加 `created_from`/`created_to`（UTC 自然日闭区间，两端同时、最多 365 天，单端/倒置/超长 422 `INVALID_RANGE`）；内部半开窗口 `[from 00:00Z, to 次日 00:00Z)`，复用 `idx_session_pin_audits_time`；游标指纹包含日期范围，换范围复用 400；PinAuditPage 增加日期输入与 365 天校验；无迁移；`tests/test_admin_pins.py`、`test_store_contract.py`；[ADR-0086](docs/decisions/0086-session-pin-audit-date-range.md) |
| 置顶审计按日统计（W6 后补） | ✅ 已完成 | `GET /admin/session-pins/stats?days=30`：窗口 `[until-days, until]`，`pins`/`unpins`/`users`/`sessions` + UTC 稀疏 `daily`；`days` 1–365 默认 30，统计跟随列表用户/会话/动作/日期过滤见 ADR-0089；无迁移；PinAuditPage 顶部统计卡，最近 7 个有活动日期；`tests/test_admin_pins.py`、`test_store_contract.py`、`web/src/api/pinAudits.test.ts`；[ADR-0087](docs/decisions/0087-session-pin-audit-stats.md) |
| 置顶审计统计跟随过滤（W6 后补） | ✅ 已完成 | `GET /admin/session-pins/stats` 复用列表的 `user_id`/`session_id`/`action`/`created_from`/`created_to`；`days` 与日期范围二选一（同时传 422 `INVALID_RANGE`），过滤后汇总/daily 同口径；无迁移；管理页统计卡显示「已应用筛选」、日期范围隐藏 7/30/90 按钮；`PinAuditStatsCard.tsx` 独立；`tests/test_admin_pins.py`、`test_store_contract.py`、`web/src/api/pinAudits.test.ts`；[ADR-0089](docs/decisions/0089-session-pin-audit-stats-filters.md) |
| 置顶审计统计 CSV 导出（W6 后补） | ✅ 已完成 | `GET /admin/session-pins/stats/export`，与 `/stats` 同参数/同窗口（`days` 与日期范围二选一，用户/会话/动作过滤）；同步长表 `section,key,day,value`，`meta` 自证窗口与过滤、`summary` 汇总、`daily` 每日期两行；不截断、无迁移；响应头 `X-Export-Days/Pins/Unpins/Users/Sessions`；前端统计卡「导出统计」，过滤变化隐藏旧提示；`tests/test_admin_pins.py`、`web/src/api/pinAudits.test.ts`；[ADR-0090](docs/decisions/0090-session-pin-audit-stats-export.md) |
| 置顶审计日期快捷预设（W6 后补） | ✅ 已完成 | `PinAuditFilterCard` 顶部「快捷日期（UTC）」：近 7/30/90 天、本月/上月，复用 ADR-0071 的 `auditDatePresetRange`；点击即写入草稿并调用 `commitFilters`，同时清空旧列表/统计/导出提示；`activeAuditDatePreset` 只在区间完全相等时高亮，手填日期不误高亮；记住上次预设（ADR-0118，独立 key）、不读写恢复审计页的 key；筛选卡/导出状态拆文件，页面 ≤300 行；无后端/迁移；`web/src/features/console/auditDatePresets.test.ts`；[ADR-0091](docs/decisions/0091-pin-audit-date-presets.md) |
| 置顶审计按小时分布（W6 后补） | ✅ 已完成 | `GET /admin/session-pins/stats` 增加 UTC 小时（0–23）稀疏 `hourly`，与 `daily` 同窗口/同过滤；`pins`/`unpins` 之和等于汇总；内存/PG 同口径，复用 `idx_session_pin_audits_time`，无迁移；统计 CSV 增加 `section=hourly`（`day` 为 `HH:00`）；PinAuditPage 统计卡显示有活动时段，旧后端缺字段降级；`tests/test_admin_pins.py`、`test_store_contract.py`、`web/src/api/pinAudits.ts`；[ADR-0092](docs/decisions/0092-session-pin-audit-hourly.md) |
| 置顶审计首屏总数（W6 后补） | ✅ 已完成 | `GET /admin/session-pins` 第一页（无 cursor）返回同过滤 `total`，后续页 null；`count_session_pin_audits` 与列表共用用户/会话/动作/日期过滤；计数与列表同一 try，失败 503；并发新增导致 `total < 已加载条数` 时返回 `null`；前端显示「共 N 条 · 已加载 M 条」，旧后端无字段降级；无迁移；`tests/test_admin_pins.py`、`test_store_contract.py`、`web/src/api/pinAudits.test.ts`；[ADR-0088](docs/decisions/0088-session-pin-audit-total.md) |
| 会话列表与历史会话继续（W6 后补） | ✅ 已完成 | 不建表，按 `runs.session_id` 投影（复用 `idx_runs_user_session_time`，无迁移）；`GET /sessions` 只读本人、标题取最早非空 `input`；左侧会话栏点开最近 20 条 run，拼只读 transcript（正文过期/引用回收/未结束/失败各有占位），继续对话沿用同一 `session_id`；`tests/test_sessions_api.py`、`test_store_contract.py`（`_exercise_sessions`）、`web/src/features/chat/history.test.ts`；[ADR-0030](docs/decisions/0030-session-list.md) |
| 会话列表与历史轮次分页（W6 后补） | ✅ 已完成 | `/sessions` 用 `(updated_at, session_id)` keyset 游标（base64url JSON，非法 400 `INVALID_CURSOR`）；会话内用 `/runs` 已有游标翻更早轮次（`prependHistory`）；翻页期间实时聚合/置顶变化可能造成重复/跳过；重复已按 `session_id` 去重（较新副本覆盖字段，ADR-0131），跳过刷新即重置；无新表/索引/迁移；[ADR-0033](docs/decisions/0033-session-history-pagination.md) |
| 会话列表按标题搜索（W6 后补） | ✅ 已完成 | `GET /sessions?q=`（1–100 字符，本人，大小写不敏感子串）只匹配投影标题（最早非空 `input`），不搜正文/工具结果/审批理由；与 keyset 分页共用游标；Postgres 用 `row_number()` 子查询 + `strpos(lower(...))`（`%`/`_` 按字面量，不是通配符）；无新表/索引/迁移；`tests/test_sessions_api.py`、`test_store_contract.py`；[ADR-0039](docs/decisions/0039-session-search.md) |
| 会话重命名（W6 后补） | ✅ 已完成 | 旁挂 `session_titles`（迁移 0016，`(user_id, session_id)` 主键、无外键）：显示标题优先自定义，否则最早非空 `input`；`PATCH /sessions/{id}` 裁空白、1–60 字符、空串 422、`null` 恢复默认、成功 204、别人/不存在 404、503 不降级；`q` 同时匹配自定义标题与首条问题（改名后旧关键词仍可搜）；只改显示标题，不碰 run/事件/排序；`tests/test_sessions_api.py`、`test_store_contract.py`（`_exercise_session_titles`）；[ADR-0040](docs/decisions/0040-session-rename.md) |
| 会话从列表移除与恢复（W6 后补） | ✅ 已完成 | 旁挂 `hidden_sessions`（迁移 0017，`(user_id, session_id)` 主键、无外键）：`DELETE /sessions/{id}` 软移除，成功 204、重复 204（幂等）、别人/不存在 404、503 不降级；只过滤 `GET /sessions` 与 `q` 搜索，`runs`/事件/审批/引用快照仍按保留期保存、直连详情仍可读；`GET /sessions/hidden` 列本人移除项、`DELETE /sessions/{id}/hidden` 恢复（只删行、204、404/503），已移除视图支持 `(hidden_at, session_id)` 游标分页与标题搜索（ADR-0047，不搜正文、无新索引），前端侧栏「已移除的会话」折叠区含搜索、「加载更多」与勾选批量恢复（`POST /sessions/hidden/restore`，一次 1–50 个、去重、部分成功；保留 `{restored, requested}` 并逐条返回 `items` 布尔结果，[ADR-0049](docs/decisions/0049-hidden-session-batch-restore.md)、[ADR-0055](docs/decisions/0055-hidden-restore-results.md)）；`tests/test_sessions_api.py`、`test_store_contract.py`（`_exercise_hidden_sessions`）；[ADR-0041](docs/decisions/0041-session-remove.md)、[ADR-0043](docs/decisions/0043-hidden-session-restore.md)、[ADR-0047](docs/decisions/0047-hidden-session-pagination.md) |
| 历史引用回放（W6 后补） | ✅ 已完成 | `runs.citations`（迁移 0014）存 `message.completed` 的完整引用快照，历史会话还原角标并复用现有全文预览；只保留已知字段、最多 50 条，正文按 ADR-0023 清空时一起置空，`content_redacted` / 过期时详情返回 `[]`；迁移前旧 run 默认不回填，事件仍保留时可用 `backfill-citations` 重建（[ADR-0042](docs/decisions/0042-citation-backfill.md)）；`test_store_contract.py`、`test_runs_api.py`；[ADR-0031](docs/decisions/0031-run-citations-replay.md) |
| 历史引用回填（W6 后补） | ✅ 已完成 | `make backfill-citations` / `python -m app.cli backfill-citations`：只处理无快照、正文与事件都未清理的 run，从最后一条 `message.completed` 重建（字段白名单/截断/最多 50），`set_citations` 条件写、可重复执行、`--dry-run` 不写库；不改读路径与保留语义；无迁移；`tests/test_citation_backfill.py`；[ADR-0042](docs/decisions/0042-citation-backfill.md) |
| PDF 解析子进程隔离（W6 后补） | ✅ 已完成 | `.pdf` 在 `spawn` 子进程里解析（PyMuPDF/pypdf 逻辑不变），60 秒超时先 terminate 再 kill；崩溃/超时/管道异常都收敛成 `ParseError` → 上传接口 422，不再带走 API；本机实测 1 页文本 PDF 预热后 5 次中位数约 0.30 秒启动开销（Linux/大文件未测），未做内存 rlimit/常驻池；`test_rag_pdf_isolation.py`；[ADR-0032](docs/decisions/0032-pdf-parse-subprocess.md) |
| 资产查询接表（W6 后补） | ✅ 已完成 | `query_cmdb` 改读 `assets` 表（内存/PG 双实现），`owner_id` 从 schema 删除、由 `ToolGuard` 注入，模型传身份字段会被 `validate_args` 拒绝；返回 `{"assets": [...], "count": N}`，空列表是合法结果，`finalize` 支持单台/多台/空/失败；换真实 CMDB 只替换 repository；无迁移；`tests/test_assets.py`、`test_assets_pg.py`；[ADR-0034](docs/decisions/0034-cmdb-assets-table.md) |
| 历史运行过程回放（W6 后补） | ✅ 已完成 | `GET /runs/{id}` 从 `tool.call/result`、`approval.required/resolved` 投影只读 `timeline`，按 `call_id` / `approval_id` 合并，步骤与 `message.delta` 不进入；最多 20 项、超出 `timeline_truncated=true`；单条工具参数/结果的紧凑 JSON 或错误信息超过 4096 字符时只保留前 1024 字符预览并标 `truncated`（[ADR-0044](docs/decisions/0044-timeline-payload-cap.md)）；历史回答下方折叠展示，可按类型/异常/工具名筛选并汇总工具耗时与最慢调用（[ADR-0045](docs/decisions/0045-timeline-filter-summary.md)）；审批卡片显示发起、决议时间与等待时长（[ADR-0046](docs/decisions/0046-approval-wait.md)）；跟随回答可见性，正文回收/过期/事件清理时 `timeline_available=false`；不返回审批人 `resolved_by`/`scope`；只读；无新表/迁移；`tests/test_run_timeline.py`、`test_runs_api.py`；[ADR-0035](docs/decisions/0035-run-timeline-replay.md) |
| 批量会话详情（W6 后补） | ✅ 已完成 | 新增 `GET /sessions/{id}/runs`：一页 run 的正文/引用/运行过程一次返回，打开会话与加载更早各只发 1 次请求（原来 21 次前端请求，且每条详情服务端还要另查事件与可见性）；整页引用合并成一次可见性查询，事件按 run 批量取（Postgres 窗口函数）；不含 `model_calls`，无新表/迁移；无游标且查不到会话返回 404，游标越界返回 200 空页；`tests/test_sessions_api.py`、`test_store_contract.py`（`_exercise_events_for_runs`）；[ADR-0036](docs/decisions/0036-session-detail-batch.md) |
| 工具配置变更历史（W6 后补） | ✅ 已完成 | 新增追加式 `tool_setting_changes`（迁移 0015）：每个真正变化的工具一行，`before`/`after` 存完整覆盖快照，与 `tool_settings` 写入同事务；`GET /admin/tools/{name}/history?limit=&cursor=&changed_from=&changed_to=&changed_by=&source=&order=`（admin-only、keyset 分页、首屏 total；日期范围 ADR-0098、分页 ADR-0100、按人/来源 ADR-0101、游标过期 ADR-0102、最新/最早排序 ADR-0106）；ToolsPage 每行「历史」Dialog 展示时间/操作人/来源/`before → after`，可应用/清除日期与来源过滤；历史长期保留、可回滚（生成新记录，ADR-0112；回滚前差异预览，ADR-0113；回滚来源，ADR-0114）；`tests/test_tool_history.py`、`test_tool_history_pg.py`；[ADR-0037](docs/decisions/0037-tool-setting-history.md) |
| 工具历史游标过期（W6 后补） | ✅ 已完成 | 工具历史 keyset 游标增加 `e`（Unix 秒，默认签发后 1 小时；`ONCALL_TOOL_HISTORY_CURSOR_TTL_MINUTES` 可调，ADR-0105）；过期返回 `400 CURSOR_EXPIRED`，缺 `e`/格式错仍 `INVALID_CURSOR`；不签名/不加密、无迁移；前端「加载更多」失败保留已加载列表；`tests/test_tool_history.py`；[ADR-0102](docs/decisions/0102-tool-history-cursor-expiry.md) |
| 工具历史游标过期后的重新加载（W6 后补） | ✅ 已完成 | `ApiError` 增加可选 `code`；`HistoryState` 记录 `loadMoreErrorCode`；仅 `CURSOR_EXPIRED` 显示「重新加载」，按已应用筛选重新取第一页；不自动重放、无后端/迁移；`client.test.ts` 覆盖错误码透传；[ADR-0103](docs/decisions/0103-tool-history-cursor-reload.md) |
| 窄屏会话抽屉左滑关闭（W6 后补） | ✅ 已完成 | `drawerSwipe.ts` 的 `isDrawerSwipeClose(dx,dy)`：左滑 ≥80px 且水平位移 ≥垂直 1.5 倍才关闭；仅在 `mobileOpen` 下单指触摸记录起点，`touchend` 判定，`touchcancel` 清空；起手在输入/下拉/可编辑元素时不启动；不做跟手动画、无依赖/后端/迁移；`drawerSwipe.test.ts` 4 tests；[ADR-0104](docs/decisions/0104-session-drawer-swipe-close.md) |
| 工具历史游标 TTL 可配置（W6 后补） | ✅ 已完成 | `ONCALL_TOOL_HISTORY_CURSOR_TTL_MINUTES`（默认 60，范围 1–1440）经 `Settings.tool_history_cursor_ttl_s` 传给签发；解码仍比较绝对 `e`，默认行为不变、无迁移；`test_config.py`、`test_tool_history.py`；[ADR-0105](docs/decisions/0105-tool-history-cursor-ttl-config.md) |
| 工具配置变更历史双向排序（W6 后补） | ✅ 已完成 | `/history` 与 `/history/export` 增加 `order=latest|earliest`；latest 用 `(changed_at,id) < before` 倒序、earliest 用 `(changed_at,id) > after` 升序；游标指纹绑定 order，换排序旧游标 400；前端历史 Dialog 增加排序下拉，加载更多/导出沿用已应用 order；无迁移；[ADR-0106](docs/decisions/0106-tool-history-order.md) |

### 评测与压测

```bash
make eval        # 50 条：事实 15 / 排查 15 / 多跳 10 / 负样本 5 / 注入 5
make eval-classify  # 50 条意图分类（knowledge 18 / asset 16 / ticket 16）
make eval-multiturn  # 17 条多轮（12 指代 + 4 话题切换 + 1 诊断；隔离对照双向，ADR-0024/0025）
make loadtest    # 100 请求 / 20 并发 / 20 用户，打完整 SSE run
make demo        # 三条剧本（第二条含审批）打到本机 API
```

W6 基线（3 轮均值，mock 规则路径，口径见 [baseline-v1](docs/eval/baseline-v1.md)）：
`recall@5 100%`、`cite_acc 97.09%`、`answer_acc 100%`、`refusal_correct 100%`、
`injection_blocked 100%`、`tool_success_rate 100%`、`avg_steps 7`、`p95 81ms`。
**这是样本内结果**：50 条全部参与过调参，不能当泛化效果或模型效果。

意图分类（D11，[classify-v1](docs/eval/classify-v1.md)）：50 条人工标注，
规则路径 `intent` / `incident` 联合 **50/50**；同样属样本内，且只覆盖规则路径，
模型兜底路径需要真实 provider 才能量化。

多轮（[multiturn-v2](docs/eval/multiturn-v2.md)）：16 条用例分两个方向——指代轮要求
「引用命中标注文档 **且** 同一句单独提问时不命中」（`coref_acc`），话题切换轮要求
「命中新话题 **且** 不含上一轮话题，同一句单独提问时必须能命中」（`shift_acc`）。
规则路径 `coref_acc` **12/12**、隔离对照 12/12、`shift_acc` **4/4**、切换前提 4/4；
诊断项「没点名文档的新话题」0/1（仍被上一轮稀释，已知边界，不计入门槛）。
同样属样本内，且只覆盖被追问启发式识别的句子。

压测（2026-11-09，Windows 11 + WSL2 **16 vCPU / 15GiB**，Docker 29.1.3，
单 API 容器 + Postgres/Redis 容器，mock 模式，100 请求 / 20 并发 / 20 用户）：

| 指标 | 结果 |
|---|---|
| 成功率 | 100/100 |
| 吞吐 | 12.60 run/s |
| 事件吞吐 | 306.6 条/s |
| p95 端到端 | 1814ms |
| p95 首事件 | 238ms |
| 平均事件数 | 24.3 |

> 这是开发机链路验证，**不是 8C16G 生产容量验收**；换机器/换真实模型必须重跑，
> 并把 CPU、内存、Postgres 版本、mock/real 一起写进口径。

> 首次拉仓库执行 `uv sync --all-extras`（后端）与 `pnpm install`（前端）；
> `--all-extras` 同时装 rag（pypdf / python-docx）与 dev 依赖，漏装 rag 时解析相关用例会 skip。

## 已知局限

- 评测集 50 条，但**全部参与过调参**（负样本 5、注入 5），100% 是样本内结果；
  真实泛化需要另建不参与调参的盲测集，当前没有
- 压测脚本已在开发机跑通；**8C16G 生产容量尚未验收**，README 不写未测出的 QPS/并发承诺
- 本地偏好（上次会话、审计过滤/日期预设）按浏览器保存，不跨设备；同一浏览器切换账号时
  会清空上一位的三个本地键并整页刷新（[ADR-0080](docs/decisions/0080-local-preferences-on-account-switch.md)），
  不按账号分别保留；清空 token 后即使同账号重登也会清一次，同 subject 续签保留偏好但同样刷新
- 置顶审计只记显式 `pin`/`unpin`，隐藏/恢复导致的置顶清理不写；已有
  `(created_at, id)` keyset 游标（绑定过滤条件），CSV 导出见 ADR-0084、只读管理页见 ADR-0085、
  日期范围见 ADR-0086、按日统计见 ADR-0087、统计跟随过滤见 ADR-0089、统计 CSV 导出见 [ADR-0090](docs/decisions/0090-session-pin-audit-stats-export.md)、日期快捷预设见 ADR-0091、首屏总数见 ADR-0088、按小时分布见 [ADR-0092](docs/decisions/0092-session-pin-audit-hourly.md)（UTC 小时 0–23 合并，不做日期×小时热力图）；审计由 `RetentionSweeper` 按
  `ONCALL_SESSION_PIN_AUDIT_RETENTION_DAYS` 独立保留
  365 天（[ADR-0081](docs/decisions/0081-session-pin-audit.md)、
  [ADR-0082](docs/decisions/0082-session-pin-audit-pagination.md)、
  [ADR-0083](docs/decisions/0083-session-pin-audit-retention.md)）；导出行为记录到 `export_audits`，默认保留 365 天（[ADR-0094](docs/decisions/0094-export-download-audit.md)、[ADR-0095](docs/decisions/0095-export-audit-retention.md)）
- `web/Dockerfile` 的 Node 构建层在本机因 registry 拉取超时未跑完；运行态用本地 `pnpm build`
  + Nginx 镜像验证（SPA、SSE、审批链路均通），正式交付前需在同网络环境重跑 `make stack`
- 默认 embedding 是确定性哈希，不是语义模型；生产建议切 `ONCALL_EMBEDDING_PROVIDER=http` 接 bge-m3
- PDF 用 `pypdf` 提取文本层，解析在独立子进程（60 秒超时，崩溃/超时返回 422，[ADR-0032](docs/decisions/0032-pdf-parse-subprocess.md)）；扫描件不做 OCR；复杂版面/表格请先转 DOCX/MD
- 重排是确定性规则，bge-reranker 仍待有模型服务后再评估
- 中文检索用「单字 + 二元组」，长句与跨文档对比仍弱于 zhparser + 领域词典
- 默认 `ONCALL_MOCK_MODE=true`：走确定性规则，没有真实模型调用，成本恒为 0；
  真实模型的分类/计划质量与成本需要配置 provider 后另跑一轮（当前未测）
- 答案仍是指令抽取 + 模板，不是生成；W4 的模型只用于 classify 兜底与 plan
- 8 节点图用手写转移表而不是 LangGraph（[ADR-0012](docs/decisions/0012-explicit-agent-scheduler.md)），W4 评估后仍未启用
- `query_cmdb` 读本地 `assets` 表（只查本人，seed 的 200 台可见），换真实 CMDB 只替换
  `app/tools/assets.py` 的 repository；列表最多 20 台、回答显示总数（ADR-0157），
  支持 online/offline/repairing 状态过滤（ADR-0158）与打印机/显示器/笔记本/台式机/服务器类型过滤（ADR-0159）；
  状态/类型/位置/保修/IP/型号可组合过滤；通用搜索、分页与共享设备权限仍未做；位置支持楼层/区域段过滤（ADR-0168），保修过滤只支持过保/在保两桶
- 审批决议、`approval.resolved` 与拒绝/超时的 `run.failed` 已同事务（[ADR-0016](docs/decisions/0016-approval-decision-transaction.md)）；
  但通过后的恢复执行仍在事务外，进程在工具执行后、事件落库前崩溃仍可能停在非终态。
  超过 `ONCALL_STALE_RUN_MIN`（默认 10 分钟）无事件的 `running` run 会被回收为
  `RUN_INTERRUPTED`（[ADR-0017](docs/decisions/0017-stale-run-recovery.md)），只收敛状态、
  不自动重试写工具；工单是否已创建仍需人工按 run_id 对账
- 工具 schema 在管理页只读；配置覆盖只到「启用/角色」，且多副本部署最长 2s 生效（[ADR-0014](docs/decisions/0014-tool-policy-overrides.md)）
- 工具配置变更历史只记管理 API：`changed_by` 是 JWT `sub`（没有姓名/部门目录），权限矩阵一次保存没有 batch id、只能按工具逐条看；保留 365 天（ADR-0129）/冷归档、批量回滚（回滚与差异预览见 ADR-0112/0113，回滚来源见 ADR-0114，导出见 ADR-0099，时间范围见 ADR-0098，分页见 ADR-0100，按人/来源过滤见 ADR-0101（前缀匹配见 ADR-0144），最新/最早排序见 ADR-0106），直接改数据库也不会留下应用层记录；并发管理写入是 last-write-wins，`before` 不保证接上前一条 `after`；工具下线后只能通过 API 按旧名字查历史，管理页不再有入口（[ADR-0037](docs/decisions/0037-tool-setting-history.md)）
- 引用全文预览是按切片重组的正文，不是原始文件渲染（PDF 排版/表格样式会丢）；没有列表接口、只能凭已知
  `document_id` 打开（[ADR-0018](docs/decisions/0018-citation-fulltext-preview.md)）
- 多轮上下文只有 3 轮 / 1200 字，追问判定是关键词启发式；连续追问的检索词按链累积（最多 80 字），
  点名了语料文档**且检索明显领先**的新话题会切回原句（`topic_head` + 分差 ≥ 0.10，
  [ADR-0025](docs/decisions/0025-followup-original-first.md)）；**没点名任何文档**的新话题（多轮评测
  诊断项 0/1），以及点名了但分差不够的（如「那差旅怎么申请」0.547 vs 0.530，退化为拼上文）仍会被
  上一轮稀释，见 [multiturn-v2](docs/eval/multiturn-v2.md)；点不出具体文档的追问多一次检索，
  真实嵌入服务下的延迟未做基准；
  刷新页面即新会话，没有跨会话记忆；上一轮引用的文档被收权后该轮会剔出历史
  （[ADR-0022](docs/decisions/0022-run-content-visibility.md)），但历史仍来自当时展示过的
  `runs.output`；回答进历史时截断到 400 字；多轮评测只覆盖被启发式识别的追问、判定是文档级，
  样本内（[ADR-0024](docs/decisions/0024-multiturn-eval.md)）。
- 文档级可见性只有 `public` / `roles` 两档：没有按用户授权、部门继承、临时授权与密级；
  `admin` 是知识库所有者、可读全部正文（合规要求「管理员也不能看内容」时需要在部署层拆角色）；
  角色名不做白名单，拼错会让文档除管理员外谁都看不到（控制台可见并可改）。召回多一次
  `kb_documents` join，v1 规模下既没验证执行计划、也没做延迟对比基准
  （[ADR-0019](docs/decisions/0019-document-level-access.md)）
- 保留清理按各自保留期删除事件、正文、计量明细、审批快照与过期会话授权、会话恢复审计、置顶审计与导出审计：超过 180 天的 run 只能看摘要，不能回放；
  已决议审批的 `state` 也被清空，参数/理由/决议人保留但不能再从快照恢复执行；没有冷归档，
  现场要留更久只能调大保留天数；`model_calls` 删除后，超出窗口的
  区间成本明细不可再核对（`runs` 汇总仍在）；清理任务没有性能基准（单批 200 场、每轮
  10 批、6 小时间隔是保守默认值，按 1–2 条计量/run 约 4000–8000 run/天）
  （[ADR-0021](docs/decisions/0021-data-retention.md)、[ADR-0023](docs/decisions/0023-run-content-retention.md)、
  [ADR-0027](docs/decisions/0027-approval-snapshot-retention.md)）
- 回答内容按权限回收：引用文档被改窄/删除后，详情、事件、幂等重放与多轮历史都不再展示
  旧回答（[ADR-0022](docs/decisions/0022-run-content-visibility.md)）。代价是 fail-closed——
  重新上传会换 `document_id`，旧引用因此按不可见处理；回收只覆盖知识库引用
- 问答正文按时间清理：超过 `ONCALL_RUN_CONTENT_RETENTION_DAYS`（默认 180 天）后
  `runs.input/output` 被**不可逆**清空，详情只剩摘要，那一轮也从多轮历史消失
  （[ADR-0023](docs/decisions/0023-run-content-retention.md)）。正文保留期不允许短于事件保留期
  ——事件里是同一段回答正文，想更早删正文要连事件一起调；按用户/租户的差异化保留期没有做
- 成本控制有单 run / 当日全局 / **按用户**三层，但没有租户或部门维度（`Identity` 只有
  `user_id` + `roles`）；个人额度按 UTC 日累计、**不从当天已花的历史回填**，被拦下是
  `run.failed(BUDGET_EXCEEDED)` 而不是 429；mock 模式不经过网关，个人预算不生效
  （[ADR-0026](docs/decisions/0026-user-daily-budget.md)）。全局与个人是两笔独立预扣，
  进程崩在两次之间会留下全局预留（日切自愈，偏保守）。预扣泄漏能在成本页看到，但报表只是
  当前 UTC 日采样，不自动对账、没有历史趋势；旧格式预扣（升级前写入、无时间戳）年龄未知，
  `oldest_age_s` 为 null、不计 stale（[ADR-0028](docs/decisions/0028-budget-observability.md)）
- 工单自助查询只覆盖本人：可按单号看单条详情（描述截 200 字、处理人、解决时间）；新工单的
  描述由 `create_ticket` 可选参数收集（旧工单不回填，详情仍可能没有「问题」行），处理人只展示
  `tickets` 表里已有的值；列表显示最近 N 张摘要、问题描述、处理人/完成日期/分类/优先级/关联资产，支持按状态/优先级/分类/资产/UTC 日期范围/关键词过滤，关键词可限定标题或描述字段（ADR-0154/0158/0162/0163/0165/0175/0182/0184），仍没有游标分页与跨页总数；IT 管理员不能查他人
  （需要新的权限模型）；状态中文映射写死在 `finalize`；关键词规则也可能把流程咨询（如
  「报修进度怎么查」）误当成查工单、而不是走知识库；`requester` 已有索引（ADR-0155），按资产查询另加复合索引（ADR-0166）；单用户工单量小
  （[ADR-0029](docs/decisions/0029-ticket-self-service-query.md)、
  [ADR-0038](docs/decisions/0038-ticket-detail.md)）
- 审批中心顶部有积压/等待统计，但只对审批人，默认近 7 天（可选 7/30/90），且是请求时快照：
  支持按工具/审批人分组（前 20 组，`approver` 显示 `user_id`）、无告警；统计在页面可见时按 15/30/60 秒快捷档或 5–300 秒自定义间隔（默认 30 秒）自动刷新、可暂停，自动刷新失败会显示提示（ADR-0115/0116）；
  按日趋势只有 UTC 日粒度、没有决议
  的日期不出现；等待按 `resolved_at - created_at` 计算，过期单在统计前先被收敛、不计入
  人工等待（[ADR-0048](docs/decisions/0048-approval-stats.md)、
  [ADR-0050](docs/decisions/0050-approval-trend.md)）
- 会话列表首屏是最近 20 个会话、每个会话 20 轮，底部/顶部可继续翻页，也支持按标题搜索
  （只搜首条问题、不搜回答正文；标题被保留期清空后搜不到），并支持**行内重命名**
  （标题 1–60 字，`null` 恢复默认；只改显示名，搜索仍兼顾首条问题）与
  **从列表移除**（软移除：只影响列表与搜索，run/事件/审批仍按保留期保存，直连详情仍可读；
  侧栏「已移除的会话」可查看并恢复，恢复只删 `hidden_sessions` 行、不改变保留期，
  [ADR-0041](docs/decisions/0041-session-remove.md)、
  [ADR-0043](docs/decisions/0043-hidden-session-restore.md)；已移除列表可翻页、按标题搜索
  （同样不搜正文，[ADR-0047](docs/decisions/0047-hidden-session-pagination.md)）并勾选批量恢复
  （一次最多 50 个，逐条返回是否恢复，部分成功有提示；恢复审计见
  [ADR-0059](docs/decisions/0059-session-restore-audit.md)，管理端只读页见
  [ADR-0063](docs/decisions/0063-session-restore-audit-console.md)，但不显示正文、
  首屏总数见 [ADR-0064](docs/decisions/0064-session-restore-audit-total.md)，统计见
  [ADR-0065](docs/decisions/0065-session-restore-audit-stats.md)
  并可按已应用过滤下钻（[ADR-0066](docs/decisions/0066-session-restore-audit-stats-filters.md)）、
  按 UTC 日期范围查看（[ADR-0067](docs/decisions/0067-session-restore-audit-date-range.md)），
  统计可导出为长表 CSV（[ADR-0070](docs/decisions/0070-session-restore-audit-stats-export.md)），
  但统计与导出是两次独立查询、CSV 为长表而非多工作表，仍无编辑/删除/跳页，导出下载审计见 [ADR-0094](docs/decisions/0094-export-download-audit.md)，
  [ADR-0049](docs/decisions/0049-hidden-session-batch-restore.md)、[ADR-0055](docs/decisions/0055-hidden-restore-results.md)），
  但无管理员视角）；但没有批量移除/改名、
  置顶拖拽排序/虚拟滚动；翻页期间重复项已按 session_id 去重并用较新副本覆盖字段（ADR-0131），仍可能跳过一页，刷新即重置
  （[ADR-0033](docs/decisions/0033-session-history-pagination.md)）；历史回答的工具/审批以
  「运行过程」折叠区回放（[ADR-0035](docs/decisions/0035-run-timeline-replay.md)），可按类型/
  异常/工具名筛选并汇总工具耗时与最慢调用（[ADR-0045](docs/decisions/0045-timeline-filter-summary.md)），
  但最多 20 项、单条工具参数/结果/错误信息超过 4096 字符只显示前 1024 字符预览（[ADR-0044](docs/decisions/0044-timeline-payload-cap.md)），
  完整内容要在保留期内查事件；筛选只作用于当前回答、不能跨 run 统计；不显示审批人，
  审批等待只对已决议项显示、不计入工具耗时汇总（[ADR-0046](docs/decisions/0046-approval-wait.md)）；
  正文被回收/过期或事件已清理后不可回看。
  会话历史改为一页一次请求（[ADR-0036](docs/decisions/0036-session-detail-batch.md)），
  但仍是游标翻页、不能跳到某一轮，批量响应也没有单条 run 字节上限。
  历史回答的引用角标已按
  `runs.citations` 还原（[ADR-0031](docs/decisions/0031-run-citations-replay.md)），
  但迁移前的旧 run 默认没有快照（事件仍在时可用 `backfill-citations` 回填）；窄屏（<640px）
  会话栏改为抽屉（ADR-0076），焦点陷阱/背景滚动锁定见 ADR-0077，左滑关闭见 ADR-0104（无跟手动画）；刷新只恢复首屏列表内的上次会话，更早/已移除/他人会话不恢复（需在左侧点开）；正文按
  ADR-0023 清空后标题为 null，显示「无标题」但会话仍保留
  （[ADR-0030](docs/decisions/0030-session-list.md)）
- 引用快照随正文一起保留 180 天，过期后历史角标消失、只留 `cited_document_ids`
  供权限回收；仍不支持单条引用级权限（一篇不可见就整场回收，ADR-0022）；迁移前的 run 只有在
  事件仍保留时才能用 `backfill-citations` 回填，事件已清理的补不出角标
  （[ADR-0031](docs/decisions/0031-run-citations-replay.md)、[ADR-0042](docs/decisions/0042-citation-backfill.md)）
- 恢复审计页的快捷日期预设只覆盖 UTC 的近 7/30/90 天、本月/上月，会记住上次**预设**与
  用户/会话过滤、统计窗口（只存本地、按浏览器、不跨设备），手填日期不保存，也不绕过服务端
  365 天上限与 422 校验。
  置顶/导出审计页有同样的五个快捷预设，并记住上次预设（ADR-0118）；手填日期范围也会记住（ADR-0146），精确等于预设时以预设 key 为准
  （[ADR-0071](docs/decisions/0071-audit-date-presets.md)、[ADR-0075](docs/decisions/0075-audit-preset-memory.md)、[ADR-0078](docs/decisions/0078-audit-filter-memory.md)、[ADR-0091](docs/decisions/0091-pin-audit-date-presets.md)）
- 会话批量移除只覆盖当前已加载页（默认 20 条），不做跨页选择、按搜索条件批量或移除审计；
  恢复时按容量尽力恢复置顶（[ADR-0108](docs/decisions/0108-hidden-restore-pin.md)），恢复审计记录实际恢复的置顶数（ADR-0109），统计卡展示最近 7 个活动日按日恢复/会话/置顶/未恢复，可展开全部活动日（ADR-0125/0136/0145），批量移除仍不写审计
  （[ADR-0072](docs/decisions/0072-session-batch-hide.md)）
- 置顶数量上限默认 50，部署可用 `ONCALL_SESSION_PIN_LIMIT` 调整（重启生效）；`GET /sessions`
  返回实际 `pinned_count`/`pin_limit`，前端据此提前禁用置顶按钮
  （[ADR-0074](docs/decisions/0074-session-pin-capacity.md)）；PG 按用户串行化置顶检查，
  并发置顶不会突破当前上限；配置改小后既有超限数据不会被自动清理，但侧栏会提示超限（ADR-0133）；已办审批筛选只记住非日期条件与日期，待办始终不筛（ADR-0135）
  （[ADR-0073](docs/decisions/0073-session-pin-limit.md)、[ADR-0093](docs/decisions/0093-session-pin-limit-config.md)）
- iframe + postMessage 嵌入形态（W5 D25）暂缓，需要来源白名单与 CSP 部署决策

## License

MIT
