# 10 · 6 周路线图

> 30 个工作日。每周留半天缓冲，不排满。**每周五必须能演示当周验收项**，演示不了就砍功能不延期。

## 总览

| 周 | 主题 | 周验收（必须能演示） |
|---|---|---|
| W1 | 地基 | 刷新页面能恢复到断点，事件顺序正确 |
| W2 | RAG | 问"VPN 连不上怎么办"，答案带 3 条可点击引用 |
| W3 | 工具治理 + 审批 | 三条剧本走通，越权用例被拦 |
| W4 | 网关 + 观测 | 任意对话能答"花了多少 token、多少钱、慢在哪步" |
| W5 | 前端打磨 + 后台 | 非技术同事能自己传文档、配工具、看审批 |
| W6 | 交付 | 陌生人按 README 30 分钟内跑起来 |

---

## W1 地基

| 天 | 任务 | 产出文件 | 验收 |
|---|---|---|---|
| D1 | 仓库 + uv + FastAPI 骨架 + docker compose + 健康检查 | `server/app/main.py`, `core/config.py`, `api/health.py` | `GET /api/health` 返回 db/redis 状态 |
| D2 | Pydantic 事件模型 + OpenAPI + `openapi-typescript` + 前端骨架；本地 JWT 鉴权（ADR-0010） | `schemas/event.py`, `web/src/api/`, `web/src/App.tsx` | 前端能拿到生成的类型 |
| D3 | SSE 通道（假事件）+ 前端 reducer 消费 | `core/sse.py`, `api/chat.py`, `features/chat/*` | 页面能看到流式输出与步骤条 |
| D4 | 事件落库 + `Last-Event-ID` 续传 | `models/run.py`, `api/runs.py`, `core/store.py` | 断网重连不丢消息、顺序正确 |
| D5 | 最小 Agent：单节点 + 假工具 `query_cmdb` + 工具卡片 | `agent/state.py`, `agent/graph.py`, `tools/registry.py` | Agent 能调一个工具并展示参数/结果 |

**风险**：D3 是本周关键路径。如果 SSE 当天没通，D4/D5 顺延，周末补。

---

## W2 RAG

| 天 | 任务 | 验收 |
|---|---|---|
| D6 | 造数据：50 篇 KB + 200 资产 + 500 工单（含噪声与冲突） | `server/app/seed/generate.py` 一条命令生成 |
| D7 | 解析（PyMuPDF/python-docx）+ 结构切分 + 元数据 | 上传 PDF 能看到 chunks 与 heading_path |
| D8 | embedding + pgvector HNSW + tsvector 索引 | 两种检索各自能返回结果 |
| D9 | 混合检索 + RRF + bge-reranker + 引用溯源 | 答案带 `[1][2]` 角标 |
| D10 | 评测 v0：20 条问答，出基线报告 | `app/eval/runner.py` 能出 markdown 报告 |

**关键指标**：recall@5 ≥ 0.7 才继续；低于 0.6 先修切分与检索，不要急着做 Agent。

**实现状态（2026-11-09）**

| 天 | 状态 | 落地 |
|---|---|---|
| D6 造数据 | ✅ | `seed/generate.py` 一条命令生成 50 文档 / 200 资产 / 500 工单（含过期版本、冲突、噪声），`--db` 同时写入 Postgres |
| D7 解析 + 切分 | ✅ | `rag/parse.py`（pypdf / python-docx / MD）、`rag/chunk.py`（标题路径 + 表格独立 chunk）、`POST /admin/kb/documents` 返回 chunks 与 heading_path |
| D8 embedding + 索引 | ✅ | `rag/embed.py`（哈希 / HTTP 两种）、pgvector HNSW + `tsvector` GIN，迁移 0003 |
| D9 混合检索 + 引用 | ✅ | tsvector + 向量 + RRF + 确定性重排 + 阈值 + 引用三元组；聊天回答带 `[1][2]` |
| D10 评测 v0 | ✅ | `eval/runner.py` 20 条出 markdown 报告；基线 [eval/baseline-v0.md](eval/baseline-v0.md) |

W2 指标：`recall@5 100%` / `cite_acc 91.7%` / `refusal_correct 100%` /
`injection_blocked 100%` / `p95 71ms`（20 条小样本，内存检索，口径见基线文档）。
W3 拆出 `classify` / `verify` 后同一命令为 `avg_steps 7` / `p95 83ms`，基线文档已同步。
与计划的差异：PDF 默认用 `pypdf` 而不是 PyMuPDF（体积与依赖原因，ADR-0011）；
重排是确定性规则，bge-reranker 留到 W4 有模型服务后再评估。

---

## W3 工具治理 + 审批（项目的灵魂）

| 天 | 任务 | 验收 |
|---|---|---|
| D11 | 意图识别：规则 + 小模型兜底 | 分类准确率 ≥ 85%（50 条标注） |
| D12 | 工具注册表 + 白名单 + 角色权限矩阵 | 管理页能看到矩阵 |
| D13 | 五道闸门 + 超时 + 错误分类重试 + 降级 | 20 条越权用例 100% 拦截 |
| D14 | `create_ticket` + 审批节点 + 审批卡 | 点批准后工单落库，点拒绝后不落 |
| D15 | 三条剧本端到端 + 修 bug | ①打印机离线 ②申请权限 ③知识问答 |

**三条剧本（必须能连续演示，不能靠重启）**

1. 打印机离线：查资产 → 检索 → 只读诊断 → 给出步骤 → 完成（无写操作）
2. 申请软件权限：检索政策 → 判断需审批 → 生成工单草稿 → **人工审批** → 落库
3. 知识问答：纯 RAG，带引用，无工具

**实现状态（2026-11-09）**

| 天 | 状态 | 落地 |
|---|---|---|
| D11 意图识别 | ✅（50 条标注 50/50，样本内） | `agent/nodes/classify.py`：规则优先，模糊输入走小模型；`ticket_create` / `asset_check` / `knowledge` + 工单分类；`app/eval/classify.py` + `classify_cases.yaml` 出混淆矩阵，见 [docs/08 §3.1](08-eval-metrics.md) |
| D12 注册表/角色矩阵 | ✅（代码） | `tools/registry.py` 已有 `ToolSpec.roles` / `enabled`；管理页矩阵留 W5 D23 |
| D13 五道闸门 + 重试 | ✅ | 五道闸门、入参白名单/enum、按工具超时、分类重试、`verify` 重规划一次、降级话术；`tests/test_tools_guard.py` 20 条 |
| D14 create_ticket + 审批 | ✅ | `approvals` 表 + `/api/approvals` + 审批卡；通过后从快照恢复 `act`，工单真正落 `tickets` |
| D15 三条剧本 | ✅ | `tests/test_playbooks.py` 连续跑三条剧本；审批/越权/幂等/超时见 `tests/test_approvals.py` |

W3 指标（本地）：后端 129 passed + 8 skipped；带 Postgres 137 passed；
`ruff`/`mypy`/`alembic check` 全绿；越权/自批/非审批人/重复决议/超时全部有测试。
与计划的差异：LangGraph 未启用，改用显式转移表（ADR-0012），理由与迁移路径见
[docs/04 §7](04-agent-design.md)；审批 `scope=session` 已落库（按 user + session + tool
隔离，默认 8 小时）；D11 的分类准确率在 W3 时未测，W6 后补了 50 条标注集
（规则路径 50/50，样本内；模型兜底路径仍需真实 provider 才可量化）。

---

## W4 网关 + 观测

| 天 | 任务 | 验收 |
|---|---|---|
| D16 | 模型网关：provider 适配（OpenAI 兼容 / Ollama）+ 规则路由 | 简单意图走小模型（日志可见） |
| D17 | 滑动窗口限流 + 每日预算 + 失败切换 | 超预算直接拒绝，不抛 500 |
| D18 | token 成本埋点 + 聚合查询 | 每次 run 有 cost_cents |
| D19 | 成本看板 + 运行详情页 | 看板与 `model_calls` 对得上 |
| D20 | 回放：按 run_id 重放事件 + 失败归因打标 | 任意历史 run 可完整回放 |

**一致性测试**：`runs.token_in == sum(model_calls.token_in)`，写进 CI。

**实现状态（2026-11-09）**

| 天 | 状态 | 落地 |
|---|---|---|
| D16 模型网关 | ✅ | `gateway/`：OpenAI 兼容 + Ollama 原生适配、classify→local / plan→cloud 规则路由、失败切换；classify 兜底与 plan 均已接入 |
| D17 限流 + 预算 | ✅ | `core/limits.py`：Redis ZSET 滑动窗口 + UTC 日预算预扣/结算；超限 429，超预算 `run.failed(BUDGET_EXCEEDED)` |
| D18 token 计量 | ✅ | `model_calls` 表（迁移 0006）；计量行与 `runs` 汇总同事务增量更新；`tests/test_metrics_pg.py` 覆盖失败 run |
| D19 成本看板 | ✅ | `GET /runs`、`GET /admin/cost/summary`；前端 `/runs`、`/console/cost` |
| D20 回放 + 归因 | ✅ | `/runs/:id` 用事件 reducer 重建；`run.failed.category` + `runs.failure_category` |

W4 指标（本地）：后端 **192 passed**（含 Postgres，2 warnings）；默认无库 **180 passed + 12 skipped**；
前端 **28 tests** 且 `tsc`/`oxlint 0`/`oxfmt --check`/`pnpm build` 全绿；`alembic check` 无漂移。
评测仍是 mock/规则模式：20/20、recall@5 100%、cite_acc 91.67%、p95 87ms、avg_cost 0
（真实模型效果与成本需要配置 provider 后另跑，见 docs/08 §6）。
与计划的差异：D11 的 50 条标注分类准确率在 W4 时仍未测（W6 后已补，见上）；
`query_cmdb` 仍是内置假数据；
LangGraph 在 W4 评估后仍未启用（ADR-0012）。

---

## W5 前端打磨 + 管理后台

| 天 | 任务 | 验收 |
|---|---|---|
| D21 | 知识库管理（上传/列表/切片预览/重建索引） | 不写代码也能更新知识库 |
| D22 | 工具注册与试调用 | schema 编辑 + 试调用走治理链路 |
| D23 | 权限矩阵 + 审批中心 | 已办/待办可筛 |
| D24 | 对话体验：中断/重试/多轮/引用跳转/移动端 | 手机上能用 |
| D25 | 嵌入形态：iframe + postMessage + 主题变量 | 嵌到任意页面可用 |

**本周只做减法不做加法**：任何新想法写进 backlog，不加功能。

**实现状态（2026-11-09）**

| 天 | 状态 | 落地 |
|---|---|---|
| D21 知识库管理 | ✅ | `/console/kb`：上传（multipart）、列表筛选、切片预览 Dialog、重建索引；接口仍是 W2 的四个管理接口 |
| D22 工具注册/试调用 | ✅（schema 只读） | `tool_settings` 表（迁移 0007）+ `GET/PATCH /admin/tools` + `POST /admin/tools/{name}/test`；试调用强制走 `ToolGuard`，写工具只返回 `requires_approval` |
| D23 权限矩阵 + 审批中心 | ✅ | `GET/PUT /admin/perm-matrix`；`/console/perms` 勾选保存，`/console/approvals` 待办/已办筛选与决议（理由、`once/session`） |
| D24 对话体验 | ✅ | 失败重试（移除失败气泡、换新 `client_msg_id`）、移动端头部与输入区换行；引用全文跳转与多轮上下文都在 W6 后补完（见下节），加载失败退回片段 |
| D25 嵌入形态 | ✗ 暂缓 | 需要 `postMessage` 来源白名单与 CSP `frame-ancestors` 的部署决策，不在没有安全边界时先做外嵌入口 |

W5 指标（当时，本地）：后端 **215 passed**（含 Postgres，2 warnings）；默认无库
**201 passed + 14 skipped**；前端 **40 tests**，`tsc` / `oxlint 0` / `oxfmt --check` 全绿；
`pnpm build` 主包约 411KB、CostPage 490KB（无 >500KB 告警）；迁移到 **0007**，`alembic check` 无漂移。

与计划的差异：
- D22 的「schema 编辑」改成**只读**：schema 同时约束模型提示词与 `validate_args`，
  在线编辑会让两者脱节；工具定义继续走 code review，管理页只改启用/角色
- D25 未做，理由见上；W5 验收「非技术同事能传文档、配工具、看审批」已满足
- 角色目录是固定的 `employee/approver/admin` + 配置里的管理/审批角色，没有独立 roles 表
  （ADR-0014）；多副本下覆盖配置最长 2s 生效

---

## W6 交付

| 天 | 任务 | 验收 |
|---|---|---|
| D26 | 评测扩到 50 条 + 一键报告 | `make eval` 出完整报告 |
| D27 | 私有化 compose + 离线镜像 + 8C16G 压测 | 压测报告进 README |
| D28 | mock 模式 + demo 脚本 + 3 分钟录屏 | 无 key 可完整演示 |
| D29 | README + 架构图 + 部署文档 + 2 篇文章 | 陌生人 30 分钟能跑起来 |
| D30 | 简历条目定稿 + 面试问答演练 + 投递 | T2 岗位投出 |

**实现状态（2026-11-09）**

| 天 | 状态 | 落地 |
|---|---|---|
| D26 评测 50 条 | ✅ | `app/eval/cases/` 拆成 fact 15 / troubleshoot 15 / multihop 10 / negative 5 / injection 5；报告加 `tool_success_rate` 与分类失败归因；3 轮均值见 [eval/baseline-v1](eval/baseline-v1.md) |
| D27 compose + 离线镜像 | ✅（8C16G 未验收） | `server/Dockerfile`（uv 固定版本 + entrypoint 迁移/按需 seed）、`web/Dockerfile`（Node 构建 + Nginx SSE 反代）、compose `full` profile、`docker-compose.offline.yml`、`make images`、`app/eval/loadtest.py`。本机 registry 拉 Node 基础镜像超时，web 的 Node 构建层未在本机跑完；用 `pnpm build` + Nginx 镜像验证了运行态（SPA 200、SSE 透传、审批链路） |
| D28 mock + demo | ✅（录屏未做） | mock 模式本就无 key；`app/eval/demo.py` 打三条剧本（第三条真实走审批）；`make demo`；3 分钟录屏属于人工交付物，未提交 |
| D29 README + 部署文档 | ◐ | README 快速开始/评测/压测/局限已更新；`docs/09` 已补容器与离线命令；架构图沿用 README 文本图；两篇外部文章未写 |
| D30 简历/投递 | ✗ | 不属于代码交付，未做 |

W6 指标：评测 **50/50**（`cite_acc 97.09%`、`p95 81ms`、3 轮）；
后端默认 **205 passed + 14 skipped**、带 Postgres **219 passed**；前端 40 tests；
压测 **100/100** 成功、12.60 run/s、306.6 事件/s（开发机 16 vCPU/15GiB，非 8C16G 验收）；
迁移仍 **0007**，`alembic check` 无漂移。

与计划的差异：
- 8C16G 压测目标未在 8C16G 机器上验收，只跑了开发机链路验证；不把开发机数字写成生产容量
- 影像资料（3 分钟录屏、30 秒 GIF）未产出，README 用文字与命令替代
- 离线镜像需在客户内网重跑 `docker compose -f docker-compose.offline.yml up -d` 做最终验收

---

## W6 后加固（2026-11-09）

W6 交付完成后补三个遗留项：D11 的意图分类验收、会直接影响审批可信度的事务边界，
以及进程中断后没人收敛的 `running` run；都不新增产品功能。

| 事项 | 落地 |
|---|---|
| 意图分类评测（D11 收口） | `app/eval/classify_cases.yaml` 50 条人工标注 + `app/eval/classify.py`（混淆矩阵、失败用例、模型兜底覆盖）；规则路径 **50/50**，`make eval-classify` 可复跑，基线见 [eval/classify-v1.md](eval/classify-v1.md)。结果属样本内，模型兜底路径未量化 |
| 审批决议原子性 | `ApprovalStore.resolve` 增加 `on_resolved` 回调；Postgres 在同一事务内写 `approvals.status` + `approval.resolved` + 拒绝/超时的 `run.failed`，事件失败则决议回滚；事件写入复用 `core/store.py: append_event_in_session`，seq/投影只有一份。[ADR-0016](decisions/0016-approval-decision-transaction.md) |
| 孤儿 run 回收 | 进程崩溃后停在 `running` 的 run，超过 `ONCALL_STALE_RUN_MIN`（默认 10 分钟）没有事件就追加 `run.failed(RUN_INTERRUPTED)`；`RunStore.fail_stale_run` 在事务内锁行复查，多副本同时回收只写一条。lifespan 后台任务 + `make reap`（`--dry-run` 先看候选），只收敛状态、不重放写工具。[ADR-0017](decisions/0017-stale-run-recovery.md) |
| 回归覆盖 | 新增 `tests/test_classify_eval.py`（50 条标注、验收线与报告口径）、`tests/test_approvals_pg.py` 两条事务回滚用例（首个事件失败、第二个事件失败）、`tests/test_recovery.py`（阈值/dry-run/审批等待不误杀/幂等/limit/最后活动时间优先）与 `tests/test_recovery_pg.py`（并发只写一条；契约测试内存与 Postgres 共用 `_exercise_stale`）；内存路径沿用原有审批/超时用例 |
| 文档 | docs/02 投影表、docs/06 §7 一致性边界、docs/09 §8 运维命令、README 已知局限同步；恢复执行仍在事务外，明确不自动重试写工具，回收只收敛状态 |

验证：默认 **222 passed + 17 skipped**；带 Postgres **239 passed**（2026-11-09 本机
WSL2 + Docker 复跑，含新增分类评测、审批事务回滚与孤儿回收并发用例）；
`ruff` / `ruff format --check` / `mypy` 通过。
改 classify 规则后重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`avg_tool_calls 0.36`，
未回退（单轮确定性运行，基线仍是 3 轮均值）。

---

## W6 后补：D24 引用跳全文（2026-11-09）

D24 只剩「引用只能看片段」。卡点是可见性：知识库预览接口一直是管理员的，
之前记的理由是「跨用户读原文需要单独授权」。这次把边界定清楚再实现。

| 事项 | 落地 |
|---|---|
| 可见性 | 预览与检索**共用同一可见性边界**：登录即可读引用文档全文；刻意不提供列表/浏览，只能凭已知的 `document_id` 打开（不校验引用关系，靠无列表 + UUID 收敛）；`/admin/kb/*` 仍要管理员。[ADR-0018](decisions/0018-citation-fulltext-preview.md) |
| 接口 | `GET /api/kb/documents/{id}/preview?chunk_id=&ord=`：返回文档字段 + 按 `ord` 重组的切片 + `focused_chunk_id` + `total_chunks` + `truncated`；展示路径只查正文列（不读向量/分词） |
| 窗口选择 | `app/rag/preview.py`：`chunk_id` 优先、`ord` 兜底、都对不上**不猜段落**；上限 200 切片 / 20 万字符；切片数或字符预算在引用段前用尽时前移/从引用段重新开窗，保证引用段一定在返回结果里 |
| 前端 | `CitationPreviewDialog`：按切片顺序渲染全文、引用段高亮并 `scrollIntoView`；加载失败退回引用片段并注明「不是全文」；底部写明实际显示范围、定位结果与「按切片重组」 |
| 边界 | 文档重新上传后 `document_id` 变化 → 旧引用 404；同文档重切后 `chunk_id` 变化 → `ord` 兜底；将来做文档级 ACL 必须先在检索侧过滤 |

验证：默认 **237 passed + 18 skipped**；带 Postgres **255 passed**（2026-11-09 本机
WSL2 + Docker 复跑）；前端 **44 tests**；`ruff` / `ruff format --check` / `mypy` /
`tsc --noEmit` / `oxlint` / `oxfmt --check` 全绿；迁移无变化（`alembic check` 无漂移）。

---

## W6 后补：文档级可见性（ADR-0019）

D24 把引用补成可跳全文之后，知识库对任何登录员工都可读，README 的已知局限里
一直挂着「暂不做文档级 ACL」。这次把它做掉，并且兑现 ADR-0018 留下的约束：
**ACL 必须先在检索侧过滤**。

| 事项 | 落地 |
|---|---|
| 数据 | `kb_documents.visibility`（`public`/`roles`）+ `allowed_roles varchar(32)[]` + CHECK 互斥；迁移 0008，存量文档落 `public`（升级不改变可见性） |
| 规则 | `app/rag/access.py`：`public` 所有人可读，`roles` 要求角色交集，`admin` 是知识库所有者（上传/删除本来就能改内容，隐藏正文只会让管理页切片预览自相矛盾） |
| 检索 | 两路召回的 SQL 在 `JOIN kb_documents` 后于 `LIMIT` 之前过滤；内存实现用同一规则。`tests/test_rag_pg.py` 用 (可见性 × 角色) 矩阵逐条比对 SQL 与 `is_visible()`，`tests/test_rag_acl.py` 覆盖内存实现与规则表 |
| 预览 | `GET /kb/documents/{id}/preview` 用同一条规则；不可见与不存在都返回 `404 NOT_FOUND`（403 会泄露文档存在） |
| 管理 | 上传带 `visibility`/`allowed_roles` 表单字段；新增 `PATCH /admin/kb/documents/{id}/access` 只改范围（不重切、`chunk_id` 不变，已有引用继续可点）；列表/详情回显可见范围 |
| 前端 | `/console/kb` 上传前选「公开 / 指定角色」，列表显示可见范围标签，行内「范围」按钮弹 Dialog 修改；角色解析与文案在 `features/console/access.ts`（纯函数，6 条 vitest） |
| 演示与评测 | seed 的 50 篇里把一篇噪声文档换成 `hr` 受限的薪酬文档（总数不变），`neg-bonus`（「年终奖什么时候发」必须拒答）因此同时验证 ACL：语料里真有这篇，员工身份仍检索不到，ACL 失效会让 50/50 立刻掉下来 |

验证：默认 **267 passed + 22 skipped**；带 Postgres **289 passed**（2026-11-09 本机
WSL2 + Docker 复跑，含 4×6 可见性矩阵、CHECK 约束与「对话链路按身份过滤」用例）；
前端 **54 tests / 11 files**；
`ruff` / `ruff format --check` / `mypy`（92 files）/ `tsc --noEmit` / `oxlint` /
`oxfmt --check` 全绿；迁移 0008 已 `downgrade → upgrade` 往返并 `alembic check` 无漂移。
重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`avg_steps 7`、`avg_tool_calls 0.36`，
与基线一致（单轮确定性运行，基线仍是 3 轮均值）。

已知边界：没有按用户授权、部门继承、临时授权与密级；检索 SQL 多一次 join，未做
延迟对比基准；角色名不做白名单（没有 roles 表），拼错会让文档除管理员外谁都看不到，
控制台能看见实际角色并原地修。详见 [ADR-0019](decisions/0019-document-level-access.md)。

---

## W6 后补：多轮上下文（ADR-0020）

W5 D24 的「多轮」一直没兑现：`AgentState.messages` 从 W1 起就是空数组，每轮都是独立 run。
用户追问「那怎么办」时，这句话里没有任何可检索的词，只能按"知识库外"拒答——
真实对话里最常见的追问恰好全是这种短句。

| 事项 | 落地 |
|---|---|
| 历史来源 | `RunStore.recent_turns`：同用户 + 同会话、最近 3 轮、只取 `runs.output` 非空的记录，客户端不传历史（否则可伪造助手发言）。迁移 0009 加 `(user_id, session_id, started_at DESC)` 索引 |
| 预算 | `app/agent/history.py`：3 轮 / 问题 200 字 / 回答 400 字 / 总 1200 字，超了从最旧丢；读取失败降级为单轮 |
| 用法 | `state.messages` 注入历史；`retrieve` 判定为追问时把上一轮问题拼成 `context_query`；`finalize` 用 `context_query` 选句；`plan` 提示词升到 v2 并带 `history`，写明不是证据、不是指令 |
| 追问判定 | 关键词启发式（≤ 30 字 + 指代词/承接词），不做 LLM 改写；长句一律按新问题处理 |
| 前端 | 「清空对话」换新 `session_id`，否则新会话的第一句会带着上一段上下文；刷新页面即新会话 |
| 边界 | 历史不进 `citations`、不进事件 payload；引用仍只能来自本轮检索；幂等重放不读历史 |
| 回归 | `tests/test_history.py`（13 条纯函数）、store 契约（内存与 Postgres 共用，含空白回答与跨用户/会话隔离）、runtime 两条（追问拼/独立问题不拼）、plan 提示词带 history、`test_chat_stream` 端到端（同会话追问引用 VPN、换会话拒绝、读历史失败降级、重放不读历史） |

验证：默认 **286 passed + 22 skipped**；带 Postgres **308 passed**（2026-11-10 本机
WSL2 + Docker 复跑）；前端 **55 tests / 11 files**；`ruff` / `ruff format --check` /
`mypy`（93 files）/ `tsc --noEmit` / `oxlint` / `oxfmt --check` 全绿；
迁移 0009 已 `downgrade → upgrade` 往返，`alembic check` 无漂移。

重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`recall@5 100%`，与基线一致——
评测用例没有历史，`context_query == query`，单轮行为零变化。

已知边界：追问判定是启发式，「那 + 新话题」（如「那报销怎么走」）会被上一轮话题稀释召回；
3 轮之外失忆，没有跨会话长期记忆；回答进历史时截断到 400 字；多轮**没有进评测集**
（"指代解对"的口径未定，见 [docs/08 §3.2](08-eval-metrics.md)）。详见
[ADR-0020](decisions/0020-multi-turn-context.md)。

---

## W6 后补：数据保留清理（ADR-0021）

docs/02 §4 从 W2 起就写着事件保留 30 天、计量 180 天，但**只有配置项、没有执行者**：
`ONCALL_EVENT_RETENTION_DAYS` 是死配置，`run_events` / `model_calls` 只增不删；
同时 docs/09 §9 要求「审计日志保留 180 天」，与 30 天的事件保留自相矛盾。这次把保留策略
变成可执行、可 dry-run、可解释的运维动作：过期事件按 run 整场清理，run 摘要继续保留。

| 事项 | 落地 |
|---|---|
| 事件清理 | 终态（completed / failed / interrupted）且 `finished_at` 早于 180 天（`ONCALL_EVENT_RETENTION_DAYS`）的 run，按 **run 整场**删除事件，同事务写 `runs.events_pruned_at`；`FOR UPDATE SKIP LOCKED` 分批，多副本不重复；轮内最多 `ONCALL_RETENTION_MAX_BATCHES`（默认 10）批，取不满一批即停；挂起审批/运行中的 run 永不清理。迁移 0010 加列与部分索引 `idx_runs_retention` |
| 计量清理 | `model_calls` 按 `created_at` 删过期明细（`ONCALL_MODEL_CALL_RETENTION_DAYS`，默认 180 天），`runs` 上的 token/cost 汇总保留；保留期内两表对账口径不变 |
| 不清理 | `runs`（列表/成本/多轮上下文依赖）、审批决议行、知识库；上传文件本来就不落盘，docs/02 的「附件 30 天」一行是 W2 设想，已删除。审批快照与过期授权后来由 [ADR-0027](decisions/0027-approval-snapshot-retention.md) 清理 |
| API 语义 | `GET /runs/{id}` 与列表 summary 增加 `events_pruned_at`；`/runs/{id}/events` 对已清理 run 返回 200 + 空数组（run 没消失），由详情字段解释；`event_count` 表示当前仍保留的条数 |
| 前端 | `/runs/:id` 在 `events_pruned_at` 有值时显示「事件已过保留期被清理」，时间线/工具调用标为不可用，摘要、计量、失败归因与 `run.output` 最终回答照常展示 |
| 触发 | 后台每 6 小时（`ONCALL_RETENTION_INTERVAL_S`）扫一轮，单轮最多 10 批 × 200 行，跑满记 `retention_backlog_remaining` warning；`make prune` / `python -m app.cli prune --dry-run` 立即处理或先看候选（dry-run 只预览第一批，`--limit` 覆盖单批上限） |
| 回归 | `tests/test_retention.py`（策略 12 条）、store 契约新增 `_exercise_prune`（内存 + Postgres 共用）、`test_runs_api.py`（清理后详情/事件/列表）、`test_metrics_pg.py`（计量清理与汇总不变）、`test_config.py`（0 值启动期拒绝） |

验证：默认 **300 passed + 23 skipped**；带 Postgres **323 passed**（2026-11-10 本机
WSL2 + Docker 复跑）；前端 **55 tests / 11 files**；`ruff` / `ruff format --check` /
`mypy`（94 files）/ `tsc --noEmit` / `oxlint` / `oxfmt --check` 全绿，`pnpm build` 成功；
迁移 0010 已 `downgrade → upgrade` 往返，`alembic check` 无漂移；
`python -m app.cli prune --dry-run` 在开发库返回候选与截止时间。

重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`recall@5 100%`、`p95 81ms`，与基线一致
（保留策略不碰检索与提示词）。

已知边界：超过保留期的 run 只能看摘要，没有冷归档；清理任务没做性能基准（单批 200 场、
每轮 10 批、6 小时间隔是保守默认值，按 1–2 条计量/run 约 4000–8000 run/天）；
`model_calls` 删除后，超出窗口的区间成本明细不可再核对
（`runs` 汇总仍在）；角色撤销后的旧回答仍在 `runs.output`，run 级保留与内容回收未做。
详见 [ADR-0021](decisions/0021-data-retention.md)。

---

## W6 后补：回答内容回收（ADR-0022）

ADR-0019 的文档级可见性只管检索与预览，**已经产生的 run 不会重算**：`runs.output` 与
`message.completed.citations[].snippet` 里都是当时可见文档的正文；用户角色被撤销后，
旧回放、事件补拉、幂等重试与下一轮追问仍能读到这些内容。ADR-0021 的「待定」里记着这条，
这次补上。

卡点有两个，决定了不能只在事件里现取引用：事件默认 180 天后会被整场清理（ADR-0021），
清理过的 run 就再也没法重算；文档范围又随时可能被改窄或删除。所以引用快照必须落在
`runs` 上，判定必须是读时的。

| 事项 | 落地 |
|---|---|
| 引用快照 | `message.completed.citations[].document_id` 投影到 `runs.cited_document_ids`（JSONB，去重保序、上限 50），与 `output` 同一事务写；迁移 0011 从存量 `message.completed` 用 `jsonb_path_query` 回填 |
| 读时校验 | `app/runs/content.py`：引用文档**全部**当前可见才展示，任何一篇不可见（改窄或删除）就整场回收；`admin`（知识库所有者）不受限；没有引用时直接放行，不查知识库 |
| 覆盖路径 | 详情 `output=null` + `content_redacted=true`；事件接口 200 + 空数组；幂等重放 403 `CONTENT_REDACTED`；多轮历史剔除该轮（跨轮合并成一次批量查询） |
| 规则复用 | `KnowledgeStore.visible_document_ids`：Postgres 复用召回的 `_visibility_clause`，内存实现用 `is_visible`；同一张 (visibility × 角色) 矩阵在 `test_rag_acl.py` 与 `test_rag_pg.py` 两边断言 |
| 不改存储 | 回收是读时判定：可见范围改回去，旧回答自动恢复；不重扫、不改写事件、不做分布式任务 |
| 前端 | `/runs/:id` 用 `content_redacted` 显示「引用的文档已不可见」，隐藏回答与回放，摘要/计量/失败归因照常 |

验证：默认 **316 passed + 24 skipped**；带 Postgres **340 passed**（2026-11-10 本机
WSL2 + Docker 复跑）；前端 **56 tests / 11 files**；`ruff` / `ruff format --check` /
`mypy`（95 files）/ `tsc --noEmit` / `oxlint` / `oxfmt --check` 全绿，`pnpm build` 成功；
迁移 0011 已 `downgrade → upgrade` 往返，`alembic check` 无漂移；开发库回填 308/311 场 run。

重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`recall@5 100%`、`p95 81ms`，与基线一致
（回收只影响读回放，不碰检索与提示词）。

已知边界：**fail-closed**——重新上传会换 `document_id`，旧引用因此按不可见处理，正常维护
知识库可能隐藏一批旧回答；回收只覆盖知识库引用（CMDB/工单/用户输入不在范围），
回答流式中途断开的半截内容没有 `message.completed`、也就没有引用快照，不在回收范围；
按时间的正文保留在 ADR-0023 单独处理（两者正交：权限回收可恢复，时间清理不可逆）；
读详情/回放多一次 `kb_documents` 查询，没有延迟基准。详见
[ADR-0022](decisions/0022-run-content-visibility.md)。

---

## W6 后补：run 正文按时间保留（ADR-0023）

ADR-0021 补了事件与计量的执行者，但明确留下 `runs` 行：`input/output` 是产品数据，
「谁能看」由 ADR-0022 解决，「留多久」一直没答案。私有化现场问「用户的问题和回答留多久」，
只能回答「永久」。

卡点是正文在事件里也有一份（`message.delta` / `message.completed.text`）：只清 `runs`
不清事件，等于把正文留在事件表里继续被回放。所以清理必须**先事件、后正文**，
并且配置层强制正文保留期不短于事件保留期。

| 事项 | 落地 |
|---|---|
| 到期清空 | `runs.content_pruned_at`（迁移 0012）+ `RunStore.prune_contents`：终态且 `finished_at` 早于 `ONCALL_RUN_CONTENT_RETENTION_DAYS`（默认 180 天）的 run，`input` 置空串、`output` 置 NULL，同一事务写标记；`SELECT ... FOR UPDATE SKIP LOCKED` 分批 |
| 保留摘要 | 不删行、不动计量/失败归因/引用快照：运行列表、失败率、成本看板与 `model_calls` 对账照常 |
| 配置约束 | `ONCALL_RUN_CONTENT_RETENTION_DAYS < ONCALL_EVENT_RETENTION_DAYS` 启动期拒绝（事件里是同一段正文）；现场把事件保留期调到 180 天以上时要同步调大正文保留期，错误信息给出两种改法 |
| 读路径 | 详情 `input: ""`/`output: null` + `content_pruned_at`；幂等重放 `410 CONTENT_EXPIRED`；多轮历史按 `output` 非空自然剔除；`content_redacted` 短路为 false（过期优先于权限，也不再查知识库） |
| 索引 | `idx_runs_content_retention (finished_at) WHERE content_pruned_at IS NULL`：事件先清，清完的行掉出 `idx_runs_retention`，正文清理不能复用 |
| 执行顺序 | 事件 → 正文 → 计量；两个标记都幂等；CLI `prune` 输出新增 `content_before` / `content_runs` |
| 前端 | `/runs/:id` 用 `content_pruned_at` 显示「正文已过保留期，已清空且不可恢复」，与 ADR-0022 的「不可见、可恢复」分开表述 |

验证：默认 **330 passed + 24 skipped**；带 Postgres **354 passed**（2026-11-10 本机 WSL2 +
Docker 复跑）；前端 **56 tests / 11 files**；`ruff` / `ruff format --check` / `mypy`（95 files）/
`tsc --noEmit` / `oxlint` / `oxfmt --check` 全绿，`pnpm build` 成功；迁移 0012 已
`downgrade → upgrade` 往返，`alembic check` 无漂移；开发库 `prune --dry-run` 输出
`content_before` 与 `content_runs`；真实 Postgres 上跑通「造一场 run → 回填到 200 天前 →
`prune` → 详情 `input` 空 / `output` null / `content_pruned_at` 有值 → 同 `client_msg_id`
重放 410」。

重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`recall@5 100%`、`p95 83ms`，与基线一致
（正文清理只动保留策略，不碰检索与提示词）。

已知边界：正文清理**不可逆**（只能靠备份）；清理后该轮从多轮上下文消失；正文保留期不能
短于事件保留期，想更早删正文要连事件一起调；按用户/租户的差异化保留期与清理性能基线
仍未做。详见 [ADR-0023](decisions/0023-run-content-retention.md)。

---

## W6 后补：多轮评测（ADR-0024）

多轮上下文（ADR-0020）一直**有实现、没度量**：docs/08 §3.2 写着「多轮不在评测集里」，
ADR-0020 的「待定」也记着「需要先定义"指代解对"的口径」。改 `history.py`、检索参数或
提示词时，多轮没有回归信号。

难点是口径而不是用例数量：追问句（「那怎么办」）单独检索没有实词，命中文档既可能是
"用上了上下文"，也可能是"碰巧"（「那要等多久」单独就能命中《软件安装与权限申请流程》）。
所以判定要拆成**引用命中标注文档 + 空会话隔离对照**两步。

| 事项 | 落地 |
|---|---|
| 独立评测 | `app/eval/multiturn.py` + `multiturn_cases.yaml`，`make eval-multiturn`；9 条正例 + 1 条诊断项，只判最后一轮；setup 失败用例即失败；门槛 `coref_acc ≥ 85%`（诊断项不计入） |
| 隔离对照 | 同一句追问在空会话再跑一次，不得命中同一篇文档；否则判「隔离对照不成立」（假通过） |
| 用例约束 | 第 2 轮起必须被追问启发式识别（否则 loader 直接报错）；setup 轮次与正例必须标 `must_cite_docs`、拒答类只能进诊断项且只能判 `must_refuse`（防止把失败用例标成诊断绕开门槛）；同一轮不能既要求命中又要求拒答；只剩诊断项直接报错；追问句避开文档实词 |
| 发现的缺陷 | 三轮回合暴露 `context_query` 只拼紧邻上一句：第三句检索词里没有 VPN，召回为空。修复为按时间累积最近 3 轮用户问题（仍受 80 字预算），两轮/单轮行为不变 |
| 基线 | `docs/eval/multiturn-v1.md`：`coref_acc 100%（9/9）`、隔离对照 9/9、诊断 0/1（「那报销怎么走」被保修话题带偏，已知边界） |
| 回归 | `tests/test_multiturn_eval.py` 18 条 + `tests/test_history.py` 新增 3 条；主集 50 条不受影响 |

验证：默认 **351 passed + 24 skipped**；带 Postgres **375 passed**（2026-11-10 本机
WSL2 + Docker 复跑）；`ruff` / `ruff format --check`（153 files）/ `mypy`（96 files）通过；
迁移无变化。重跑 RAG 评测：**50/50**、`cite_acc 97.09%`、`recall@5 100%`、`p95 83ms`，
与基线一致（上下文链对单轮零影响）。

已知边界：样本内（9 条正例参与过启发式设计）；只覆盖被启发式判定为追问的句子；
文档级判定（不看段落）；mock 规则路径，真实模型收益未量化；「那 + 新话题」的稀释
仍未修（需要双检索/原句优先的单独决策）。详见
[ADR-0024](decisions/0024-multiturn-eval.md)。

---

## W6 后补：追问的原句优先（ADR-0025）

多轮评测（ADR-0024）留下一个诊断项失败：「公司笔记本整机保修几年」→「那报销怎么走」，
合并检索词后被上一轮的保修文档带偏，语料里其实有《差旅报销流程》。ADR-0024 的「待定」
记了三种修法（双检索 RRF / 原句优先 / 名词短语判定），共同顾虑是会影响主集召回与延迟。

难点是**判定**而不是拼接：长度分不开（「那报销怎么走」6 个字是新话题，「那要多久」
6 个字是追问），分数也分不开（单独检索时「那怎么申请」0.710 比「那报销怎么走」0.631
还高），而合并一定赢（旧话题的词更多，打印机文档 0.916 vs VPN 0.721）。

| 事项 | 落地 |
|---|---|
| 原句优先 | `retrieve` 对追问先按原句检索；`names_top_document` 成立就用原句结果（`context_query` 也记原句），否则再拼上文。原句检索异常按"点不出"处理，回落到合并查询 |
| 证据一 | 话题头（`history.topic_head`，疑问词之前那截）与第一名文档标题共享一个 ≥2 字词：「那报销」→《差旅报销流程》；「那怎么处理」的话题头只剩一个「那」，「处理」只是问法谓语 |
| 证据二 | 第一名比第二名（不同文档）高出 ≥ 0.10：有第二名的两条切换用例 0.21–0.32（另两条只有一篇文档），没点名新话题的追问只有 0.006–0.056（表见 `docs/eval/multiturn-v2.md`）；「那差旅怎么申请」0.018 是已知漏判 |
| 评测 | 新增 `shift_acc`（话题切换正确率）：命中新话题 + 不得引用上一轮话题；隔离对照方向相反（空会话必须命中所列文档，守住用例档位）。4 条切换 + 3 条守卫 + 1 条诊断，`shift_acc ≥ 85%` 与 `coref_acc` 并列 |
| 守卫 | 「那怎么申请」「那流程是什么」必须继续用上一轮上下文——只加切换用例的话，放宽判定就能全过，指标失去意义 |
| loader | shift 必须写 `must_not_cite_docs`、不能标 diagnostic；coref 不许写 `must_not_cite_docs`；没有 shift 用例直接报错（否则 `shift_acc` 是空指标） |

验证：默认 **366 passed + 24 skipped**；带 Postgres **390 passed**（2026-11-10 本机
WSL2 + Docker 复跑）；`ruff` / `ruff format --check`（153 files）/ `mypy`（96 files）通过；
迁移无变化；前端未改动。多轮评测：**`coref_acc 100%（12/12）`、隔离对照 12/12、
`shift_acc 100%（4/4）`、切换前提 4/4、诊断 0/1**。重跑 RAG 主集：**50/50**、
`cite_acc 97.09%`、`recall@5 100%`、`p95 77–79ms`（3 次单次运行；基线 81ms 是 3 轮均值，
同一量级），
单轮路径没有历史，指标不变。

已知边界：**没点名任何文档**的新话题（「那公司年会抽奖怎么规定」）仍会被上一轮稀释，
诊断项 0/1；**点名了但分差不够**的也会退化（「那差旅怎么申请」0.547 vs 0.530）。
要修得让模型改写查询（多一次调用，会改变 2 个 LLM 节点的基线），
列入待定。点不出具体文档的追问多一次检索（多一次向量化），真实嵌入服务下的延迟未做基准；
分差阈值 0.10 与语料相关，语料翻倍或换 reranker 后要重新标定。详见
[ADR-0025](decisions/0025-followup-original-first.md)。

---

## W6 后补：按用户日预算（ADR-0026）

ADR-0013 定了单 run 与当日全局两层预算，「待定」里留着「按租户/按用户日预算要不要做成表」。
缺口的后果很具体：全局额度花完后所有人一起停，一个大用户就能让全公司当天不能用；
反过来也没法只给某个人开额度。企业现场要的是"成本能落到人头、改额度不重启"。

难点在**账本语义**而不是表结构：预扣与结算必须落在同一个后端（ADR-0013 的老问题），
全局与个人是两笔预扣、不是一次原子操作，个人被拒时要把已经扣掉的全局额度还回去。

| 事项 | 落地 |
|---|---|
| 上限来源 | `ONCALL_USER_DAILY_BUDGET_CNY`（默认 0 = 不限）为默认值；`user_budgets`（迁移 0013）按用户覆盖；`0` 是显式不限，`DELETE` 才回默认值 |
| 读取 | `UserBudgetPolicy`：整表读进 2s 缓存（与 ADR-0014 同一种取舍）；库故障保留上一份快照、不让聊天 500；管理页要求读真实值 |
| 账本 | `UserBudgetLedger`（内存 / Redis）：key 带 `user_id` + UTC 日，复用全局账本的 Lua，上限每次传入（覆盖随时可改） |
| 闸门 | 网关顺序：单 run 检查 → 全局预扣 → 个人预扣 → 调 provider；个人不足时先把全局预扣按 0 结算再失败；provider 失败时两笔都按 0 结算 |
| 接口 | `GET/PUT/DELETE /admin/budgets[/{user_id}]`（admin）；PUT 回读一次返回库里的 `updated_at`；`daily_cents` 0–1,000,000 |
| 展示 | 成本页新增「个人日预算」卡片；花费仍以 `model_calls` 为真相源，账本只做闸门 |

验证：默认 **390 passed + 27 skipped**；带 Postgres + Redis **417 passed**（2026-11-11 本机
WSL2 + Docker 复跑）；`ruff` / `ruff format --check`（147 files）/ `mypy app`（102 files）通过；
迁移 0013 已 `upgrade → check → downgrade 0012 → upgrade` 往返，`alembic check` 无漂移；
前端 `tsc --noEmit` / `oxlint` / `oxfmt --check` 通过、**58 tests / 11 files**、
`pnpm build` 成功。检索与提示词未改：主集 **50/50**、`cite_acc 97.09%`、`recall@5 100%`、
`p95 78ms`；未动 `history.py` 与检索参数，多轮基线重跑一次确认未变（`coref 12/12`、
隔离对照 12/12、`shift 4/4`、诊断 0/1）。

已知边界：没有租户/部门维度（`Identity` 只有 `user_id` + `roles`，等接 IdP）；个人账本从
配置生效后的第一次调用开始累计，当天此前已花的钱不计入额度（`model_calls` 有全量数据）；
被拦下是 `run.failed(BUDGET_EXCEEDED)` 而不是 429（429 只用于请求限流）；mock 模式不经过
网关，个人预算不生效；全局与个人是两笔独立预扣，进程崩在中间会留下全局预留——与
ADR-0013 已知的"预扣泄漏"同类，日切自愈、偏保守。详见
[ADR-0026](decisions/0026-user-daily-budget.md)。预扣泄漏的观测与个人「已用/上限」的展示
在 [ADR-0028](decisions/0028-budget-observability.md) 里补齐。

---

## W6 后补：审批快照与过期授权（ADR-0027）

docs/02 §4 的保留表里，`approvals / approval_grants` 一直写着「不清理，保留期未定」，
ADR-0021 的「待定」也记着同一件事。缺口的后果不是「行多」，而是**同一段内容有两个寿命**：
ADR-0023 按 180 天清掉 `runs.input/output` 与事件，但 `approvals.state` 里还留着挂起瞬间的
用户问题、检索命中与工具结果，永久可读；`approval_grants` 过期后也一直留着。

难点是这两张表混了两类数据：决议（谁、何时、结论、理由、参数）是治理证据，应该长期保留；
`state` 是执行工作副本，只服务「审批通过后恢复执行」，寿命应该跟内容走。

| 事项 | 落地 |
|---|---|
| 快照 | `approvals.state` 清空为 `{}`：只清 `status != 'pending'` 且 `resolved_at` 早于 `ONCALL_RUN_CONTENT_RETENTION_DAYS` 的行；复用正文保留期，不新增环境变量；挂起的审批永不清理 |
| 决议 | `args` / `risk_level` / `status` / `requested_by` / `resolved_by` / `reason` / `scope` / `resolved_at` 全部保留；接口本来就不返回 `state`，无可见变化 |
| 无迁移 | `{}` 不是合法快照，清空即回收标记；幂等，不需要新列或索引（schema 仍到 0013） |
| 授权 | `approval_grants` 中 `expires_at < now` 的行删除；过期授权本来就不再生效，审计在 `approvals` 的 `scope='session'` 决议行里（`approval.resolved` 事件随 run 事件按 ADR-0021 到期删除） |
| 执行者 | `RetentionSweeper` 两个新步骤，顺序「事件 → 正文 → 审批快照 → 过期授权 → 计量」；收手条件包含新计数，只剩快照积压时单轮仍继续取批 |
| 可观测 | `prune` CLI JSON 增加 `approval_snapshots` / `approval_grants`（dry-run 给候选数）；后台日志同名字段 |

验证：默认 **395 passed + 28 skipped**；接真实 Postgres（`pgserver` 临时实例，PostgreSQL 16.2 +
pgvector）后 **422 passed + 1 skipped**（本机没有 Redis，账本往返用例按既有条件跳过）；
`ruff` / `ruff format --check`（162 files）/ `mypy app`（102 files）通过；空库
`alembic upgrade head` 一次到 0013（本轮无新迁移）；`prune --dry-run` 输出
`approval_snapshots` / `approval_grants`，真实清理后快照为空、参数与理由保留；前端未改动。
检索、提示词、多轮判定均未改，未重跑评测。

已知边界：超过保留期的审批仍可查参数与决议，但**不能再从快照恢复执行**（这只发生在决议前）；
决议行永久保留，没有冷归档；快照按 `resolved_at` 计时、正文按 `finished_at` 计时，
前者不晚于后者，差的是一次恢复执行的耗时；
审批表很小、没有在真实体量上量过清理性能；不按人删审批（数据主体请求等接 IdP 后再做）。
详见 [ADR-0027](decisions/0027-approval-snapshot-retention.md)。

---

## W6 后补：预算可观测性（ADR-0028）

ADR-0026 把个人日预算做成了闸门，但它的两个「待定」都没有出口：预扣泄漏（进程崩在
`reserve` 与 `settle` 之间）只有 `budget_reserve_leaked` warning 日志；成本页只有配置
（默认值与覆盖表），看不到某个人今天用了多少、还剩多少。后果是账本与成本看板对不上时
没人能解释，预扣卡住也只能翻日志。

难点是三个口径不能混：配置回答「应该花多少」，账本回答「闸门现在扣了多少（含未结算）」，
成本看板回答「已经落库的实际花费」。报表必须说明自己是哪一个。

| 事项 | 落地 |
|---|---|
| 快照 | 两本账加只读 `snapshot()`；`LedgerSnapshot(spent_cents, reservations)`，年龄在读取时计算 |
| 时间戳 | 预扣时间写进同一个 reservations hash 的 `<token>:ts`，结算时同时删；旧副本不写 ts → 年龄未知、不报 stale；不新增 key，滚动升级兼容 |
| 用户枚举 | 当日集合 `oncall:budget:users:{day}` 在 reserve 的 Lua 里 `SADD`，避免 SCAN 误匹配 `...:reservations:*` |
| 判据 | `RESERVATION_STALE_S=300`（模型超时 20s 的 15 倍）固定，不加环境变量；只提示，不自动回冲 |
| 接口 | `GET /admin/budgets/usage`（admin）：全局与按用户的已用、未结算笔数/金额、最老年龄；只读账本，故障 503 `LEDGER_UNAVAILABLE` 不降级 |
| 管理页 | 预算表合并配置与账本：用户 / 今日已用 / 日上限 / 剩余 / 来源 / 修改人；未知花费显示「—」而不是 0；全局摘要显示卡住的预扣 |

验证：默认 **402 passed + 30 skipped**；设 `ONCALL_TEST_REDIS_URL` 后 **405 passed +
27 skipped**，再加临时 Postgres 为 **432 passed**。`ruff check` / `ruff format --check`
（164 files）/ `mypy app`（103 files）通过；前端 `tsc --noEmit` / `oxlint` /
`oxfmt --check` 通过、**60 tests / 12 files**、`pnpm build` 成功。本轮没有 SQL/迁移变化
（schema 仍到 0013）；检索、提示词与多轮判定未改，未重跑评测。

已知边界：报表是当前 UTC 日的采样，没有历史趋势与自动对账；旧格式预扣（无 ts）年龄未知，
`oldest_age_s` 为 null、不计 stale，日切自愈；按租户聚合与 ADR-0026 同属待 IdP 的一类；
stale 阈值固定 300 秒。详见 [ADR-0028](decisions/0028-budget-observability.md)。

---

## W6 后补：工单自助查询（ADR-0029）

`docs/06` §8.3 从 v1 起就列了 `query_tickets`，但一直以「避免先写假工具」为由没注册。
现在 `tickets` 表已经是审批通过后的真实落库数据，缺的只是「查自己那张单」的入口：
用户问「我的工单到哪了」时，此前只能检索到「如何报修」，或者被 `报修` 关键词误判成
要再开一张单。

| 事项 | 落地 |
|---|---|
| 工具 | `query_tickets(status?, limit?)`：读、2000ms、所有登录用户、`inject_identity=True`；`limit` 1–20 默认 5，`status` 枚举四态 |
| 边界 | requester 由治理层注入，schema 不含身份字段；仓储层只查 `requester = 当前用户`，按 `created_at DESC, id DESC` 取最近 N 条 |
| 意图 | 不新增意图：状态问法（「我的工单 / 工单进度 / 处理到哪 / 修好了吗」等）保持 `knowledge`，`needs_model` 排除，分类阶段不再花模型调用（真实模式 `plan` 仍会调一次，规则计划兜底） |
| 写操作 | 「我报修的…」「开单了…」不再触发 `create_ticket`；含「开单 / 帮我申请 / 提交申请 / 申请开通 / 帮我报修 / 要报修」时仍优先按写操作走（R10） |
| 计划 | `rule_plan` 在写操作之后加 `query_tickets` 分支，mock/降级路径可用；真实模式模型可直接选 |
| 回答 | `finalize` 以工单表为准：有单列单号/状态/优先级/标题/日期，空说「没有查到」，失败说「暂时没查到」；不拼知识库引用、不落拒答 |
| 数据 | 工具结果补 `created_at` / `resolved_at`（ISO）；列本来就有，**无迁移**，`requester` 暂不加索引 |

验证：默认 **413 passed + 31 skipped**；临时 Postgres 下 **441 passed + 3 skipped**
（跳过的 3 条都是 Redis 账本/快照用例，本机未启动 Redis）。`ruff check` / `ruff format --check`（166 files）/
`mypy app`（103 files）通过；分类评测 **50/50**（规则改动未影响标注集）；前端未改、
仍 **60 tests / 12 files**。检索/提示词/多轮历史未改，未重跑 RAG 与多轮评测。

已知边界：只回答最近 N 张摘要，没有工单详情/分页/时间范围；IT 支持查他人需要新的权限。后补：单条详情见 ADR-0038，状态/优先级/分类/资产/UTC 日期/关键词过滤见 ADR-0154/0162/0163/0165/0175/0182；分页仍未做。
模型；状态中文映射目前写死在 `finalize`；规则关键词仍可能误伤（如「报修进度怎么查」）。
详见 [ADR-0029](decisions/0029-ticket-self-service-query.md)。

---

## W6 后补：会话列表与历史会话继续（ADR-0030）

`docs/07` §5 从 W4 起就写着「未实现：会话列表与消息虚拟滚动；v1 只有当前会话——刷新页面
即新会话」。这带来一个真实的体验缺口：用户上午开的单，下午刷新就找不到那段对话了。
底层数据其实一直都在——`runs.session_id` 与 `idx_runs_user_session_time` 早在 ADR-0020
就存在，缺的只是一个聚合视图和入口。

| 事项 | 落地 |
|---|---|
| 数据 | **不建 sessions 表**：按 `runs.session_id` 投影，`min/max(started_at)` + `count(*)`；会话随 run 生命周期存在，无清理任务、**无迁移** |
| 接口 | `GET /sessions?limit=20`：只读本人、按最近活动倒序（同刻按 `session_id` 倒序）、`next_cursor` 固定 null；`GET /runs?session_id=` 取该会话的 run |
| 标题 | 取**最早一条非空 `input`**，压成单行截 60；正文按 ADR-0023 清空后 title 为 null，前端显示「无标题」，会话不消失 |
| 前端 | `SessionList` 左侧栏（新会话 + 最近会话）；点开先取最近 20 条 run，再并发取详情，`transcriptMessages` 拼只读对话 |
| 占位 | 正文过期 →「正文已过保留期」；引用回收 →「文档已不可见」；未结束 / 失败各有说明；不回放工具与审批卡片 |
| 继续 | `switchSession` 换 `session_id` 并灌入历史消息；后续 `/chat/stream` 沿用该 ID，服务端按 ADR-0020 续上下文 |
| 边界 | 不落 localStorage（多设备/保留清理以服务端为准）；不做虚拟滚动、分页、重命名、删除 |

验证：默认 **419 passed + 31 skipped**；临时 Postgres 下 **447 passed + 3 skipped**；
`ruff check` / `ruff format --check`（167 files）/ `mypy app`（103 files）通过；前端
`tsc --noEmit`、**63 tests / 13 files**、`oxlint` 0/0、`oxfmt --check`（69 files）、
`pnpm build` 成功。无 SQL/迁移变化（schema 仍 0013）；检索/提示词/多轮历史未改，
未重跑 RAG 与多轮评测。

已知边界：只展示最近 20 个会话与每个会话最近 20 轮；更早的轮次、会话翻页、重命名/删除
都未做；只读 transcript 不回放工具结果与审批卡片；刷新后不自动恢复上一次会话（需手动点）；
没有管理员的跨用户审计入口。详见 [ADR-0030](decisions/0030-session-list.md)。

---

## W6 后补：历史引用回放（ADR-0031）

ADR-0030 的历史会话只有两段文字，引用角标没有还原——完整引用在
`message.completed.citations` 事件里，而事件 180 天后会被 ADR-0021 清掉；
`runs.cited_document_ids` 又只有文档 id，不足以还原角标。这一轮把引用快照落到
`runs`，让回看也能溯源。

| 事项 | 落地 |
|---|---|
| 写入 | `message.completed` 投影时同时写 `runs.citations`（JSONB）：只保留 `chunk_id`/`document_id`/`ord`/`title`/`heading`/`snippet`/`page`，类型不对退回默认值，无 `document_id` 跳过，文本字段截断（200/500），最多 50 条；空数组=明确无引用 |
| 读取 | `GET /runs/{id}` 返回 `citations`；仅在 `output` 可见且正文未过期时；`output` 缺失、`content_redacted` 或 `content_pruned_at` 非空时返回 `[]` |
| 保留 | 正文按 ADR-0023 清空时引用快照一起置空；`cited_document_ids` 不清（权限回收仍用）；迁移前历史 run 不回填 |
| 前端 | `transcriptMessages` 只在回答可见时挂引用，复用现有角标与 `CitationPreviewDialog`；预览仍按当前角色校验，fail-closed |
| 迁移 | `0014`：`runs.citations JSONB NOT NULL DEFAULT '[]'`，不建索引；`downgrade` 删列 |

> 后来 [ADR-0042](decisions/0042-citation-backfill.md) 补了 opt-in 的 `backfill-citations`，
> 此段「迁移前历史 run 不回填」保留当时口径。

验证：默认 **422 passed + 31 skipped**；临时 Postgres 下 **450 passed + 3 skipped**，
`alembic upgrade head` → `check` → `downgrade 0013` → `upgrade head` 往返无漂移；
`ruff check` / `ruff format --check`（169 files）/ `mypy app`（103 files）通过；前端
`tsc --noEmit`、**63 tests / 13 files**、`oxlint` 0/0、`oxfmt --check`（69 files）。检索、
提示词、多轮判定未改，未重跑 RAG / 分类 / 多轮评测。

已知边界：迁移前的历史 run 没有引用快照，打开时无角标；引用片段 180 天后随正文消失，
只留 `cited_document_ids`；仍不支持单条引用级权限（一篇不可见就整场回收，ADR-0022）；
不回放工具结果与审批卡片。详见 [ADR-0031](decisions/0031-run-citations-replay.md)。

---

## W6 后补：PDF 解析子进程隔离（ADR-0032）

`docs/09` 安全清单从 W6 起挂着一句「PDF 解析目前在 API 进程内，子进程隔离尚未实现」。
上传接口早就有类型/大小限制，解析也放在 `asyncio.to_thread` 里，但线程只防阻塞、不防
崩溃：`pypdf` / PyMuPDF 解析畸形 PDF 时段错误、死循环或吃光内存，都会带走 API 进程。

| 事项 | 落地 |
|---|---|
| 隔离 | `.pdf` 走 `parse_pdf_isolated()`，用 `multiprocessing.get_context("spawn")`；PyMuPDF 优先 / pypdf 兜底的逻辑原样搬进子进程 |
| 超时 | `PDF_PARSE_TIMEOUT_S = 60.0`；超时先 `terminate()`，2 秒不退再 `kill()`；转成 `ParseError` → 上传接口 422 |
| 错误 | 子进程里的 `ParseError` 消息原样带回；其他异常带类型名；EOF 报「进程异常退出」；不把 traceback 暴露给上传者 |
| 清理 | 子进程 `daemon=True`；成功/失败/超时都在 `finally` 里 join，必要时终止；管道两端显式关闭 |
| 不变 | 上传接口、10MB 限制、422 文案、扫描件拒绝都不变；`KnowledgeBase.index_bytes` 仍在线程池里调用解析 |
| 不做 | 内存 `rlimit`（Windows 无对应实现）、常驻 worker 池、超时环境变量、并发解析闸门；这是故障隔离，不是安全沙箱 |

验证：默认 **425 passed + 31 skipped**；临时 Postgres 下 **453 passed + 3 skipped**；
再加 Redis **456 passed**。`ruff check` / `ruff format --check`（171 files）/
`mypy app`（104 files）通过；前端未改，仍 **63 tests / 13 files**。新增
`server/tests/test_rag_pdf_isolation.py` 3 条；检索、提示词、多轮判定未改，未重跑评测。
启动开销实测：本机 Windows、1 页文本 PDF、预热后 5 次中位数 **0.303 秒**
（同文件进程内解析 0.0006 秒，仅作对照；Linux 与大文件未测）。

已知边界：60 秒是常量，慢机器上的大 PDF 可能被误杀；子进程继承环境变量与文件系统权限；
并发上传会并发出多个解析进程；仍不做 OCR。详见
[ADR-0032](decisions/0032-pdf-parse-subprocess.md)。

---

## W6 后补：会话列表与历史轮次分页（ADR-0033）

ADR-0030 的会话列表第一版留了两个「取不到」：`GET /sessions` 只能看最近 20 个会话，
打开历史会话只取最近 20 条 run，更早的轮次没有入口。`docs/07` 也一直注明虚拟滚动未做；
这次补的是数据分页，不是渲染。

| 事项 | 落地 |
|---|---|
| 会话列表 | `GET /sessions` 加 keyset 游标：`(updated_at, session_id)` 倒序，`next_cursor` 只在取满时返回；游标是 base64url(JSON)，非法返回 400 `INVALID_CURSOR` |
| 查询 | `RunStore.list_sessions` 增加 `before_updated_at` / `before_session_id`；Postgres 用聚合后的 `HAVING`（`max(started_at)` 与 `session_id` 比较），复用现有 `idx_runs_user_session_time` 的 `user_id` 前缀 |
| 会话内历史 | 复用 `/runs` 已有的 `(started_at, run_id)` 游标；`GET /runs?session_id=...&cursor=...` 翻更早轮次 |
| 前端 | 会话栏底部「加载更多会话」；消息区顶部「加载更早的对话」，把旧轮次 `prependHistory` 到现有消息前，不换 `session_id` |
| 一致性 | 翻页期间新 run 会把会话移到前面，可能重复/跳过一页；刷新即重置，不承诺快照一致性 |
| 数据/契约 | 无新表、无索引、无迁移；`/sessions` 与 `/runs` 的 `next_cursor` 形状一致；重命名/删除/搜索/虚拟滚动仍不做 |

验证：默认 **428 passed + 31 skipped**；真实 Postgres **456 passed + 3 skipped**；
再加 Redis **459 passed**。`ruff check` / `ruff format --check`（171 files）/
`mypy app`（104 files）通过；前端 `tsc`、**64 tests / 13 files**、`oxlint` 0/0、
`oxfmt --check` 69 files、`pnpm build` 成功。新增 `tests/test_sessions_api.py` 3 条与
`_exercise_sessions` 的 keyset 断言；检索、提示词、多轮判定未改，未重跑评测。

已知边界：翻页不保证稳定快照；每会话首屏仍只取 20 轮，更早要手动点；没有会话搜索/
重命名/删除（会话搜索后来由 [ADR-0039](decisions/0039-session-search.md) 补上，此段保留
当时口径）；长会话仍直接渲染，虚拟滚动未做。详见
[ADR-0033](decisions/0033-session-history-pagination.md)。

---

## W6 后补：资产查询接表（ADR-0034）

`docs/06` §8.3 从 W1 起就挂着「`query_cmdb` 仍是进程内假数据」，迁移 `0003` 的注释也写着
「W3 让工具真正查表」。但 W2 的 seed 早就把 200 条资产写进了 `assets` 表，
`tickets.asset_id` 还外键引用它——Agent 却只认识 `u_102` / `u_205` 各一台演示设备。
旧实现还把 `owner_id` 放进工具参数，等于让模型决定查谁（R9 隐患）。

| 事项 | 落地 |
|---|---|
| 仓储 | 新增 `app/tools/assets.py`：`AssetRepository.list_for_owner(owner_id, asset_id?, limit=20)`；内存实现带最小 `DEMO_ASSETS`，Postgres 实现读 `assets` 表 |
| 身份 | `query_cmdb` schema 只保留可选 `asset_id`，`owner_id` 删除，`inject_identity=True` 由 `ToolGuard` 注入；模型传身份字段会在 `validate_args` 被拒 |
| 计划 | `rule_plan` 资产分支 `args={}`；`_calls_from_text` 不再补 `owner_id`；`prompts/plan.md` 示例同步改为 `args: {}` |
| 结果 | 返回 `{"assets": [...], "count": N}`；空列表是合法结果（不是 `not_found`），最多 20 台、按资产号升序 |
| 回答 | `finalize` 支持 1 台 / 2–3 台 / >3 台；空结果说「没有查到资产记录」，工具失败仍说「数据可能过期」 |
| 数据 | **无迁移**：`assets` 表早已存在；`owner_id` 暂不加索引（200 条 seed 可接受；后由 ADR-0156 补上） |

验证：默认 **433 passed + 32 skipped**；临时 Postgres 下 **462 passed + 3 skipped**；
再加 Redis 为 **465 passed**（45.12s）。
`ruff check` / `ruff format --check`（174 files）/ `mypy app`（105 files）通过；前端未改，
仍 **64 tests / 13 files**。新增 `tests/test_assets.py` 3 条与 `tests/test_assets_pg.py` 1 条；
检索/提示词/多轮历史未改，未重跑 RAG 与多轮评测。

已知边界：只按 owner 查、最多 20 台，没有分页/搜索；`type`/`status` 仍是库里字符串直出；
CMDB 增量同步、共享设备、离职转移与 IT 代查都未做；换真实 CMDB 只替换 repository。
详见 [ADR-0034](decisions/0034-cmdb-assets-table.md)。

---

## W6 后补：历史会话运行过程回放（ADR-0035）

ADR-0030/0031 让历史会话能回看问题、回答与引用角标，但刷新后这一轮调了什么工具、
参数是什么、有没有走审批、批没批，全都看不到。实时对话里这些卡片由 SSE 事件驱动，
历史 transcript 只还原了 `input` / `output`。事件表本来就有记录（ADR-0021 保留 180 天），
缺的是一个只读、字段收敛的投影。

| 事项 | 落地 |
|---|---|
| 数据 | 从 `tool.call` / `tool.result` / `approval.required` / `approval.resolved` 投影；步骤与 `message.delta` 不进入；事件仍是唯一真相，**无迁移、无新表** |
| 合并 | 工具按 `call_id`、审批按 `approval_id` 合并；孤儿结果/决议忽略，不造没有入参的假卡片 |
| 可见性 | 与回答对齐：正文被回收、正文过期或事件已清理时 `timeline_available=false`，明确「过程无法回看」 |
| 治理 | 审批卡不返回 `resolved_by` / `scope`；历史过程只读，不提供重试/批准/拒绝 |
| 上限 | 最多 20 项，超出时 `timeline_truncated=true`；读取事件上限 500 条 |
| 前端 | 历史回答下加「运行过程」`<details>`（工具参数/结果、审批状态/理由），默认收起 |
| 接口 | `GET /runs/{id}` 新增 `timeline`、`timeline_available`、`timeline_truncated`；列表接口不返回 |

验证：默认 **438 passed + 32 skipped**；真实 Postgres 下 **467 passed + 3 skipped**，
再加 Redis 为 **470 passed**；
`ruff check` / `ruff format --check`（176 files）/ `mypy app`（106 files）通过；
前端 `tsc`、**65 tests / 13 files**、`oxlint`、`oxfmt --check`、`build` 通过。
新增 `tests/test_run_timeline.py` 4 条与详情接口的回放/清理断言；检索、提示词、多轮历史
未改，未重跑 RAG 与多轮评测。

已知边界：历史打开仍是「每个 run 一次详情 + 一次事件查询」，20 轮即 20+20 次服务端查询
（批量详情后来由 ADR-0036 补上，此段保留当时口径）；单条工具结果没有字节上限（按 20 项截断）；普通用户看不到审批人；
事件清理后过程随正文一起消失。详见 [ADR-0035](decisions/0035-run-timeline-replay.md)。

---

## W6 后补：批量会话详情（ADR-0036）

打开一个 20 轮的历史会话，前端此前要发 1 次会话列表 + 20 次 run 详情，共 21 次请求；
每条详情在服务端还要各查一次事件与引用可见性，轮次越多越慢。「加载更早」再来一轮。
数据与接口都没错，缺的是面向**历史会话**的读模型：
把一页 run 的正文、引用与运行过程一次返回，可见性与事件在服务端批量判定。

| 事项 | 落地 |
|---|---|
| 接口 | 新增 `GET /sessions/{session_id}/runs`，一页返回 `input/output/content_redacted/citations/timeline/timeline_available/timeline_truncated` |
| 分页 | 与 `/runs` 共用 keyset 游标 `(started_at, run_id)`，`limit` 1–50 默认 20，按时间倒序 |
| 可见性 | 整页 `cited_document_ids` 合并成一次知识库查询；被回收的 run 只影响自己 |
| 事件 | 只给「回答可见且事件未清理」的 run 取事件；Postgres 用窗口函数一次取回 |
| 404 | 无游标且查不到 run 时返回 404（不区分不存在/别人的会话）；游标越界返回 200 空页 |
| 字段 | 不含 `model_calls`（历史 transcript 不需要）；需要计量时仍走单条详情 |
| 前端 | 打开会话与加载更早各一次请求；`historyRequest` 竞态 token 不变 |
| 迁移 | **无**：仍然从 `runs` 与 `run_events` 投影，没有 `sessions` 表 |

验证：默认 **445 passed + 32 skipped**；真实 Postgres 下 **474 passed + 3 skipped**，
再加 Redis 为 **477 passed**；`ruff check` / `ruff format --check`（176 files）/
`mypy app`（106 files）通过；前端 `tsc`、**65 tests / 13 files**、`oxlint`、`oxfmt --check`、
`build` 通过。检索、提示词与多轮历史未改，未重跑评测。

已知边界：仍按游标翻页，没有「跳到某一轮」；批量响应可能达数百 KB，单条 run 没有
字节上限；不能按状态过滤或只取摘要；会话不存在时与单条详情一样返回 404。
详见 [ADR-0036](decisions/0036-session-detail-batch.md)。

---

## W6 后补：工具配置变更历史（ADR-0037）

`tool_settings` 只留最后修改人和最后修改时间。管理页收紧角色、禁用工具之后，没有人能
按工具回答「上周三谁把 `create_ticket` 从所有用户改成仅管理员」——结构化日志有保留期、
不可查询，`updated_by` 也只剩最后一人。ADR-0014 的待定里一直记着这张历史表。

| 事项 | 落地 |
|---|---|
| 表 | 新增 `tool_setting_changes`（工具名、操作人、时间、来源、`before`/`after` JSONB），索引 `(tool_name, changed_at DESC)`；迁移 `0015` |
| 粒度 | 每个真正变化的工具一行；无变化的 PATCH / 矩阵保存不落行 |
| 原子性 | 与 `tool_settings` 写入同一事务；历史写失败则配置一起回滚 |
| 来源 | `source=tool`（PATCH 启用开关）/ `matrix`（权限矩阵整表保存）；同一批矩阵变更按工具各一行 |
| 快照 | `before`/`after` 存完整覆盖 `{enabled, roles}`；`null` = 没有覆盖、继承代码默认，删除覆盖也留记录 |
| 接口 | `GET /admin/tools/{name}/history?limit=20`：admin-only、倒序、最多 100；未知工具 404，库不可用 503 |
| 管理页 | ToolsPage 每行「历史」打开 Dialog，显示时间、操作人、来源、`before → after`；不提供回滚按钮 |
| 保留 | v1 长期保留，不并入 run 事件/审批快照的清理；历史增长与管理员操作次数同阶 |

验证：默认 **454 passed + 34 skipped**；真实 Postgres 下 **485 passed + 3 skipped**，
再加 Redis 为 **488 passed**；迁移 `0015` 在空库 `upgrade → check → downgrade 0014 →
upgrade` 往返无漂移；`ruff check` / `mypy app`（106 files）通过；前端 `tsc`、
**65 tests / 13 files**、`oxlint`、`oxfmt --check` 通过。检索、提示词与多轮历史未改。

已知边界：`changed_by` 是 JWT `sub`，没有姓名/部门目录；矩阵一次保存没有 batch id，
只能按工具逐条看；没有保留期/冷归档、导出、时间范围筛选与回滚按钮；直接改数据库不会
留下可信的应用层记录。详见 [ADR-0037](decisions/0037-tool-setting-history.md)。

---

## W6 后补：工单详情查询（ADR-0038）

ADR-0029 只回答「最近 N 张的摘要」：用户从回答里拿到单号后追问「这张单什么情况」，
智能体只能再列一遍标题。描述、处理人、创建/解决时间都在 `tickets` 表里，缺的只是
一个按身份过滤的单条入口；分页仍不做；时间范围后由 ADR-0175 补上。

| 事项 | 落地 |
|---|---|
| 工具 | `query_tickets` 增加可选 `ticket_id`（schema pattern `^[Tt][Cc][Kk]-[0-9A-Fa-f]{8}$`，handler 再按 `TCK-[0-9A-F]{8}` 兜底）；传了就查单条，否则仍列表 |
| 身份 | 仓储新增 `get_for_requester`，`id` 与 `requester` 同时匹配；不是本人的单返回 `None`，工具不区分「不存在」与「不是你的」 |
| 空结果 | `{"ticket": null}` 是合法结果，不重试、不落 `tool.failed`；回答统一说「你名下没有查到工单 X」 |
| 意图 | 原句出现单号即视为查单，仍保持 `knowledge`（不新增 intent、不动分类评测），`needs_model` 排除 |
| 计划 | 规则计划提取单号放进 `args`；模型传小写单号也能过 schema，工具再转大写 |
| 回答 | `finalize` 用表数据直答：单号/状态/优先级/标题、描述（表里有才展示，截 200 字）、处理人、创建/解决日期；不拼知识库引用 |
| 数据 | `tickets` 字段已齐，**无迁移**；IT 查他人、分页、筛选仍不做 |

验证：默认 **457 passed + 34 skipped**；真实 Postgres **488 passed + 3 skipped**，
再加 Redis **491 passed**（既有 PG 用例补了 `get_for_requester` 与 description/assignee
断言，未新增测试函数）；`ruff check`、`ruff format --check`（179 files）、`mypy app`
（106 files）通过；前端未改，仍 **65 tests / 13 files**。无迁移，检索/提示词/多轮历史未改。

已知边界：只查本人、只能按单号精确查；描述最多展示 200 字，且只展示 `tickets` 表里已有的值
（当时 `create_ticket` 不收集 description，自建单没有「问题」行；后由
[ADR-0148](decisions/0148-create-ticket-description.md) 补上）；状态中文映射仍写死在
`finalize`；单号可枚举但被 requester 过滤挡住；编辑/关闭工单属写操作，未设计。
详见 [ADR-0038](decisions/0038-ticket-detail.md)。

---

## W6 后补：会话列表按标题搜索（ADR-0039）

会话列表此前只有翻页；会话一多，只能一页页找。ADR-0033 的待定里列着「会话搜索」，
README 也明确写了没有。本轮把范围收窄到**投影标题**：只搜本人、最早一条非空问题、
大小写不敏感子串，不碰回答正文、工具结果与审批理由。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /sessions?q=`：`q` 1–100 字符，裁掉首尾空白，空串按无搜索；非法长度 422 |
| 范围 | 只搜本人会话的投影标题（`runs` 最早非空 `input`），不搜正文/工具结果/审批理由；没有管理员旁路 |
| 匹配 | 大小写不敏感子串；搜索首条问题的完整原文（列表标题仍截 60 字符，第 60 字后的关键词能命中但看不到）；标题被正文保留期清空后（`title=null`）搜不到 |
| 分页 | 与 ADR-0033 的 keyset 游标共用：先过滤再排序，翻页期间新 run 仍可能重复/跳过；游标语义、400/404/503 不变 |
| SQL | Postgres 先 `row_number()` 取每个会话首个非空 `input`，再 `strpos(lower(input), lower(q)) > 0`；`%`/`_` 按字面量，不是通配符 |
| 前端 | 侧栏搜索框回车/按钮才提交（不做每击键请求）；清空后提交恢复完整列表；空态区分「没有匹配」与「还没有历史会话」 |
| 数据 | 无新表、无新索引、**无迁移**；沿用 `idx_runs_user_session_time` |

验证：默认 **459 passed + 34 skipped**；真实 Postgres **490 passed + 3 skipped**；
再加 Redis **493 passed**。`ruff check` / `ruff format --check`（179 files）/
`mypy app`（106 files）通过；前端 **65 tests / 13 files**、`oxlint` 0/0、`oxfmt --check`
70 files、`pnpm build` 通过。无迁移；检索参数/提示词/多轮历史未改，未重跑评测。

已知边界：只搜标题，内容相关但标题不含关键词的会话搜不到；没有相关性排序、高亮、
多关键词、搜索历史；搜索与翻页共用游标，翻页期间仍可能重复/跳过；重命名/删除/虚拟滚动
未做。详见 [ADR-0039](decisions/0039-session-search.md)。
（重命名后来由 ADR-0040 补上，此段保留当时口径；删除仍未做。）

---

## W6 后补：会话重命名（ADR-0040）

会话标题一直取最早一条用户问题；问过「打印机离线」的会话过两天很难从侧栏认出来。
不能改 `runs.input`（原话是事件证据），也不能放浏览器本地存储（多设备丢），
更不值得为显示名新建一张带生命周期的 `sessions` 表。本轮加一张旁挂的标题表，
只存用户改过的显示名。

| 事项 | 落地 |
|---|---|
| 数据 | `session_titles`：`(user_id, session_id)` 复合主键、`title` 最多 60、`updated_at`；无外键、无额外索引；迁移 `0016` |
| 显示 | 自定义标题优先，否则回退最早一条非空 `input`；都没有则 `null`（前端显示「无标题」，会话保留） |
| 搜索 | `q` 同时匹配自定义标题与首条问题：改名后新旧关键词都能命中；正文被清空且没改过名时仍搜不到 |
| 接口 | `PATCH /sessions/{session_id}`，body `{"title": string | null}`；裁空白、1–60 字符、空串 422、`null` 恢复默认、成功 204、别人/不存在 404、503 不降级 |
| 前端 | 侧栏行内编辑：铅笔 → 输入框 + 保存/取消，Enter/Escape；保存后按当前搜索词刷新第一页 |
| 边界 | 只改显示标题，不碰 run/事件/排序（排序仍按最近 run 活动）；不做批量/置顶/管理员跨用户；删除由 ADR-0041 以软移除补上 |

验证：默认 **462 passed + 34 skipped**；真实 Postgres **493 passed + 3 skipped**；
迁移 `0016` 的 `upgrade head → alembic check → downgrade 0015 → upgrade head` 无漂移。
`ruff check` / `ruff format --check`（182 files）/ `mypy app`（108 files）通过；
前端 **65 tests / 13 files**、`oxlint` 0/0、`oxfmt --check` 70 files、`pnpm build` 通过。
检索参数/提示词/多轮历史未改，未重跑评测。

已知边界：标题行在 run 全部被清理后不会自动删除；并发改名是 last-write-wins；
没有重命名历史、删除、批量改名、置顶/归档与管理员跨用户视角。
详见 [ADR-0040](decisions/0040-session-rename.md)。

---

## W6 后补：会话从列表移除（ADR-0041）

会话列表只增不减，试过的草稿会话会一直占着侧栏。真正的「删除」又不能做：
`runs`、事件、审批是只增不改的治理证据，按时间清理是 ADR-0021/0023 的职责。
本轮只加列表级移除：用户看不见，数据仍在。

| 事项 | 落地 |
|---|---|
| 数据 | `hidden_sessions`：`(user_id, session_id)` 复合主键、`hidden_at`；无外键、无额外索引；迁移 `0017` |
| 语义 | 软移除：只过滤 `GET /sessions` 与标题搜索；`runs`/事件/审批/引用快照都不动，直连详情仍可读 |
| 接口 | `DELETE /sessions/{session_id}`：成功 204、重复 204（幂等）、别人/不存在 404、503 不降级 |
| 归属 | 必须存在该用户的 run 才允许移除；无权会话按 404 处理，不泄露存在性 |
| 前端 | 侧栏垃圾桶 → 行内确认框；移除当前会话时切到新会话，再按当前搜索词刷新第一页；保存中禁用 |
| 边界 | 无恢复/撤销、无批量移除、无管理员代删；隐藏行在 run 被清理后会成为孤儿，当前不清理 |

验证：默认 **464 passed + 34 skipped**；真实 Postgres **495 passed + 3 skipped**；
Postgres + Redis **498 passed**。迁移 `0017` 的
`upgrade head → alembic check → downgrade 0016 → upgrade head` 无漂移。
`ruff check` / `ruff format --check`（184 files）/ `mypy app`（109 files）通过；
前端 **65 tests / 13 files**、`oxlint` 0/0、`oxfmt --check` 70 files、`pnpm build` 通过。
检索参数/提示词/多轮历史未改，未重跑评测。

已知边界：移除不删数据，正文/引用/运行过程仍按保留期存在；网页没有恢复入口；
重复移除幂等但不会报错；`hidden_sessions` 不随 run 清理；搜索在移除后立即不再返回该会话。
详见 [ADR-0041](decisions/0041-session-remove.md)。

---

## W6 后补：历史引用回填（ADR-0042）

ADR-0031 只对上线后的 `message.completed` 写 `runs.citations`，更早的 run 即使
事件还在也没有快照，历史侧栏不出角标。这里补一个 opt-in 的运维命令，从事件重建；
不改运行时、不加表、不加迁移，也不改变保留语义。

| 事项 | 落地 |
|---|---|
| 命令 | `make backfill-citations` / `python -m app.cli backfill-citations`，`--dry-run`、`--limit`（默认 100） |
| 候选 | `citations == []`、正文未清理、事件未清理、有 `output`；按 `started_at, run_id` 升序 |
| 重建 | 批量取事件，取最后一条 `message.completed`；复用 `_citation_snapshot`（字段白名单、截断、最多 50） |
| 写入 | `set_citations` 只在仍为空时更新（PG `WHERE jsonb_array_length(citations) = 0 RETURNING id`），已回填/并发写入不覆盖 |
| 语义 | 不改变读路径：回填出的快照仍按当前可见性与正文保留期过滤；事件已清理的 run 补不出 |
| 边界 | 无自动定时、无按用户/时间范围、无进度游标；大库分多次跑 |

验证：默认 **468 passed + 35 skipped**；真实 Postgres **500 passed + 3 skipped**；
Postgres + Redis **503 passed**。`ruff check` / `ruff format --check`（186 files）/
`mypy app`（110 files）通过；前端未改，仍 **65 tests / 13 files**。
检索参数/提示词/多轮历史未改，未重跑评测。

已知边界：事件过了保留期的 run 永远补不出角标；回填是逐 run 条件更新，不做整批事务；
没有操作审计（谁跑了、影响多少场）；事件表很大时单批扫描仍是全表条件查询。
详见 [ADR-0042](decisions/0042-citation-backfill.md)。

---

## W6 后补：已移除会话的查看与恢复（ADR-0043）

ADR-0041 只做了软移除：`hidden_sessions` 留一行，`runs`/事件/审批都不删，但 v1 没有
任何入口能看见被移除的会话，误点后只能改库。本轮补一个低频的「已移除」视图与恢复动作；
无新表、无迁移、无新事件类型。

| 事项 | 落地 |
|---|---|
| 列表 | `GET /api/sessions/hidden`：本人、`limit` 1–50 默认 50，按 `hidden_at DESC, session_id DESC` |
| 标题 | 与会话列表一致：自定义标题优先，否则最早非空 `input`，展示截 60 字符；`run_count` 为现存 run 数 |
| 恢复 | `DELETE /api/sessions/{id}/hidden`：只删 `hidden_sessions` 行，204；未移除/别人的 404；库故障 503 |
| 过滤 | 普通列表与 `q` 搜索本来就排除 hidden；删行后自动重新参与，无需缓存失效或重建 |
| 前端 | 侧栏底部「已移除的会话」折叠区，首次展开才请求；每条显示标题/轮数/移除时间与恢复按钮 |
| 一致性 | 移除成功后关闭并清空折叠区，下次展开重新拉；恢复成功后从折叠区移除并刷新普通列表 |
| 边界 | 无批量恢复（后由 ADR-0049 补上）、无隐藏列表分页/搜索（后由 ADR-0047 补上）、无管理员视角、不自动清理隐藏行 |

验证：默认 **468 passed + 35 skipped**；真实 Postgres **500 passed + 3 skipped**；
Postgres + Redis **503 passed**。会话 API/契约子集在真实 PG 上 **25 passed**。
`ruff check` / `ruff format --check`（186 files）/ `mypy app`（110 files）通过；
前端 **65 tests / 13 files**、`tsc` / `oxlint` / `oxfmt --check` / `pnpm build` 通过。
无迁移、无 API 读路径变化；检索/提示词/多轮未改，未重跑评测。

已知边界：已移除列表最多 50 条且没有游标（后由 ADR-0047 补上分页与标题搜索）；恢复不改保留期，已清理的正文不会回来；
仍无硬删除，也仍无「最近删除」/批量操作。详见 [ADR-0043](decisions/0043-hidden-session-restore.md)。

---

## W6 后补：运行过程载荷上限（ADR-0044）

ADR-0035 的运行过程把工具参数与结果原样回放，ADR-0036 的批量详情又会一页拼多个 run；
事件本身没有大小上限，外部 MCP/HTTP 工具返回大 JSON 时，详情响应会无界增长。
本轮只在读取侧加预算，不改事件、不迁移；超限载荷保留「有过大结果」的事实与预览。

| 事项 | 落地 |
|---|---|
| 预算 | 单个 `args` / `result` 的紧凑 JSON 超过 4096 字符即裁剪，预览前 1024 字符；工具 `error` 文本超过 4096 字符同样截断 |
| 标识 | 参数/结果超限替换为 `{"truncated": true, "original_chars": N, "preview": "..."}`，`error` 截断后追加说明，条目带 `truncated: true` |
| 范围 | 工具参数/结果、错误信息、审批参数；时间线仍最多 20 项，本 ADR 只解决单条字节 |
| 不变 | 事件与 `runs` 里的原始载荷不动；无迁移；保留期内仍可从事件核对完整内容 |
| 前端 | 预览按纯文本渲染，标注「原始 N 字符，已截断」，不再把包装对象当 JSON 解析 |
| 不做 | 按工具配置预算、响应总预算、服务端压缩、管理员查看完整载荷接口 |

验证：默认 **469 passed + 35 skipped**；真实 Postgres **501 passed + 3 skipped**；
Postgres + Redis **504 passed**。`ruff check` / `ruff format --check`（186 files）/
`mypy app`（110 files）通过；前端 **67 tests / 14 files**、`tsc` / `oxlint` /
`oxfmt --check` / `pnpm build` 通过。无迁移、无 SQL 变化；检索/提示词/多轮未改，未重跑评测。

已知边界：预览不是完整结果，排障要查事件；按字符而非 UTF-8 字节计数；
单个响应仍可能接近 20 × 1KB 的预览上限；没有按工具区分预算。详见
[ADR-0044](decisions/0044-timeline-payload-cap.md)。

---

## W6 后补：运行过程筛选与耗时聚合（ADR-0045）

ADR-0035 的运行过程最多 20 项，工具与审批按事件顺序混排；能看完，但看不出「这轮为什么慢、
哪一步失败」。ADR-0035 的待定里记着「搜索/筛选（按工具名、状态）与耗时聚合」，本轮用纯前端
计算兑现：数据已经在批量详情里，不需要新接口，也不需要迁移。

| 事项 | 落地 |
|---|---|
| 位置 | `web/src/features/chat/timelineView.ts` 三个纯函数：汇总、筛选、时长格式化；`Timeline.tsx` 只做状态与渲染 |
| 筛选 | 类型「全部 / 工具 / 审批 / 异常」+ 工具名子串（大小写不敏感），两条件同时生效；不做多选与持久化 |
| 异常口径 | 工具 `error`/`timeout`/`denied`，审批 `rejected`/`expired`；`pending`/`running`/`requires_approval` 不算；`truncated` 不算 |
| 汇总 | 工具数、审批数、工具耗时之和、最慢工具（名称 + 毫秒）、异常数；只累加带 `duration_ms` 的工具结果，审批等待不计 |
| 展示 | 汇总进 `<summary>` 行（收起也可见「工具耗时 1.2s」）；展开后显示筛选条与「最慢」提示；无匹配时给出明确空态 |
| 不变 | 不改 `/runs/{id}`、批量详情与时间线投影；时间线仍最多 20 项；关闭折叠/切换会话即重置筛选 |

验证：后端代码未改，默认 **469 passed + 35 skipped**、Postgres **501 passed + 3 skipped**、
Postgres + Redis **504 passed** 沿用上一轮；前端 `tsc` 通过、**72 tests / 15 files**、
`oxlint` 0/0（66 files、231 rules）、`oxfmt --check` 74 files、`pnpm build` 5.43s。
新增 `timelineView.test.ts` 5 条覆盖汇总/筛选/格式边界；未改检索、提示词与多轮历史。

已知边界：筛选只作用于当前回答的 20 项，不能跨 run 统计；「异常」是展示口径，不是新状态机；
耗时是工具执行时间之和，不是端到端延迟；审批等待时长当时没有进入时间线（后由 ADR-0046 补上）；
筛选状态不持久化。详见 [ADR-0045](decisions/0045-timeline-filter-summary.md)。

---

## W6 后补：审批等待时长回放（ADR-0046）

工具耗时只说明机器执行时间；涉及写操作时，人审批的等待往往才是整轮最长的一段。时间线此前
只显示审批状态与理由，不显示等了多久。`approval.required` / `approval.resolved` 事件都带
服务端 `ts`，差值就是等待时长——不需要新表、迁移或额外查询。

| 事项 | 落地 |
|---|---|
| 字段 | 审批项新增 `requested_at`（发起事件时间）与 `waited_ms`（发起到决议的毫秒数，仅已决议项有） |
| 边界 | 决议早于发起的脏数据省略 `waited_ms`；孤儿决议仍忽略；待审批项不给 0，也不按当前时间猜 |
| 展示 | 审批卡片显示「等待 2m 3s」，复用 `formatDuration`；超过 1 小时显示 `Xh Ym`、超过 24 小时显示 `Xd Yh`，避免 `1440m 0s` |
| 汇总 | 不进入工具耗时之和，也不参与「最慢」；人工等待与机器耗时分开看 |
| 身份 | 仍不返回 `resolved_by` / `scope`；等待时长不泄露审批人 |
| 数据 | 事件本来就带 `ts`，历史 run 直接可算；无迁移、无回填、无定时任务 |

验证：默认 **471 passed + 35 skipped**；真实 Postgres **503 passed + 3 skipped**；
Postgres + Redis **506 passed**。`ruff check` / `ruff format --check`（186 files）/`mypy app`
（110 files）通过；前端 `tsc`、**73 tests / 15 files**、`oxlint` 0/0（66 files）、
`oxfmt --check` 74 files、`pnpm build` 712ms。不改表/事件/清理；未重跑 RAG 与多轮评测。

已知边界：只显示已决议审批的等待；事件时间不是审批系统受理时间，秒级误差可接受；等待时长
不进入汇总、不能跨 run 统计；待审批项的「已等待多久」需要按当前时间另算。
详见 [ADR-0046](decisions/0046-approval-wait.md)。

---

## W6 后补：已移除会话的分页与搜索（ADR-0047）

ADR-0043 的「已移除的会话」只有最近 50 条、没有搜索。软移除不删 run，误移除与长期使用会让
这个列表越积越多；主列表已经有标题搜索与 keyset 翻页，已移除视图却只能从头翻。本轮把两者
对齐，仍然不改表、不加索引。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /sessions/hidden` 增加 `cursor` / `q`；`limit` 仍 1–50 默认 50 |
| 游标 | `(hidden_at, session_id)` 的 keyset，base64url JSON；取满才给 `next_cursor` |
| 搜索 | 与主列表同口径：大小写不敏感，匹配显示标题（自定义优先）与首条非空问题，不搜正文 |
| 排序 | 仍按移除时间倒序；`hidden_at` 保留第一次移除时间，重复移除不会让游标失效 |
| 前端 | 折叠区加搜索框与「加载更多」；请求仍带 token，旧响应不覆盖新关键词/新页 |
| 数据 | 无迁移、无新索引；查询仍是 `hidden_sessions` + `runs`/`session_titles` 投影 |

验证：默认 **472 passed + 35 skipped**；真实 Postgres **504 passed + 3 skipped**；
Postgres + Redis **507 passed**。
`ruff check` / `ruff format --check`（186 files）/`mypy app`（110 files）通过；
前端 `tsc`、**73 tests / 15 files**、`oxlint` 0/0（66 files）、`oxfmt --check` 74 files、
`pnpm build` 287ms。不改表/事件/清理；未重跑 RAG 与多轮评测。

已知边界：搜索只覆盖标题与首条问题，不搜回答正文；翻页期间恢复/移除会话可能重复或跳过
一页；`hidden_sessions` 的孤儿行仍不清理；管理员视角与批量恢复仍未做（批量恢复后来由 ADR-0049 补上）。
详见 [ADR-0047](decisions/0047-hidden-session-pagination.md)。

---

## W6 后补：审批积压与等待统计（ADR-0048）

审批中心此前只有列表：没有「现在压着多少单、最久等了多久、近一周平均/最长等待」。列表
`limit` 最多 200，前端自己聚合既拿不到总数，也分不清「没有积压」和「没加载完」。
ADR-0046 把单条审批的等待放进了运行过程，本轮补审批人视角的聚合。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals/stats?days=7`（1–90，仅审批人；普通员工 403） |
| 待办 | `pending_count`、`oldest_pending_age_s`；统计前先 `expire_due()` 收敛超时 |
| 已决议 | 窗口内 `approved` + `rejected` 的 `decided_count` / `avg_wait_ms` / `max_wait_ms`；过期不计 |
| 口径 | 等待 = `resolved_at - created_at`，负数归零；请求时快照，不缓存 |
| 存储 | `ApprovalStore.stats(since, now)`：内存一次遍历；PG 两条聚合，不拉全表 |
| 前端 | 审批中心顶部四张卡（待审批/最久已等、近 7 天已决议、平均等待、最长等待） |
| 数据 | 无迁移；不返回审批人、不按人/工具分组；不新增索引 |

验证：默认 **478 passed + 36 skipped**；真实 Postgres **511 passed + 3 skipped**；
Postgres + Redis **514 passed**。
`ruff check` / `ruff format --check`（187 files）/`mypy app`（110 files）通过；
前端 `tsc`、**73 tests / 15 files**、`oxlint` 0/0（66 files）、`oxfmt --check` 74 files、
`pnpm build` 276ms。不改表/事件/清理；未重跑 RAG 与多轮评测。

已知边界：当时固定近 7 天、没有时间选择器与趋势；只给聚合数字，不按审批人/工具分组、
没有告警；统计是请求时快照，页面停留期间不会自动更新；`resolved_at` 没有单独索引，审批量
到十万级再评估。窗口选择与按日趋势后来由 ADR-0050 补上。详见
[ADR-0048](decisions/0048-approval-stats.md)。

---

## W6 后补：已移除会话的批量恢复（ADR-0049）

ADR-0043/0047 的已移除视图只能一条一条恢复：误移除十几个会话就要发十几次 `DELETE`，
中途失败还会留下「恢复了一半」的界面。软移除恢复只是删 `hidden_sessions` 的一行，批量
操作没有数据一致性问题，缺的只是一个一次收多个 id 的入口。

| 事项 | 落地 |
|---|---|
| 接口 | `POST /sessions/hidden/restore`，body `session_ids`；一次 1–50 个，服务端去重 |
| 语义 | 只删本人隐藏行；不存在/别人的/本来没移除的 id 静默忽略（部分成功） |
| 返回 | `{"restored": n, "requested": m}`，`m` 为去重后数量；重复调用幂等 |
| 存储 | `RunStore.unhide_sessions`：内存逐个 `pop`；PG `DELETE ... RETURNING session_id` 计数 |
| 前端 | 折叠区勾选 + 全选已加载 + 「恢复选中（N）」；成功后清选中、失效旧请求、重拉一页 |
| 数据 | 无迁移、无新索引；不写事件/审计，不重建/删除 run、审批与引用快照 |

验证：默认 **479 passed + 36 skipped**；真实 Postgres **512 passed + 3 skipped**；
Postgres + Redis **515 passed**。
`ruff check` / `ruff format --check`（187 files）/`mypy app`（110 files）通过；
前端 `tsc`、**73 tests / 15 files**、`oxlint` 0/0（66 files）、`oxfmt --check` 74 files、
`pnpm build` 252ms。不改表/事件/清理；未重跑 RAG 与多轮评测。

已知边界：响应只有计数，不告诉用户哪些 id 被忽略；恢复审计已由
[ADR-0059](decisions/0059-session-restore-audit.md) 补上（管理接口与只读页见 ADR-0059/0063），仍无管理员
跨用户恢复与「恢复并打开」；勾选只覆盖当前已加载页（最多 50 条/页）。
其中「逐条结果」已由 [ADR-0055](decisions/0055-hidden-restore-results.md) 处理，
「恢复审计」已由 [ADR-0059](decisions/0059-session-restore-audit.md) 处理，其余仍未做。

---

## W6 后补：审批统计的按日趋势与时间窗口（ADR-0050）

ADR-0048 的统计接口已经支持 `days=1–90`，但前端固定 7 天，响应也只有窗口汇总：
审批人看不到「哪天压得多、哪天的决议等得久」，也判断不了积压是突发还是持续。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals/stats?days=` 响应增加 `daily`（UTC 日期、只含有决议的日期） |
| 粒度 | 每日 `decided_count` + `avg_wait_ms`；只算 approved/rejected，过期不计 |
| 口径 | 稀疏不补零；与窗口汇总同一个 `since`；请求时快照 |
| 存储 | 内存按 `resolved_at.date()` 分桶；PG `date_trunc('day', timezone('UTC', resolved_at))` + GROUP BY |
| 前端 | 7/30/90 天切换（`days` 联动）；四卡后「按日决议」卡；不引图表依赖 |
| 数据 | 无迁移、无新索引；不按人/工具分组、不告警 |

验证：默认 **479 passed + 36 skipped**；真实 Postgres **512 passed + 3 skipped**；
Postgres + Redis **515 passed**。`ruff check` / `ruff format --check`（187 files）/
`mypy app`（110 files）通过；前端 `tsc`、**73 tests / 15 files**、`oxlint` 0/0
（66 files）、`oxfmt --check` 74 files、`pnpm build` 300ms。

已知边界：只到 UTC 日粒度，窗口内没有决议的日期不出现；不按审批人/工具分组、无告警；
统计是请求时快照，页面停留不自动更新。详见 [ADR-0050](decisions/0050-approval-trend.md)。

---

## W6 后补：审批统计按工具/审批人分组（ADR-0051）

ADR-0048 的统计只给总数，审批人看不出积压集中在哪个工具、哪位审批人手里；
列表虽然有 `tool_name` / `resolved_by`，但要翻页自己聚合，和统计窗口对不上。
本想把风险等级也一起下钻，但当前表里没有结构化的「风险分布」需求，先只做两个维度。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals/stats?days=&group_by=tool\|approver`，可选、默认不分组，仍仅审批人 |
| 口径 | 只聚合窗口内 `approved` + `rejected`；`pending` 无审批人归属、`expired` 不算人工决议 |
| 分组键 | `tool` 用 `tool_name`；`approver` 用 `resolved_by`，缺失归入 `unknown` |
| 排序 | 单数降序、键升序取前 20 组；超过时 `groups_truncated=true` |
| 存储 | 内存分桶；Postgres 同一窗口 `GROUP BY` 聚合；无新表、无迁移、无新索引 |
| 前端 | 窗口旁「不分组 / 按工具 / 按审批人」下拉；趋势卡后紧凑分组表；截断提示 |

验证：默认 **479 passed + 36 skipped**；真实 Postgres **512 passed + 3 skipped**；
Postgres + Redis **515 passed**。`ruff check` / `ruff format --check`（187 files）/
`mypy app`（110 files）通过；前端 `tsc`、**73 tests / 15 files**、`oxlint` 0/0
（66 files）、`oxfmt --check` 74 files、`pnpm build` 238ms。

已知边界：最多 20 组，超过只看头部；`approver` 显示的是 `user_id`，没有姓名目录；
不按状态/风险/优先级继续下钻，无告警、无导出；统计仍是请求时快照。详见
[ADR-0051](decisions/0051-approval-stats-groups.md)。

---

## W6 后补：审批列表游标分页（ADR-0052）

审批中心此前只能看 `GET /approvals` 的第一页（`limit` 最大 200），积压超过
200 条时更早的审批在 UI 上到不了。统计、分组、趋势都做了，但逐条处理仍被
「第一页」卡住。

| 事项 | 落地 |
|---|---|
| 排序 | `(expires_at, created_at, approval_id)` 升序；id 只做同时间戳 tiebreaker，内存/PG 一致 |
| 游标 | base64url JSON `{e,c,i}`，最长 512 字符；非法/缺字段 400 `INVALID_CURSOR`；不签名 |
| 分页 | `limit` 1–200 默认 50；取满才给 `next_cursor`，下一页为空返回 `items: []` + null |
| 语义 | 游标只配合同一个 `status`；翻页期间决议可能重复/跳过，刷新即回第一页 |
| 存储 | 无迁移；待办复用 `(status, expires_at)` 索引；已办大数据量扫描列为待定 |
| 前端 | 审批表底部「加载更多」追加；切状态/决议刷新/卸载递增 token，旧页不覆盖；刷新期间禁用加载更多 |

验证：默认 **481 passed + 38 skipped**；真实 Postgres **516 passed + 3 skipped**；
Postgres + Redis **519 passed**；`ruff check` / `ruff format --check`（187 files）/
`mypy app`（110 files）通过；前端 **74 tests / 15 files**、`oxlint` 0/0（66 files）、
`oxfmt --check` 74 files、`pnpm build` 通过。无迁移。

已知边界：没有总数/跳页；已办仍按 `expires_at` 排序（已由 ADR-0053 改成
`resolved_at` 倒序），不做 `resolved_at` 过滤；游标不签名不过期；
翻页期间状态变化会重复/跳过。详见
[ADR-0052](decisions/0052-approval-list-pagination.md)。

---

## W6 后补：已办审批按决议时间排序（ADR-0053）

ADR-0052 解决了翻页，但已办仍沿用待办的 `(expires_at, created_at, id)` 升序：
审批人想回看「刚刚批了什么」要一直翻到底。`resolved_at` 早已在表里（通过/拒绝/
过期都会写），统计也一直用它算等待，只有列表排序没用上。

| 事项 | 落地 |
|---|---|
| 排序 | `pending` 保持 `(expires_at, created_at, id)` 升序；`approved/rejected/expired` 改 `(resolved_at, id)` 倒序，最近决议在前 |
| 游标 | 形状随状态：待办 `{e,c,i}`，已办 `{s,r,i}`；按 `status` 选解码器，混用 400 `INVALID_CURSOR`；旧的已办游标失效一次，刷新回第一页 |
| 索引 | 迁移 `0018`：部分索引 `idx_approvals_resolved (status, resolved_at, id) WHERE resolved_at IS NOT NULL`；待办仍用 `idx_approvals_pending` |
| 前端 | 已办表头「决议时间」并显示 `resolved_at`；待办仍显示 `expires_at` |
| 范围 | 筛选/总数/导出分别由 ADR-0054/0057/0056 补上；仍不做跳页；沿用 ADR-0052 的取满给游标与请求 token |

验证：默认 **483 passed + 39 skipped**；真实 Postgres **519 passed + 3 skipped**；
Postgres + Redis **522 passed**；`ruff check` / `ruff format --check`（188 files）/
`mypy app`（110 files）通过；迁移 `0018` 往返无漂移；前端 **74 tests / 15 files**、
`oxlint` 0/0（66 files）、`oxfmt --check` 74 files、`pnpm build` 通过。

已知边界：`expired` 的「决议时间」实际是过期收敛时间；已办不返回待办式的到期
urgent 排序；脏数据 `resolved_at IS NULL` 会被隐藏；翻页期间新决议会让后续页
重复/跳过。详见 [ADR-0053](decisions/0053-resolved-approval-order.md)。

---

## W6 后补：已办审批筛选（ADR-0054）

ADR-0053 解决了已办按决议时间倒序，但审批人想找「某位审批人批过的
`create_ticket`」或「某天批了什么」仍要一页页翻；统计里的分组是聚合，
不能直接定位到记录。待办没有同类需求，因此只对已办开放筛选。

| 事项 | 落地 |
|---|---|
| 参数 | `tool`（1–64）、`resolved_by`（1–64）、`resolved_from` / `resolved_to`（`YYYY-MM-DD`，UTC 自然日，结束日不含） |
| 限制 | 仅 `approved|rejected|expired`；`pending`（含缺省）带任一筛选返回 422 `INVALID_FILTER`；起止倒置或 `resolved_to=9999-12-31` 返回 422 `INVALID_RANGE` |
| 存储 | 无迁移、无新索引；沿用 `idx_approvals_resolved`，工具/审批人做索引后残余过滤 |
| 游标 | 已办 `{s,r,i}`，带筛选时加 `f`（筛选条件 canonical JSON 的 SHA-256 前 16 hex）；换筛选复用旧游标返回 400 `INVALID_CURSOR`，无筛选旧游标仍可用 |
| 前端 | 已办筛选卡（工具/审批人/起止日期）；应用或清除后重置列表与游标；切到待办清空筛选 |

验证：默认 **485 passed + 40 skipped**；真实 Postgres **522 passed + 3 skipped**；
Postgres + Redis **525 passed**；`ruff check` / `ruff format --check`（188 files）/
`mypy app`（110 files）通过；前端 **75 tests / 15 files**、`oxlint` 0/0（66 files）、
`oxfmt --check` 74 files、`pnpm build` 通过。无迁移。

已知边界：筛选只覆盖已办，待办不支持；日期固定 UTC，无总数/跳页/导出；
`f` 只是指纹不是签名，游标仍可伪造（仍按身份过滤）；工具/审批人无独立索引，
大数据量下会退化为索引后过滤；翻页期间新决议仍可能重复/跳过。详见
[ADR-0054](decisions/0054-approval-list-filters.md)。

---

## W6 后补：批量恢复逐条结果（ADR-0055）

ADR-0049 的批量恢复只返回 `restored`/`requested` 两个计数。用户一次勾选多个已移除
会话时，如果只成功一部分（另一个标签页已恢复、列表里混进失效 id），界面只能告诉
「恢复了 8 个」，无法指出剩下的是谁；重新拉列表后失败项已经消失，只能自己对照。

| 事项 | 落地 |
|---|---|
| 返回 | 保留 `restored`/`requested`，新增 `items: [{session_id, restored}]`，顺序与去重后的请求一致 |
| 语义 | `restored: false` 合并「不存在 / 属于别人 / 本来没移除」；不返回 `forbidden`，不泄露存在性 |
| 存储 | `RunStore.unhide_sessions` 从 `int` 改为 `set[str]`；内存收集 `pop` 成功的 id，PG 用 `DELETE ... RETURNING` |
| 前端 | 已移除折叠区显示中性提示「已恢复 N 个；M 个未恢复（可能已被恢复或不在本人已移除列表）」；全部未恢复时提示「没有会话被恢复」；仍重拉列表 |
| 范围 | 无迁移、无新索引；本 ADR 不做审计（后续由 [ADR-0059](decisions/0059-session-restore-audit.md) 补上），不做管理员跨用户恢复/「恢复并打开」 |

验证：默认 **485 passed + 40 skipped**；真实 Postgres **522 passed + 3 skipped**；
Postgres + Redis **525 passed**；`ruff check` / `ruff format --check`（188 files）/
`mypy app`（110 files）通过；前端 **79 tests / 16 files**、`oxlint` 0/0（68 files）、
`oxfmt --check` 76 files、`pnpm build` 通过。无迁移。

已知边界：`restored: false` 不区分原因；恢复审计已由
[ADR-0059](decisions/0059-session-restore-audit.md) 补上（管理接口与只读页见 ADR-0059/0063），仍无
管理员跨用户恢复与「恢复并打开」；勾选仍只覆盖当前已加载页（最多 50 条/页）。详见
[ADR-0055](decisions/0055-hidden-restore-results.md)。

---

## W6 后补：审批列表导出 CSV（ADR-0056）

审批中心已经能筛、能翻页，但审计/交接/离线对账仍只能截屏或复制表格；逐页拼接
既容易漏，也没有稳定列格式。导出不是分页的替代品，而是一次性快照：最多 5000
条，按当前筛选和排序导出，超出显式截断。`args` 可能含身份/主机名等敏感值，
不进入 CSV；审批理由属于审批元数据，按权限可见。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals/export`，参数与列表一致（`status`、`tool`、`resolved_by`、`resolved_from`、`resolved_to`）；不接收 `cursor`/`limit` |
| 排序 | 待办 `(expires_at, created_at, approval_id)` 升序；已办 `(resolved_at, approval_id)` 倒序；筛选只对已办，待办带筛选 422 `INVALID_FILTER` |
| 上限 | `MAX_EXPORT_ROWS = 5000`；内部取 5001 条判断截断，响应头 `X-Export-Count` / `X-Export-Truncated` |
| CSV | UTF-8 BOM + CRLF；列含审批元数据与 `reason`，**不含 `args`**；时间 ISO 8601 UTC；`= + - @ \t \r` 开头的单元格前置单引号防公式注入 |
| 身份 | 审批人导出全部，普通员工只导出自己发起的；不新增权限，不绕过 `requested_by` |
| 前端 | 「导出 CSV」按当前状态 + 已应用筛选下载 Blob（带 Bearer 的 fetch）；提示行数，截断提示前 5000 条；失败不清空列表 |

验证：默认 **487 passed + 40 skipped**；真实 Postgres **524 passed + 3 skipped**；
Postgres + Redis **527 passed**；`ruff check` / `ruff format --check`（188 files）/
`mypy app`（110 files）通过；前端 **80 tests / 16 files**、`oxlint` 0/0（68 files）、
`oxfmt --check` 76 files、`pnpm build` 通过。无迁移。

已知边界：CSV 不带截断标记，直接调 API 的客户端必须读 `X-Export-Truncated`；
超过 5000 条没有异步导出；不导出 `args`；没有下载审计；导出查询期间的新决议
不进入快照。详见 [ADR-0056](decisions/0056-approval-export-csv.md)。

---

## W6 后补：审批列表首屏总数（ADR-0057）

审批列表是 keyset 游标分页，前端只能「加载更多」，看不到当前状态下总共多少单；
统计接口给的是积压/窗口汇总，不能回答某个筛选下有多少条。用户在进入列表时
需要知道规模，加载更多时需要知道还剩多少。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals` 响应增加 `total`；只在**没有 `cursor`** 的第一页返回，后续页为 `null` |
| 口径 | 与列表同一 `status`、同一组已办筛选、同一身份范围；待办仍不带筛选 |
| 存储 | 新增 `ApprovalStore.count`；内存复用 `ApprovalListFilters.matches`，PG 用 `count(id)` 并复用筛选条件 |
| 服务 | 列表后调用 `count_for(expire=False)`，避免同一请求重复收敛超时待办 |
| 前端 | 列表顶部「共 N 条」；未加载完显示「共 N 条，已显示 M 条」；切状态/筛选/刷新重新计数 |
| 数据 | 无迁移、无新索引；首屏多一次 `COUNT`，不做缓存/近似计数 |

验证：默认 **487 passed + 40 skipped**；真实 Postgres **524 passed + 3 skipped**；
Postgres + Redis **527 passed**；`ruff check` / `ruff format --check`（188 files）/
`mypy app`（110 files）通过；前端 **80 tests / 16 files**、`oxlint` 0/0（68 files）、
`oxfmt --check` 76 files、`pnpm build` 通过。无迁移。

已知边界：`total` 与列表是两次查询，不是同一快照；大数据量下计数可能比列表慢；
没有页码/跳页；加载更多不重新计数；普通员工只数自己发起的审批。详见
[ADR-0057](decisions/0057-approval-list-total.md)。

---

## W6 后补：审批统计按小时分布（ADR-0058）

按日趋势能回答「哪天决议了多少」，但回答不了「一天里什么时候忙」。排班、交接和
告警阈值需要小时级分布；若决议集中在 18:00 之后，说明白天审批人覆盖不足。
审批量以天/周为单位，最近 24 小时序列在 7/30/90 天窗口里大多为空，因此这里做
**窗口内按 UTC 小时的分布**，而不是逐小时时间序列。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals/stats` 响应新增 `hourly`；每项 `{hour: 0–23, decided_count, avg_wait_ms}` |
| 口径 | 与 `daily`/汇总一致：只统计窗口内 `approved` + `rejected`，`pending`/`expired` 不入；等待负数按 0；小时取 `resolved_at` 的 UTC 小时 |
| 存储 | 内存按 `resolved_at.hour` 归桶；PG 用 `date_part('hour', timezone('UTC', resolved_at))` 分组；无迁移、无新索引 |
| 稀疏 | 只返回有决议的小时，按 hour 升序；不零填充；24 行封顶 |
| 前端 | 按日趋势卡后新增「按小时分布」卡，显示 `09:00–09:59` 时段、单数、平均等待；空窗口提示 |
| 范围 | 不做最近 24 小时序列、可配置时区、小时级告警；统计聚合导出现由 ADR-0068 补上 |

验证：默认 **487 passed + 40 skipped**；真实 Postgres **524 passed + 3 skipped**；
Postgres + Redis **527 passed**；`ruff check` / `ruff format --check`（188 files）/
`mypy app`（110 files）通过；前端 **81 tests / 16 files**、`oxlint` 0/0（68 files）、
`oxfmt --check` 76 files、`pnpm build` 通过。无迁移。

已知边界：`hourly` 是分布不是时间序列，不能定位到某一天的具体小时；时区固定
UTC；与 `daily` 是同一窗口的两个切面，不额外校验两者之和；旧后端无该字段时
前端按空数组处理。详见 [ADR-0058](decisions/0058-approval-hourly-distribution.md)。

---

## W6 后补：已移除会话的恢复审计（ADR-0059）

批量恢复已经返回逐条结果，但请求结束后没有留下「谁在何时恢复了哪些会话」的
凭据：`hidden_sessions` 行被删除，run/事件/审批都不记录这次恢复动作。企业服务台
把恢复视为治理动作，管理员需要能按用户查最近的恢复批次，而不是翻应用日志。

| 事项 | 落地 |
|---|---|
| 接口 | 新增 `GET /admin/session-restores?user_id=&limit=`；管理员只读，按 `restored_at DESC, id DESC` 返回；`limit` 1–200 默认 50 |
| 表 | `session_restore_audits`：一次恢复一行，`session_ids` 只存真正恢复的 id，`requested_count` 为去重后的请求数，CHECK 保证 `restored_count = jsonb_array_length(session_ids)`；迁移 `0019` |
| 原子性 | 删除 `hidden_sessions` 与插入审计在同一事务；插入失败回滚恢复；没有真正恢复任何会话时不写行 |
| 保留 | 独立配置 `ONCALL_SESSION_RESTORE_AUDIT_RETENTION_DAYS=365`，接入 `RetentionSweeper`、`prune` CLI 与后台日志；不复用事件/正文保留期 |
| 范围 | 前端管理页已由 ADR-0063 补上；不做防篡改；分页、按 session 反查与 CSV 导出分别由 ADR-0060/0061/0062 补上；管理接口不可用返回 503 |

验证：默认 **492 passed + 40 skipped**；真实 Postgres **529 passed + 3 skipped**；
Postgres + Redis **532 passed**；`ruff check` / `ruff format --check`（192 files）/
`mypy app`（112 files）通过；前端未改，沿用 **81 tests / 16 files**、`oxlint` 0/0
（68 files）、`oxfmt --check` 76 files、`pnpm build` 通过。迁移 `0019`
`upgrade → check → downgrade 0018 → upgrade` 往返通过。

已知边界：审计按批次存 JSONB 数组，不能直接按单个 session 反查；只记录成功的
恢复，不记录失败尝试；不是防篡改账本；无外键，用户/会话删除后审计仍保留；
管理员跨用户恢复仍未做。详见 [ADR-0059](decisions/0059-session-restore-audit.md)。

---

## W6 后补：会话恢复审计列表游标分页（ADR-0060）

恢复审计只给最近 50 条时，365 天保留期内的更早批次在管理接口不可达；把 `limit`
调到 200 仍有界，也不能继续向后翻。审计按 `(restored_at, id)` 倒序，适合沿用
审批列表的 keyset 游标：不用 offset，翻页期间新插入不会让整页重复。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores` 增加可选 `cursor`（≤512）；响应增加 `next_cursor` |
| 排序 | `(restored_at, id)` 倒序；游标表示「严格早于这个元组」；`id` 只做同时间戳 tiebreaker |
| 游标 | base64url JSON `{t, i, u}`：时间、审计 UUID、本次 `user_id` 过滤；切换过滤条件复用旧游标 400 `INVALID_CURSOR` |
| 返回 | 取满 `limit` 才给 `next_cursor`；未取满时 `null`；恰好取满仍给游标、下一页为空；非法游标 400，不降级为空列表 |
| 存储 | 不加迁移/索引，复用 `idx_session_restore_audits_user_time` 与 `idx_session_restore_audits_time`；内存/PG 同一排序 |
| 范围 | 导出由 ADR-0062 补上、总数由 ADR-0064 补上；仍不做跳页；仍为管理员只读，`limit` 1–200 默认 50；前端管理页由 ADR-0063 补上 |

验证：默认 **493 passed + 40 skipped**；真实 Postgres **530 passed + 3 skipped**；
Postgres + Redis **533 passed**；`ruff check` / `ruff format --check`（192 files）/
`mypy app`（112 files）通过；前端未改，沿用 **81 tests / 16 files**、`oxlint` 0/0
（68 files）、`oxfmt --check` 76 files、`pnpm build`。无迁移。

已知边界：游标不是签名令牌，客户端可伪造时间/UUID 跳记录，但只能读管理员本就
可见的数据；没有总数；翻页期间的新恢复不会出现在旧游标后续页；切换
`user_id` 必须从第一页重新拉取。ADR-0061 增加了 `session_id` 过滤：带过滤时
游标增加 `s`，无过滤时仍保持 `{t,i,u}`；旧游标只继续支持无 session 过滤的请求。
详见 [ADR-0060](decisions/0060-session-restore-audit-pagination.md)。

---

## W6 后补：会话恢复审计按 session 反查（ADR-0061）

审计行按一次恢复操作存 `session_ids` 数组，管理接口原来只能按 `user_id` 看
「某人恢复过什么」。事件复盘需要反向问题：「这个会话被谁、在什么时候恢复过？」
拉全量再客户端过滤在 365 天保留期下不可行，数组包含查询又用不上普通 B-tree。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores` 增加可选 `session_id`（1–64）；与 `user_id`/`limit`/`cursor` 可组合 |
| 查询 | PG `session_ids @> '["<session_id>"]'`；内存 `session_id in record.session_ids` |
| 索引 | 迁移 `0020`：`idx_session_restore_audits_sessions USING gin (session_ids jsonb_path_ops)`，只服务包含查询 |
| 游标 | 无过滤保持 `{t, i, u}`；带 `session_id` 过滤时增加 `s`；换过滤复用旧游标 400 `INVALID_CURSOR` |
| 兼容 | ADR-0060 旧游标没有 `s`，只在不带 `session_id` 的请求里继续可用 |
| 范围 | 不做总数/跳页；仍为管理员只读，`limit` 1–200 默认 50；前端管理页由 ADR-0063 补上；CSV 导出由 ADR-0062 补上 |

验证：默认 **494 passed + 40 skipped**；真实 Postgres **531 passed + 3 skipped**；
Postgres + Redis **534 passed**；`ruff check` / `ruff format --check`（193 files）/
`mypy app`（112 files）通过；前端未改，沿用 **81 tests / 16 files**、`oxlint` 0/0
（68 files）、`oxfmt --check` 76 files、`pnpm build`。迁移 `0020` 往返通过。

已知边界：GIN 索引只支持 JSONB 包含语义，不能按数组元素排序/范围查；审计行仍按
批次存数组，没有逐 session 明细表；游标不是签名令牌，管理员可伪造 `t/i` 跳记录
（只能读本就有权读的管理数据）；会话被保留清理删除后审计仍保留，但无法再反查
会话内容。详见 [ADR-0061](decisions/0061-session-restore-audit-session-filter.md)。

---

## W6 后补：会话恢复审计 CSV 导出（ADR-0062）

审计列表已支持过滤与 keyset 分页，但交接、对账和离线留档需要「一次拿到当前
过滤结果」，逐页拼接既慢又可能得到半份文件。审计保留 365 天，导出必须有上限。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores/export`，管理员只读；`user_id`/`session_id` 过滤，不接收 `cursor`/`limit` |
| 上限 | 同步导出最多 5000 条；`X-Export-Count`/`X-Export-Truncated` 告知实际条数与截断 |
| 字段 | `audit_id, user_id, restored_at, requested_count, restored_count, session_ids`；`session_ids` 为 JSON 数组；不含会话正文/消息 |
| 格式 | UTF-8 BOM + CRLF，时间 ISO 8601 UTC；`= + - @` 等开头前置单引号防公式注入；`Cache-Control: no-store` |
| 复用 | 抽出 `app/core/csv.py`，审批导出与审计导出共用单元格转义；无迁移、无新索引 |
| 范围 | 不做异步导出、总数与下载审计；前端管理页由 ADR-0063 补上；导出期间新增恢复不进入本次文件 |

验证：默认 **496 passed + 40 skipped**；真实 Postgres **533 passed + 3 skipped**；
Postgres + Redis **536 passed**；`ruff check` / `ruff format --check`（194 files）/
`mypy app`（113 files）通过；前端未改，沿用 **81 tests / 16 files**、`oxlint` 0/0
（68 files）、`oxfmt --check` 76 files、`pnpm build`。

已知边界：导出是同步请求，超 5000 条只给前 5000 条；管理员可导出所有用户审计
（与列表权限一致）；下载动作不落审计；CSV 不是防篡改证据。详见
[ADR-0062](decisions/0062-session-restore-audit-export.md)。

---

## W6 后补：会话恢复审计管理页（ADR-0063）

审计表、过滤、分页与 CSV 导出都只有管理员 API；交接、对账时要求管理员自己
拼 `curl` 与 base64url 游标，非技术管理员基本用不了。页面只读复用现有接口，
不新增后端聚合层。

| 事项 | 落地 |
|---|---|
| 入口 | 管理后台新增 `/console/audits` Tab「审计」，懒加载 `AuditPage` |
| 列表 | 恢复时间、用户、请求/实际条数、恢复的会话 id；keyset 每页 20 条，「加载更多」 |
| 过滤 | `user_id`/`session_id` 精确匹配；点「筛选」才应用，「清除」回全部；应用/清除立即清空旧行并从第一页重载 |
| 导出 | 复用 `GET /admin/session-restores/export`，按当前已应用过滤导出；最多 5000 条，截断有提示；下载触发复用 `web/src/lib/download.ts` |
| 权限 | 仍由 `require_admin` 判定；非管理员请求返回 403，页面显示错误卡，前端不伪造权限 |
| 范围 | 无迁移、无后端改动；不做总数/跳页/编辑/删除/下载审计；不显示会话正文 |

验证：前端 **84 tests / 17 files**；`tsc --noEmit`、`oxlint` 0/0（72 files/231 rules）、
`oxfmt --check`（80 files）、`pnpm build` 通过。后端未改，沿用默认
**496 passed + 40 skipped**、真实 Postgres **533 + 3**、Postgres + Redis
**536 passed**、`ruff` 194 files / `mypy` 113 files。

已知边界：没有总数，只能按「已加载 N 条」判断；大审计量仍要靠过滤或导出；
会话 id 不做名称映射；页面只是审计表的只读视图，CSV 不是防篡改证据。详见
[ADR-0063](decisions/0063-session-restore-audit-console.md)。

---

## W6 后补：会话恢复审计列表总数（ADR-0064）

审计管理页只能显示「已加载 N 条」；按用户/会话过滤后，管理员不知道命中多少条、
还要翻几页。沿用审批列表（ADR-0057）的「第一页附总数」口径，只给首屏计数，
不在每次「加载更多」时重复 COUNT。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores` 第一页（无 `cursor`）增加 `total`；后续页为 `null` |
| 口径 | 与列表相同的 `user_id`/`session_id` 过滤与管理员范围；`total` 与列表是两次查询，不是同一快照 |
| 存储 | `RunStore.count_session_restore_audits`：内存遍历过滤；PG `SELECT count(*)`，用户走 B-tree、会话走 JSONB GIN |
| 失败 | 计数失败返回 503 `DATABASE_UNAVAILABLE`，不用 0 冒充；旧后端没有 `total` 时前端退回已加载条数 |
| 前端 | 首屏显示「共 N 条」，未加载完追加「已加载 M 条」；切换/清除过滤、重试重新取第一页，`loadMore` 保留总数 |
| 范围 | 无迁移、无新索引；不做页码/跳页；审计统计聚合由 ADR-0065 补上；审计 CSV 导出由 ADR-0062 补上 |

验证：默认 **497 passed + 40 skipped**；真实 Postgres **534 passed + 3 skipped**；
Postgres + Redis **537 passed**；`ruff check` / `ruff format --check`（194 files）/
`mypy app`（113 files）通过；前端 **84 tests / 17 files**、`tsc --noEmit`、
`oxlint` 0/0（72 files）、`oxfmt --check` 80 files、`pnpm build` 通过。

已知边界：首屏多一次 COUNT，过滤少时可能扫描较多行；`total` 与当前页可能因并发
恢复/保留清理略有出入，以刷新后的列表为准；仍然没有页码/跳页，大审计量仍要靠
过滤或导出。详见 [ADR-0064](decisions/0064-session-restore-audit-total.md)。

---

## W6 后补：会话恢复审计统计（ADR-0065）

审计页能过滤、翻页、看首屏总数与导出，但回答不了「最近 30 天一共恢复了多少次、
涉及多少用户和会话」。列表总数只在某个过滤条件下有意义；要得到全局规模，管理员
只能清空过滤后逐页加载或导出后自己算。恢复审计保留 365 天，交接、容量评估和异常
排查需要一个窗口内的聚合视图。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores/stats?days=30`；`days` 1–365，默认 30，越界 422 |
| 窗口 | `[until - days, until]`，`until` 为服务端当前 UTC；`since`/`until` 原样返回 |
| 汇总 | `restores` 是审计行数（操作次数）；`sessions` 是 `restored_count` 之和；`users` 是去重操作者数 |
| 日趋势 | `daily` 按 `restored_at` 的 UTC 自然日聚合，只含有活动的日期，升序、不补零；`restores`/`sessions` 与总汇总一致 |
| 存储 | 无迁移、无新索引；复用 `idx_session_restore_audits_time`；一条汇总 + 一条按日分组，两条查询非同一快照 |
| 前端 | 审计页顶部「近 7/30/90 天」切换与三个汇总数字；统计跟随下方已应用的 `user_id`/`session_id` 过滤（ADR-0066），无过滤时显示全部用户；不做图表/按天明细表 |
| 范围 | 不做统计缓存、统计 CSV、下载审计、可配置时区；按用户/会话过滤由 ADR-0066 补上 |

验证：默认 **499 passed + 40 skipped**；真实 Postgres **536 passed + 3 skipped**；
Postgres + Redis **539 passed**；`ruff check` / `ruff format --check`（194 files）/
`mypy app`（113 files）通过；前端 **85 tests / 17 files**、`tsc --noEmit`、
`oxlint` 0/0（72 files）、`oxfmt --check` 80 files、`pnpm build` 通过。无迁移。

已知边界：`restores` 是操作次数，不等于会话数；统计默认全局，按已应用
`user_id`/`session_id` 过滤由 ADR-0066 补上；365 天窗口可能较慢，当前不做缓存/
近似值；统计与列表/导出不是同一快照；旧后端无该接口时页面只显示统计错误，
不影响列表。详见 [ADR-0065](decisions/0065-session-restore-audit-stats.md)。

---

## W6 后补：会话恢复审计统计按过滤（ADR-0066）

ADR-0065 的统计是全局的，但列表、首屏总数与导出都支持 `user_id`/`session_id`；
管理员想看「这个用户最近 30 天恢复了多少次」时，统计卡却仍是全部用户，三个入口
口径不一致。统计接口直接复用列表的过滤条件，不新增表或聚合路径。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores/stats?days=30&user_id=&session_id=`；两个过滤可选，1–64，越界 422 |
| 口径 | 过滤同时作用于汇总与 `daily`；`users` 是过滤后的去重操作者数；不带过滤时为全局统计 |
| 存储 | 无迁移、无新索引；`user_id` 走 `(user_id, restored_at)`，`session_id` 走 JSONB GIN；仍是两条查询 |
| 前端 | 统计卡跟随下方已应用的列表过滤，无过滤显示「全部用户」，有过滤显示「当前过滤」；旧响应按独立 token 丢弃 |
| 范围 | 不做按天下钻、统计缓存/CSV/图表；日期范围由 ADR-0067 补上；统计失败不影响列表/导出 |

验证：默认 **499 passed + 40 skipped**；真实 Postgres **536 passed + 3 skipped**；
Postgres + Redis **539 passed**；`ruff check` / `ruff format --check`（194 files）/
`mypy app`（113 files）通过；前端 **85 tests / 17 files**、`tsc --noEmit`、
`oxlint` 0/0（72 files）、`oxfmt --check` 80 files、`pnpm build` 通过。无迁移。

已知边界：统计与列表/导出不是同一快照；过滤变化会重新请求统计；按
`session_id` 过滤时 `sessions` 仍是匹配行 `restored_count` 之和，可能大于 1；
仍不做按天/按小时下钻；日期范围查询已由 ADR-0067 补上；旧后端无该接口时
页面只显示统计错误。详见
[ADR-0066](decisions/0066-session-restore-audit-stats-filters.md)。

---

## W6 后补：会话恢复审计按日期范围（ADR-0067）

审计已经支持按用户/会话过滤和「最近 N 天」统计，但交接、事故复盘与月度对账
通常只有一段具体日期。列表、首屏总数、导出与统计现在共用 UTC 自然日闭区间
`restored_from`/`restored_to`，不新增表或索引。

| 事项 | 落地 |
|---|---|
| 接口 | 列表、`/export`、`/stats` 接受 `restored_from`/`restored_to`（`YYYY-MM-DD`）；两端同时提供，缺一端/倒置/超 365 天 422 `INVALID_RANGE` |
| 窗口 | 闭区间 `[from 00:00:00Z, to 23:59:59.999999Z]`；与列表 `restored_at` 和统计 UTC `daily` 一致 |
| 统计 | `days` 改为可选（默认 30）；有日期范围时不能同时传 `days`，返回的 `days` 为闭区间天数 |
| 游标 | 列表游标按需增加 `d: "from:to"`；不带范围时保持 `{t,i,u}`/`{t,i,u,s}`；换范围复用游标 400 |
| 存储 | 无迁移、无新索引，复用 `idx_session_restore_audits_time`；list/count/导出/统计同一组条件 |
| 前端 | 审计页增加起止日期输入并校验两端/顺序；统计卡与列表、导出跟随同一组已应用过滤，有范围时隐藏 7/30/90 快捷按钮；应用/清除过滤或切换统计窗口时立即清旧列表与旧统计 |

验证：默认 **500 passed + 40 skipped**；真实 Postgres **537 passed + 3 skipped**；
Postgres + Redis **540 passed**；`ruff check` / `ruff format --check`（194 files）/
`mypy app`（113 files）通过；前端 **85 tests / 17 files**、`tsc --noEmit`、
`oxlint` 0/0（72 files）、`oxfmt --check` 80 files、`pnpm build` 通过。无迁移。

已知边界：日期按 UTC 自然日解释，不随浏览器时区变化；365 天窗口可能覆盖大部分
审计行，当前不做额外索引/缓存；列表、计数与统计是独立查询，不是同一快照；
不支持单端开放区间、按小时/按天下钻、页码/跳页。旧后端会忽略未知的
`restored_from`/`restored_to` 参数，部署需前后端同版本。详见
[ADR-0067](decisions/0067-session-restore-audit-date-range.md)。

---

## W6 后补：审批统计聚合导出 CSV（ADR-0068）

审批统计页已有积压、等待、按日/按小时与分组，但只能看不能带走；交接与周报仍要
手工抄数字。统计是聚合形状，不能拿逐条审批 CSV 复原。新增一个同步导出接口，
复用现有 CSV helper，无迁移。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /approvals/stats/export?days=&group_by=`，与统计接口同参数、仅审批人；不接收 `cursor`/`limit` |
| CSV | 长表 `section,key,day,hour,count,avg_wait_ms,max_wait_ms,value`；`meta`/`summary`/`daily`/`hour`/`group` |
| 元数据 | `meta.days`、`meta.group_by`；响应头 `X-Export-Days`、`X-Export-Group-By`、`X-Export-Groups-Truncated` |
| 口径 | 日/小时稀疏、UTC；汇总与统计接口一致；分组最多 20 组，截断在内容和响应头都显式告知 |
| 格式 | 复用 `csv_document`：BOM + CRLF、ISO UTC、公式前缀转义；文件名 `approval-stats-{days}d-{group}.csv` |
| 前端 | 顶部「导出统计」按当前 7/30/90 天窗口与分组下载；切窗口/分组失效在途导出并提示窗口/截断状态 |
| 范围 | 同步、无条数上限（统计有界）、不做下载审计/异步/XLSX 多表 |

验证：默认 **502 passed + 40 skipped**；真实 Postgres **539 passed + 3 skipped**；
Postgres + Redis **542 passed**；`ruff check` / `ruff format --check`（194 files）/
`mypy app`（113 files）通过；前端 **86 tests / 17 files**、`tsc --noEmit`、
`oxlint` 0/0（72 files）、`oxfmt --check` 80 files、`pnpm build` 通过。无迁移。

已知边界：导出是当前窗口的只读快照，与统计页可能不是严格同一时刻；长表需要在
Excel 里按 `section` 筛选；分组超过 20 组时只导出前 20 组；不记录谁导出了什么，
也不支持异步任务/对象存储。详见
[ADR-0068](decisions/0068-approval-stats-export.md)。

## W6 后补：会话置顶（ADR-0069）

会话列表按最近活动排序，常用会话几天没有新 run 就会沉底。新增 per-user 置顶：
`pinned_sessions` 旁挂表 + 列表排序/游标扩展 + 行内置顶按钮；隐藏会话时同事务清置顶。

| 事项 | 落地 |
|---|---|
| 表 | `pinned_sessions(user_id, session_id, pinned_at)`，复合主键、无外键/额外索引；迁移 `0021` |
| 排序 | `GET /sessions` 先置顶、组内按 `(updated_at, session_id)` 倒序；搜索 `q` 同样适用 |
| 游标 | `{t,s,p}`；旧 `{t,s}` 缺 `p` 按 `false`；取满编码最后一条 `pinned` |
| 接口 | `POST/DELETE /sessions/{session_id}/pin`，204、幂等；别人/不存在/已移除一律 404 |
| 隐藏联动 | `DELETE /sessions/{session_id}` 同一事务删置顶并记 `was_pinned`；恢复时按容量尽力恢复（ADR-0108） |
| 前端 | 行内 Pin 按钮（`aria-pressed`、在途禁用）；旧后端无 `pinned` 字段时隐藏按钮 |
| 范围 | 不做拖拽排序、置顶数量上限、批量置顶、置顶审计 |

验证：默认 **503 passed + 40 skipped**；真实 Postgres **540 passed + 3 skipped**；
Postgres + Redis **543 passed**；`ruff check` / `ruff format --check`（196 files）/
`mypy app`（114 files）通过；前端 **87 tests / 18 files**、`tsc --noEmit`、
`oxlint` 0/0（73 files）、`oxfmt --check` 81 files、`pnpm build` 通过。
迁移 `0021` 往返通过。无前端手工验收。

已知边界：置顶组内按最近活动而不是置顶时间；置顶数量默认 50、可配；已隐藏会话恢复时
按容量尽力恢复置顶（ADR-0108，旧记录默认不恢复）；滚动升级期间新前端在旧后端上隐藏按钮、
旧前端忽略 `pinned` 字段。详见
[ADR-0069](decisions/0069-session-pin.md)。

---

## W6 后补：会话恢复审计统计 CSV 导出（ADR-0070）

审计统计卡（ADR-0065/0066/0067）只能看不能带走。新增
`GET /admin/session-restores/stats/export`：与统计同参数/同窗口，同步生成
`section,key,day,value` 长表 CSV，覆盖 `meta`/`summary`/`daily`，复用
`csv_document` 的 BOM/CRLF/公式防护。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-restores/stats/export`；`days` 与日期范围二选一，可带 `user_id`/`session_id` |
| 窗口 | 抽出 `_stats_window` 与 `/stats` 共用，避免两处边界漂移 |
| CSV | 长表 `section,key,day,value`；`meta`（days/since/until，带过滤时加对应的 `user_id`/`session_id`）、`summary`（restores/users/sessions）、`daily`（每日期 restores/sessions 各一行） |
| 响应头 | `X-Export-Days/Restores/Users/Sessions`；文件名 `session-restore-stats-{days}d-{UTC}.csv`；`Cache-Control: no-store` |
| 前端 | 统计卡「导出统计」按钮跟随当前窗口/过滤；切换窗口/过滤立即失效在途导出；成功提示/文件名按「近 N 天」或起止日期区分 |
| 范围 | 不做下载审计、异步导出、XLSX、统计与导出同一快照 |

验证：默认 **504 passed + 40 skipped**；真实 Postgres **541 passed + 3 skipped**；
Postgres + Redis **544 passed**；`ruff check` / `ruff format --check`
（196 files）/ `mypy app`（114 files）通过；前端 **89 tests / 18 files**、
tsc、`oxlint` 0/0（73 files）、`oxfmt --check` 81 files、`pnpm build` 通过。

已知边界：统计与导出是两次独立查询，可能相差一条新恢复；CSV 为长表，透视前需按
`section` 过滤；旧后端没有该端点时前端显示错误，不影响统计加载。详见
[ADR-0070](decisions/0070-session-restore-audit-stats-export.md)。

---

## W6 后补：审计日期范围快捷预设（ADR-0071）

审计页已有 UTC 起止日期（ADR-0067），但每次交接/复盘都要手填。本次只加前端快捷入口：
近 7/30/90 天、本月、上月；点击即按 UTC 自然日闭区间应用，不新增 API、不改统计/导出契约。

| 事项 | 落地 |
|---|---|
| 预设 | 近 7/30/90 天（含今天）、本月（月初至今天）、上月（完整上一 UTC 月，处理闰年） |
| 计算 | `auditDatePresets.ts` 纯函数；`now` 可注入，便于测试 |
| 交互 | 「快捷日期」按钮组；点击即 `applyFilters(range)`，保留用户/会话草稿过滤 |
| 范围 | 纯前端；不持久化、不改后端；手填日期仍可用 |
| 验证 | `tsc`、93/19、oxlint 75 files、oxfmt 83、build；后端未改 504+40 / 541+3 / 544 |
| 边界 | 仅 UTC；「本月/上月」按 UTC；预设不绕过 365 天上限与服务端 422；无自定义预设/记住上次选择 |

详见 [ADR-0071](decisions/0071-audit-date-presets.md)。

---

## W6 后补：会话批量移除（ADR-0072）

| 事项 | 落地 |
|---|---|
| 接口 | `POST /sessions/hide`，1–50 个、去重保序；返回 `{hidden,requested,items}` 逐条结果 |
| 语义 | 只处理本人会话；不存在/别人的 `hidden:false`，不区分；已移除仍 `hidden:true`（幂等） |
| 存储 | `RunStore.hide_sessions` 返回本人已移除集合；内存/Postgres 单事务；同事务清置顶 |
| 不做 | 无迁移/索引/审计；不按搜索条件批量移除；不跨页累积选择 |
| 前端 | 会话列表「管理」模式勾选当前已加载页，全选仅当前已加载页；行内确认后一次请求；成功后刷新列表与已移除折叠区，失败按 items 提示 |
| 验证 | 505+40 / 542+3 / 545；ruff 196 / mypy 114；前端 94/19、oxlint 75 files、oxfmt 83、build 通过 |
| 边界 | 选择只覆盖已加载页；隐藏仍无审计；恢复仍走 ADR-0049/0055 |

详见 [ADR-0072](decisions/0072-session-batch-hide.md)。

## W6 后补：会话置顶数量上限（ADR-0073）

| 事项 | 落地 |
|---|---|
| 上限 | 每个用户最多 50 个置顶；已置顶幂等，新增第 51 个拒绝 |
| 接口 | `POST /sessions/{id}/pin` 超限返回 `409 PIN_LIMIT_REACHED`；`DELETE` 不受影响 |
| 存储 | 内存与 Postgres 同口径计数；PG 在 `pin_session` 事务内先查已存在再 `count(*)`；无迁移 |
| 一致性 | 严格上限：PG 在事务内按用户取 advisory lock，串行化检查与插入；内存用 store 锁；并发不会超过 50；既有超限数据不回溯 |
| 前端 | 沿用置顶按钮；409 走现有 `sessionsError`；无新增 UI |
| 验证 | 506+40 / 543+3 / 546；ruff 196 / mypy 114；前端沿用 94/19 |
| 边界 | 上限固定 50，不提供环境变量/计数接口；置顶审计与拖拽排序仍未做 |

详见 [ADR-0073](decisions/0073-session-pin-limit.md)。

---

## W6 后补：置顶容量提示（ADR-0074）

ADR-0073 加了 50 个置顶上限，但前端在点击前不知道当前数量，只能先点一次再看到 409。
列表响应带上当前用户的置顶计数与上限，侧栏在达到上限时直接禁用未置顶行的置顶按钮。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /sessions` 每页增加 `pinned_count`（当前用户全部置顶数）与 `pin_limit`（50） |
| 语义 | 计数不受 `q`/游标影响；旧后端缺字段时前端不提前禁用，仍以 409 兜底 |
| 存储 | 内存/PG `count_pinned_sessions`；PG 隐藏与置顶共用用户级 advisory lock，避免残留置顶占用容量；无迁移，复用 `pinned_sessions` 主键前缀 |
| 前端 | 达到上限禁用未置顶行的置顶按钮并提示；已置顶行仍可取消；置顶/取消后刷新计数 |
| 验证 | 506+40 / 543+3 / 546；ruff 196 / mypy 114；前端 94/19 |
| 边界 | 上限固定 50；多标签页仍可能看到旧计数并点出 409；无独立容量页 |

详见 [ADR-0074](decisions/0074-session-pin-capacity.md)。

---

## W6 后补：审计页记住上次日期预设（ADR-0075）

ADR-0071 的快捷预设每次打开都要重新点。现在把**预设 ID**存到浏览器 `localStorage`，
下次打开审计页自动应用上次的 UTC 日期窗口；手填日期不保存，清除筛选会同时清掉记忆。

| 事项 | 落地 |
|---|---|
| 存储 | 键 `oncall.audit-date-preset.v1`，只存 `last7/last30/last90/thisMonth/lastMonth` |
| 读取 | 打开页面时校验枚举并自动应用；无效值/存储不可用按没有预设处理 |
| 写入 | 点击预设时写入；把日期改成非预设范围并「筛选」、或「清除」时删除记忆；只改用户/会话过滤不删除 |
| 范围 | 只影响审计页的日期预设；用户/会话过滤与统计窗口由 ADR-0078 补上，其他页面不记 |
| 验证 | 前端 96/19、tsc/oxlint/oxfmt/build 通过；后端未改，沿用 506+40 / 543+3 / 546 |
| 边界 | 按浏览器保存、不跨设备；共享电脑会继承上一位的预设；自动应用可能暂时隐藏窗口外数据 |

详见 [ADR-0075](decisions/0075-audit-preset-memory.md)。

---

## W6 后补：窄屏会话抽屉（ADR-0076）

窄屏（<640px）原来直接隐藏会话侧栏，没有替代入口，用户无法切换/新建会话。现在标题栏提供
菜单按钮，打开复用的 `SessionList` 抽屉；遮罩、Escape、选择会话或新会话都会关闭。

| 事项 | 落地 |
|---|---|
| 入口 | `<640px` 标题栏左侧菜单按钮（`aria-controls="session-list"`、`aria-expanded`）；≥640px 隐藏按钮、侧栏常驻 |
| 抽屉 | 复用同一个 `SessionList`，`fixed` + 遮罩，不复制列表/请求状态 |
| 关闭 | 点遮罩、Escape、右上角 X、选择会话、新会话；打开不改变当前 `sessionId` |
| 响应式 | 桌面端打开后变宽恢复常驻侧栏；抽屉开合不持久化，刷新收起 |
| 范围 | 不做手势滑动与动画；焦点陷阱、背景滚动锁定由 ADR-0077 补上 |
| 验证 | 前端 96/19、tsc/oxlint/oxfmt/build 通过（2893 modules，1.16s）；后端未改，沿用 506+40 / 543+3 / 546 |

已知边界：焦点陷阱与背景滚动锁定已由 [ADR-0077](decisions/0077-session-drawer-focus-trap.md)
补上；滑动关闭已由 [ADR-0104](decisions/0104-session-drawer-swipe-close.md) 补上，仍无过渡动画；不是独立路由，深链仍需应用内状态。详见
[ADR-0076](decisions/0076-session-drawer.md)。

---

## W6 后补：窄屏会话抽屉的焦点陷阱（ADR-0077）

ADR-0076 的抽屉只做了打开聚焦 X、关闭回菜单，没有焦点陷阱和背景滚动锁定；键盘用户按 Tab
会离开抽屉走到遮罩后的页面，移动端背景仍可能滚动。本 ADR 补上最小焦点陷阱与滚动锁定。

| 事项 | 落地 |
|---|---|
| 焦点 | 打开聚焦 X；Tab/Shift+Tab 在抽屉内循环；焦点在外部时拉回第一个/最后一个 |
| 实现 | `nextFocusTarget(elements, active, shift)` 纯函数 + `focusTrap.test.ts` 4 tests |
| 滚动 | `mobileOpen` 时 `document.body.style.overflow='hidden'`，遮罩 `touch-none`、抽屉 `overscroll-contain`，关闭/卸载恢复 |
| 语义 | 窄屏抽屉 `role="dialog"` + `aria-modal="true"`；遮罩 `tabIndex={-1}` |
| 响应式 | `matchMedia('(max-width:639px)')` 变宽时自动关闭，焦点移到桌面搜索框，避免残留锁定/遮罩 |
| 范围 | 不引依赖；滑动关闭由 ADR-0104 补上；不做抽屉动画；不锁主内容区 `inert` |
| 验证 | 前端 100/20、tsc/oxlint/oxfmt/build 通过（2894 modules，297ms）；后端未改，沿用 506+40 / 543+3 / 546 |

已知边界：焦点陷阱只覆盖键盘 Tab，不隔离屏幕阅读器虚拟光标；滑动关闭见 ADR-0104，仍无动画；DOM 查询、
滚动锁定与 resize 关闭无组件级自动化测试，需要真机验收。详见
[ADR-0077](decisions/0077-session-drawer-focus-trap.md)。

## W6 后补：审计页记住用户/会话过滤与统计窗口（ADR-0078）

ADR-0075 只记住日期预设。管理员按用户/会话排查后刷新页面，过滤条件仍会丢；统计窗口也每次
回到 30 天。本 ADR 用浏览器本地偏好记住这三项，不改服务端。

| 事项 | 落地 |
|---|---|
| 存储 | 键 `oncall.audit-filters.v1`，只存 `userId`/`sessionId`/`statsDays`（7/30/90）；不存日期范围/游标 |
| 读取 | 打开审计页时校验长度与枚举，恢复过滤条件、输入框和统计窗口；非法值/存储不可用按无记忆处理 |
| 写入 | 点「筛选」校验通过后写入；切换统计窗口写入；草稿输入未应用不写 |
| 清除 | 点「清除」删除记忆并把当前统计窗口恢复为 30；三项为默认空/30 时也删除键 |
| 范围 | 只影响审计页；日期预设仍由 ADR-0075 独立保存；不做服务端同步/跨设备 |
| 验证 | 前端 105/21、tsc/oxlint/oxfmt/build 通过；后端未改，沿用 506+40 / 543+3 / 546 |
| 边界 | 按浏览器保存、不跨设备；共享 profile 会继承上一位的过滤值；失效用户/会话可能得到空列表 |

详见 [ADR-0078](decisions/0078-audit-filter-memory.md)。

## W6 后补：刷新恢复上次会话（ADR-0079）

刷新页面后总是落回新会话，用户刚看过的诊断/引用/审批都要重新点开。本 ADR 用浏览器本地偏好
记住最后打开的会话 id，并在首屏列表确认它仍属于当前用户且可见时才恢复；不改服务端。

| 事项 | 落地 |
|---|---|
| 存储 | `localStorage` 键 `oncall.last-session.v1`，只存 `session_id`（trim、1–64）；不存正文/标题 |
| 写入 | 会话 id 变化时写入；新会话、隐藏当前会话、批量移除当前会话时清除 |
| 恢复 | `GET /sessions` 第一页返回后，仅当未恢复过、未进入会话、未发送、未手选且 id 在首页列表时打开 |
| 竞态 | `sessionSelectionStarted` 阻止迟到列表覆盖手选；`sessionIdRef`/`sendingRef` 防已开始对话后被覆盖 |
| 失败 | `getSessionRuns` 失败只提示「上次会话加载失败」，不清记忆、不阻塞新会话 |
| 范围 | 只覆盖首屏 20 条；已隐藏/删除/别人的会话不恢复；不跨设备；无后端/迁移 |
| 验证 | 前端 108/22、tsc/oxlint/oxfmt/build 通过；后端未改，沿用 506+40 / 543+3 / 546 |

详见 [ADR-0079](decisions/0079-last-session-restore.md)。

## W6 后补：切换账号时清理本地偏好（ADR-0080）

会话恢复、审计过滤、审计日期预设三个键都是全局 `localStorage`，同一浏览器换账号时会把上一位的
`user_id`/`session_id` 过滤和上次会话 id 带过来。保存新 token 时比较 JWT `sub`，subject 变了就清理
三个键；同 subject 续签保留偏好，不引入服务端存储。只要 token 字符串变化，保存后整页刷新，清掉
旧账号已加载的页面数据；其它标签页收到 `storage` 的 `oncall.token` 事件也会刷新。

| 事项 | 落地 |
|---|---|
| 判断 | `tokenSubject()` 只解析 JWT payload 的 `sub`，不验签、不参与鉴权；解析失败为 `null` |
| 触发 | `TokenDialog` 保存时，新 token 有合法 subject 且与旧 subject 不同（旧为空也算不同）才清理 |
| 清理 | `oncall.last-session.v1`、`oncall.audit-filters.v1`、`oncall.audit-date-preset.v1`；不动 `oncall.token` |
| 刷新 | token 字符串变化（换账号/清空/无效/同 subject 续签）都 `window.location.reload()`；同 token 不刷新；其它标签页监听 `storage` 的 `oncall.token` 事件刷新 |
| 保留 | 同 subject 续签不清理偏好；清空 token 不主动清，之后即使同账号重登也会因旧 token 为空而清一次 |
| 范围 | 只清三个已知键；不按账号命名空间存储、不跨设备、无后端/迁移 |
| 验证 | 前端 114/24、tsc/oxlint/oxfmt/build 通过；后端未改，沿用 506+40 / 543+3 / 546 |

详见 [ADR-0080](decisions/0080-local-preferences-on-account-switch.md)。

## W6 后补：会话置顶/取消置顶审计（ADR-0081）

`pinned_sessions` 只保留当前状态，取消置顶会删行，回答不了「谁在何时置顶或取消」。
新增 `session_pin_audits`，只在**显式状态变化**时写一行（重复置顶/取消、隐藏导致的
置顶清理不写），审计与置顶行写入同事务；管理员只读接口按用户/会话/动作过滤。

| 事项 | 落地 |
|---|---|
| 表 | `session_pin_audits(id, user_id, session_id, action, created_at)`；`action` CHECK 为 `pin`/`unpin`；无外键 |
| 索引 | `(user_id, created_at DESC)`、`(session_id, created_at DESC)`、`(created_at)` |
| 写入 | 只有状态真正变化才写；与 `pinned_sessions` 插入/删除同事务；失败回滚 |
| 接口 | `GET /admin/session-pins`；`user_id`/`session_id` 1–64、`action` 必为 `pin`/`unpin`、`limit` 1–200 默认 50；按时间倒序 |
| 范围 | 管理页见 ADR-0085、首屏总数见 ADR-0088；分页见 ADR-0082，导出见 ADR-0084；审计由 ADR-0083 接入 `RetentionSweeper`，默认独立保留 365 天 |
| 迁移 | `0022`；`upgrade → check → downgrade 0021 → upgrade` 往返 |
| 验证 | 默认 510+40、PG 547+3、Redis 550；ruff 200 / mypy 116；前端未改 114/24 |

详见 [ADR-0081](decisions/0081-session-pin-audit.md)。

## W6 后补：置顶审计列表游标分页（ADR-0082）

置顶审计只有 `limit`（最大 200），更早记录在管理端不可达；按 `(created_at, id)`
倒序增加 keyset 游标，游标绑定 `user_id`/`session_id`/`action` 过滤条件。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins` 增加 `cursor`（≤512）；`limit` 仍 1–200 默认 50；取满才给 `next_cursor` |
| 游标 | base64url JSON `{t,i,f?}`；`t` 时间、`i` 审计 UUID、`f` 为过滤条件 SHA-256 前 16 hex（不存原始 id，避免超 512）；换过滤复用旧游标 400 `INVALID_CURSOR` |
| 存储 | 内存/PG `list_session_pin_audits(before=(created_at, id))`；PG keyset `created_at < t OR (= AND id < i)` |
| 索引 | 复用 ADR-0081 的 `(created_at)`、`(user_id, created_at DESC)`、`(session_id, created_at DESC)`；无迁移 |
| 范围 | 管理页见 ADR-0085、首屏总数见 ADR-0088，仍无跳页；导出见 ADR-0084；无稳定快照，翻页期间新增可能重复/跳过 |
| 验证 | 默认 511+40、PG 548+3、Redis 551；ruff 202 / mypy 116；前端未改 114/24 |

详见 [ADR-0082](decisions/0082-session-pin-audit-pagination.md)。

## W6 后补：置顶审计接入保留清理（ADR-0083）

`session_pin_audits` 在 ADR-0081 里只增不删；治理审计也应到期回收，但不复用
事件/正文的 180 天保留期。新增独立的 `ONCALL_SESSION_PIN_AUDIT_RETENTION_DAYS`
（默认 365 天），接入 `RetentionSweeper` 的「恢复审计 → 置顶审计 → 计量」链路。

| 事项 | 落地 |
|---|---|
| 配置 | `ONCALL_SESSION_PIN_AUDIT_RETENTION_DAYS=365`；启动校验 >=1 |
| 清理 | `prune_session_pin_audits(created_before, limit, dry_run)`；按 `created_at` 先到先删，单批上限复用 `ONCALL_RETENTION_BATCH` |
| 执行 | `RetentionSweeper` 每轮追加一步，结果与 `prune --dry-run` 输出 `session_pin_audits_before`/`session_pin_audits`；跑满批次仍计 `retention_backlog_remaining` |
| 存储 | 内存按 `(created_at, audit_id)` 排序；PG `created_at < before ORDER BY created_at, id LIMIT`；dry-run 只计数 |
| 范围 | 独立保留期，不与事件/正文/恢复审计联动；无前端；导出由 ADR-0084 补上；迁移仍 `0022` |
| 验证 | 默认 512+40、PG 549+3、Redis 552；ruff 200 / mypy 116；前端未改 114/24 |

详见 [ADR-0083](decisions/0083-session-pin-audit-retention.md)。

## W6 后补：置顶审计 CSV 导出（ADR-0084）

置顶审计已有列表、游标分页和独立保留期，但管理员只能逐页浏览；交接/对账与保留期前
归档需要一次快照。新增同步 CSV 导出，与列表共用 `user_id`/`session_id`/`action` 过滤。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins/export`；同一组过滤，不接收 `cursor`/`limit`；最多 5000 条 |
| CSV | `audit_id,user_id,session_id,action,created_at`；BOM + CRLF、ISO 时间、公式注入前置单引号 |
| 响应 | `X-Export-Count`、`X-Export-Truncated`、`Cache-Control: no-store`；文件名带 UTC 时间 |
| 复用 | `app/core/csv.py` 的 `csv_document`；无迁移、无新索引 |
| 范围 | 同步、5000 行硬上限、不返回部分 CSV；无异步/下载审计；日期范围见 ADR-0086；前端页见 ADR-0085 |
| 验证 | 默认 514+40、PG 551+3、Redis 554；ruff 200 / mypy 116；前端未改 114/24 |

详见 [ADR-0084](decisions/0084-session-pin-audit-export.md)。

## W6 后补：置顶审计管理页（ADR-0085）

置顶审计已有列表、分页、保留清理与 CSV 导出，但只有管理员 HTTP 接口；交接/排障需要
手工拼 `curl` 和游标。新增 ConsolePage「置顶审计」只读页，复用现有接口，不新增后端。

| 事项 | 落地 |
|---|---|
| 入口 | ConsolePage 新增「置顶审计」Tab，路由 `/console/pins` |
| 过滤 | `user_id`/`session_id` 精确匹配（1–64），`action` 为 `pin`/`unpin`；空值不下发 |
| 列表 | 每页 20 条，按 `(created_at, id)` 倒序 keyset；`next_cursor` 时显示「加载更多」，首屏总数见 ADR-0088；无页码 |
| 表格 | 时间、用户、会话、动作；动作显示置顶/取消置顶，不展示正文 |
| 状态 | 应用/清除过滤立即清旧行与游标、失效在途列表/导出；导出只读已应用过滤；首屏失败只显示错误卡与重试，不叠加空态；空态只在成功空结果时显示 |
| 范围 | 只读；按日统计见 ADR-0087，首屏总数见 ADR-0088；无编辑/删除、会话详情跳转、下载审计；无迁移 |
| 验证 | tsc、117/25、oxlint 0/0（88 files/231 rules）、oxfmt 96 files、build 2900 modules/527ms；后端未改 514+40 / 551+3 / 554、ruff 200 / mypy 116 |

详见 [ADR-0085](decisions/0085-session-pin-audit-console.md)。

---

## W6 后补：置顶审计按日期范围过滤（ADR-0086）

审计列表/导出/管理页只能按用户/会话/动作筛，交接或事故复盘要按具体日期段查时只能
逐页翻。统一增加 UTC 自然日闭区间 `created_from`/`created_to`，列表、导出、游标与前端
表单同口径。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins` 与 `/export` 增加 `created_from`/`created_to`（`YYYY-MM-DD`） |
| 窗口 | 两端同时提供；`from <= to`；最多 365 天；`to=9999-12-31` 拒绝；单端/倒置/超长 422 `INVALID_RANGE` |
| 存储 | 内部半开 `[from 00:00Z, to 次日 00:00Z)`；复用 `idx_session_pin_audits_time`；无迁移 |
| 游标 | `{t,i,f?}`；`f` 的过滤指纹加入日期范围，换范围复用旧游标 400；旧无日期游标兼容 |
| 前端 | PinAuditPage 增加两个日期输入；应用前校验两端/顺序/365 天；清除同步清日期；导出只读已应用过滤 |
| 范围 | 快捷预设见 ADR-0091；不做可配置时区/异步导出/下载审计；按日统计见 ADR-0087 |
| 验证 | 默认 515+40、PG 552+3、PG+Redis 555、ruff 200 / mypy 116；前端 118/25、oxlint 88、oxfmt 96、build 2900 modules/262ms |

详见 [ADR-0086](decisions/0086-session-pin-audit-date-range.md)。

---

## W6 后补：置顶审计按日统计（ADR-0087）

置顶审计已有列表、过滤、分页、导出与保留清理，但回答不了「近 N 天置顶/取消置顶
有多少、涉及多少用户和会话」。增加全局窗口统计与 UTC 稀疏日趋势，管理页顶部展示。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins/stats?days=30`；`days` 1–365，默认 30 |
| 窗口 | `[until - days 天, until]`，`until=now(UTC)`；默认全局，跟随过滤见 ADR-0089 |
| 汇总 | `pins`/`unpins` 为显式状态变化次数；`users`/`sessions` 为窗口内去重数 |
| 日趋势 | `daily` 只含有活动的 UTC 自然日，稀疏不补零；`pins`/`unpins` 之和等于汇总 |
| 存储 | 内存遍历聚合；PG 用 `count(distinct)` 求用户/会话，再按 UTC 日期 + 动作分组；`pins`/`unpins` 从日行求和；无迁移 |
| 前端 | 管理页顶部「近 7/30/90 天」统计卡；四项汇总 + 最近 7 个有活动日期；默认全局，跟随过滤见 ADR-0089 |
| 范围 | 过滤统计见 ADR-0089；不做图表库、缓存、异步导出/下载审计 |
| 验证 | 默认 516+40、PG 553+3、PG+Redis 556、ruff 200 / mypy 116；前端 119/25、oxlint 88、oxfmt 96、build 2900 modules/588ms |

详见 [ADR-0087](decisions/0087-session-pin-audit-stats.md)。

---

## W6 后补：置顶审计列表首屏总数（ADR-0088）

置顶审计管理页只显示「已加载 N 条」，管理者不知道同过滤条件下总共有多少条；
审批列表与恢复审计列表已经采用「第一页返回总数、后续页为 null」的口径。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins` 第一页（无 `cursor`）返回 `total`；后续页为 `null` |
| 口径 | `total` 与列表使用同一组用户/会话/动作/日期过滤；不接收 `cursor`，不按游标截断；并发新增导致 `total < 已加载条数` 时返回 `null` |
| 存储 | `count_session_pin_audits` 与列表共用过滤；PG `count(*)` + 同一组 `where`；无迁移 |
| 失败 | 计数与列表同一 `try`；任一失败 503，不返回缺 `total` 的半成品 |
| 前端 | 首屏显示「共 N 条 · 已加载 M 条」；加载更多只增加 M；切过滤立即清空总数；旧后端无字段只显示已加载 |
| 范围 | 不做页码/跳页、缓存总数、异步计数；按日统计见 ADR-0087 |
| 验证 | 默认 516+40、PG 553+3、PG+Redis 556、ruff 200 / mypy 116；前端 119/25、oxlint 88、oxfmt 96、build 2900 modules/751ms |

详见 [ADR-0088](decisions/0088-session-pin-audit-total.md)。

---

## W6 后补：置顶审计统计跟随过滤与日期范围（ADR-0089）

置顶审计列表已支持用户/会话/动作/日期过滤，但统计接口只接受 `days`，页面筛选后
统计卡仍是全局数字。扩展统计端点复用列表过滤参数，并支持日期范围与 `days` 二选一。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins/stats`；`days` 可选 1–365 默认 30，或 `created_from`/`created_to`；可选 `user_id`/`session_id`/`action` |
| 窗口 | `days` 窗口 `[until-days 天, until]`；日期范围内部 `[from 00:00Z, to 次日 00:00Z)`，响应 `until=before-1µs`、`days` 为闭区间天数；二者同时传或只给一端 422 `INVALID_RANGE` |
| 汇总 | 过滤后 `pins`/`unpins` 只统计命中记录；`users`/`sessions` 为命中记录内去重数；`daily` 为命中记录的 UTC 稀疏日，求和等于汇总 |
| 存储 | 内存先过滤；PG 在汇总与日趋势共用的 `window` 子查询追加 `user_id`/`session_id`/`action`；复用 `idx_session_pin_audits_time`，无迁移 |
| 前端 | 统计卡跟随已应用过滤；无过滤时 7/30/90 天切换，带日期范围显示「按筛选日期（N 天）」；`PinAuditStatsCard.tsx` 独立，`PinAuditSections` 保持 ≤300 行 |
| 范围 | 不做图表库、缓存/物化；统计 CSV 见 ADR-0090；按小时分布见 ADR-0092；统计与列表两次查询，可能相差一条 |
| 验证 | 默认 516+40、PG 553+3、PG+Redis 556、ruff 200 / mypy 116；前端 26 files/125 tests、oxlint 125 files、oxfmt 133 files、build 2933 modules/324ms |

详见 [ADR-0089](decisions/0089-session-pin-audit-stats-filters.md)。

---

## W6 后补：置顶审计统计 CSV 导出（ADR-0090）

置顶审计统计卡已经跟随过滤，但数字只能看不能带走。新增统计长表 CSV 导出，
与恢复审计统计导出（ADR-0070）同格式；统计最多 365 天、每日两行，输出有界，
同步生成即可。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins/stats/export`；与 `/stats` 同参数/同窗口，不接收 `cursor`/`limit` |
| CSV | 长表 `section,key,day,value`；`meta`（days/since/until + 过滤字段）、`summary`（pins/unpins/users/sessions）、`daily`（每日期 pins/unpins 两行） |
| 口径 | 窗口与过滤复用 `_stats_window`；同步导出、不截断（最多 365 天）；`daily` UTC 稀疏、不补零 |
| 响应 | `X-Export-Days/Pins/Unpins/Users/Sessions`；文件名 `session-pin-stats-{days}d-{UTC}.csv`；`Cache-Control: no-store`；BOM/CRLF/公式防护复用 `csv_document` |
| 前端 | 统计卡「导出统计」按钮，使用已应用过滤与窗口；导出中禁用，成功/失败提示；过滤变化后隐藏旧提示；页面不新增状态 |
| 范围 | 不做异步导出/XLSX/下载审计；统计与导出两次独立查询，可能相差一条 |
| 验证 | 默认 517+40、PG 554+3、PG+Redis 557、ruff 200 / mypy 116；前端 26 files/127 tests、oxlint 125 files、oxfmt 133 files、build 2933 modules/346ms |

详见 [ADR-0090](decisions/0090-session-pin-audit-stats-export.md)。

---

## W6 后补：置顶审计日期快捷预设（ADR-0091）

置顶审计页只有两个日期输入；恢复审计页已有近 7/30/90 天、本月/上月快捷预设。
复用同一套 UTC 日期算法，给置顶页加一行快捷按钮，点击即写入草稿并立即筛选，
不改查询契约、不新增后端参数。

| 事项 | 落地 |
|---|---|
| 入口 | `PinAuditFilterCard` 顶部「快捷日期（UTC）」五个按钮：近 7/30/90 天、本月、上月 |
| 行为 | 点击把 `createdFrom`/`createdTo` 写入草稿，并调用与「筛选」相同的 `commitFilters`；立即清空旧列表/统计/导出提示 |
| 高亮 | `activeAuditDatePreset` 只在已应用 `filters.createdFrom/to` 与某预设完全相等时高亮；草稿未应用不提前高亮 |
| 记忆 | 由 ADR-0118 补上：独立 key `oncall.pin-audit-date-preset.v1`，不读写恢复审计页的 key；只存预设 ID |
| 组件 | 筛选卡拆到 `PinAuditFilterCard.tsx`，导出状态拆到 `usePinAuditExport.ts`；`PinAuditPage` ≤300 行 |
| 范围 | 不做自定义区间命名/保存、可配置时区；后端 365 天/UTC 校验不变 |
| 验证 | 前端 26 files/128 tests、tsc、oxlint 0/0（127 files）、oxfmt 135 files、build 通过；后端未改，沿用 517+40 / 554+3 / 557 |

详见 [ADR-0091](decisions/0091-pin-audit-date-presets.md)。

---

## W6 后补：置顶审计按小时分布（ADR-0092）

置顶审计统计已有 UTC 稀疏日趋势；管理员排值班时需要看小时级分布，判断活动是否
集中在交接班时段。复用审批统计（ADR-0058）的口径：按 UTC 小时（0–23）聚合，
同一小时跨多天合并，只列有活动的桶。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/session-pins/stats` 响应增加 `hourly`（最多 24 项）；不新增端点/参数 |
| 口径 | 与 `daily` 同窗口/同过滤；`hourly` 的 `pins`/`unpins` 之和等于汇总；UTC、稀疏、不补零 |
| 存储 | `SessionPinAuditStats` 加 `hourly`；内存按 UTC 小时分桶，PG 用 `extract(hour from timezone('UTC', created_at))` 分组，三条聚合在 `REPEATABLE READ` 快照中读取；复用 `idx_session_pin_audits_time`，无迁移 |
| CSV | 统计长表增加 `section=hourly`：`key` 仍为 `pins`/`unpins`，`day` 为 `HH:00`，保持固定四列 |
| 前端 | 统计卡在日趋势下增加「按小时（UTC）」标签；旧后端无 `hourly` 按空数组降级；不引图表库 |
| 范围 | 不做「日期 × 小时」热力图、图表库、缓存/物化；不改变窗口/过滤/权限 |
| 验证 | 默认 518+40、PG 555+3、PG+Redis 558、ruff 200 / mypy 116；前端 26 files/128 tests、oxlint 127 files、oxfmt 135 files、build 通过 |

详见 [ADR-0092](decisions/0092-session-pin-audit-hourly.md)。

---

## W6 后补：置顶上限可配置（ADR-0093）

ADR-0073 把单用户置顶上限固定为 50，ADR-0074 已把 `pinned_count`/`pin_limit`
透出给前端。固定值让不同规模的部署只能改代码；本 ADR 增加部署级环境变量，
不引入租户/用户级策略。

| 事项 | 落地 |
|---|---|
| 配置 | `ONCALL_SESSION_PIN_LIMIT`，默认 50；启动期拒绝 `< 1` |
| 注入 | `build_store` 把 `settings.session_pin_limit` 传给内存/PG store；两者暴露 `pin_limit` 属性 |
| 契约 | `GET /sessions` 返回实际 `pin_limit`；409 `PIN_LIMIT_REACHED` 带实际上限；不新增接口/迁移 |
| 语义 | 改配置重启生效；同一部署多副本应一致；调小后既有超限数据不回溯，仍可取消、不能新增 |
| 并发 | PG 仍按用户 `pg_advisory_xact_lock` 串行化；内存仍在 store 锁内完成，上限只改阈值 |
| 验证 | 默认 519+40、PG 556+3、PG+Redis 559、ruff 200 / mypy 116；前端未改 26 files/128 tests、build 通过 |

详见 [ADR-0093](decisions/0093-session-pin-limit-config.md)。

---

## W6 后补：CSV 导出下载审计（ADR-0094）

6 个 CSV 导出端点此前只返回文件，不记录谁在什么时候导出了什么范围；反向代理日志
看不到过滤条件、行数与截断。本 ADR 新增统一下载审计，作为管理治理证据。

| 事项 | 落地 |
|---|---|
| 表 | 迁移 `0023` 新增 `export_audits`：`id`/`user_id`/`resource`/`filters` JSONB/`row_count`/`truncated`/`created_at`；CHECK 限定 6 种资源与 `row_count >= 0`；三个时间索引；无外键 |
| 记录 | 6 个导出端点成功生成 CSV 后写入；`filters` 只存标量（状态/工具/用户/会话/日期/动作），不存行内容/工具参数/正文 |
| 失败语义 | 审计写入失败返回 503 `DATABASE_UNAVAILABLE`（fail closed），不返回无法留痕的文件；CSV 生成失败不写 |
| 读取 | 管理员 `GET /admin/export-audits`：`user_id`/`resource`/UTC 日期范围过滤，`(created_at,id)` keyset，首屏 total，非法游标 400、范围 422、计数/列表失败 503 |
| 前端 | ConsolePage「导出审计」只读页：用户/资源/日期过滤、20 条/页加载更多、行数与截断标识；不回放导出文件 |
| 范围 | 不做异步导出、单条详情、客户端下载确认；保留策略见 ADR-0095；审计列表导出见 ADR-0096；内容哈希见 ADR-0097 |
| 验证 | 迁移 `0023` 往返通过；默认 525+40、PG 562+3、PG+Redis 565；ruff 205 / mypy 119；前端 27 files/130 tests、lint 130、format 138、build 2937 modules |

详见 [ADR-0094](decisions/0094-export-download-audit.md)。

---

## W6 后补：导出审计保留清理（ADR-0095）

`export_audits` 只增不删，长期运行后随导出次数增长；本 ADR 按独立保留期接入清理。

| 事项 | 落地 |
|---|---|
| 配置 | `ONCALL_EXPORT_AUDIT_RETENTION_DAYS`（默认 365 天），启动期要求 `>= 1`；不新增迁移 |
| 清理 | `RunStore.prune_export_audits(created_before, limit=200, dry_run)`：内存/PG 按 `(created_at,id)` 取批删除；dry-run 只计数 |
| 链路 | `RetentionSweeper` 在置顶审计后、计量前执行；`RetentionResult`、`prune` CLI 与后台日志新增 `export_audits_before` / `export_audits` |
| 范围 | 不按资源类型分别保留，不做冷归档/按用户删除/导出文件回放；删除只发生在保留期之后 |
| 验证 | 默认 526+40、PG 563+3、PG+Redis 566；`ruff check`、`ruff format --check` 205 files、`mypy app` 119 files；前端未改 27 files/130 tests |

详见 [ADR-0095](decisions/0095-export-audit-retention.md)。

---

## W6 后补：导出审计列表 CSV（ADR-0096）

导出审计本身只能在线翻页，缺少可归档的离线快照；本 ADR 增加第 7 种资源
`export_audits` 与管理员 CSV 导出，且导出自身也写审计。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/export-audits/export`：与列表相同的用户/资源/UTC 日期过滤；不接收 cursor/limit；最多 5000 行 |
| CSV | 列 `created_at,user_id,resource,row_count,truncated,filters`；`filters` 为 JSON 字符串；复用 BOM/CRLF/公式防护 |
| 自审计 | 导出成功后写 `resource=export_audits` 记录；写失败 503，不返回文件；列表会多一条自身记录 |
| 迁移 | `0024` 只扩展 `ck_export_audits_resource` 到 7 种资源，不改字段/索引 |
| 前端 | ExportAuditsPage 增加「导出 CSV」，成功下载并刷新列表；不新增页面 |
| 范围 | 不做审计文件回放、单条再导出、异步任务、XLSX；保留仍按 ADR-0095 |
| 验证 | 默认 527+40、PG 564+3、PG+Redis 567；`ruff check`、`ruff format --check` 207 files、`mypy app` 119 files；前端 27 files/131 tests、lint 0/0（131 files）、format 139 files、build 2938 modules；迁移 `0024` 往返通过 |

详见 [ADR-0096](decisions/0096-export-audit-list-export.md)。

---

## W6 后补：导出 CSV 内容哈希（ADR-0097）

导出审计记录了行数与过滤条件，但没有绑定实际返回的 CSV，无法离线核对下载文件
是否被改动。本 ADR 给 `export_audits` 增加 `content_sha256`，记录服务端当时
返回内容的 SHA-256。

| 事项 | 落地 |
|---|---|
| 字段 | `export_audits.content_sha256 VARCHAR(64) NULL`；迁移 `0025` 只加列，旧记录不回填 |
| 计算 | `record_export` 接收 CSV 字符串，按 UTF-8（含 BOM/CRLF）计算 SHA-256，与审计同条写入 |
| 读取 | 管理员列表返回 `content_sha256`；审计 CSV 增加该列；页面显示前 12 位并用 `title` 展示完整值 |
| 范围 | 不保存 CSV 正文、不做 HMAC/签名、不在响应头返回哈希；旧记录保持空 |
| 验证 | 默认 527+40、PG 564+3、PG+Redis 567；`ruff check`、`ruff format --check` 207 files、`mypy app` 119 files；前端 27 files/131 tests、lint 131、format 139、build 2938 modules；迁移 `0025` 往返 |

详见 [ADR-0097](decisions/0097-export-content-hash.md)。

---

## W6 后补：工具配置变更历史按 UTC 日期范围筛选（ADR-0098）

ADR-0037 的工具变更历史只按工具查最近 N 条；安全/审计要固定「上周三」这类窗口时，只能
放大 limit 或去 grep 日志。本 ADR 给历史查询加 UTC 自然日范围，利用现有
`(tool_name, changed_at DESC)` 索引，无迁移。

| 事项 | 落地 |
|---|---|
| 存储 | `ToolSettingStore.history(name, *, limit=20, since=None, until=None)`；内存过滤后倒序截断，PG 追加 `changed_at >= since` / `< until` |
| 接口 | `GET /admin/tools/{name}/history?changed_from=&changed_to=`（UTC 日期，两端同时提供）；单端/倒置/超 365 天 `422 INVALID_RANGE` |
| 窗口 | `[from 00:00Z, to+1d 00:00Z)`；结束日整天包含；不改 `limit`（1–100）语义 |
| 前端 | 历史 Dialog 增加开始/结束日期与应用/清除；只在点击应用后查询；预校验两端与顺序；应用后丢弃旧响应 |
| 范围 | 不做读取审计、保留期调整；CSV 导出由 ADR-0099 补上，分页/总数由 ADR-0100 补上；关闭 Dialog 不持久化日期 |
| 验证 | 默认 530+41、PG 568+3、PG+Redis 571；ruff 207 / mypy 119；前端 27 files/133 tests、lint 131、format 139、build 2938 modules |

详见 [ADR-0098](decisions/0098-tool-history-date-range.md)。

---

## W6 后补：工具配置变更历史 CSV 导出（ADR-0099）

工具历史此前只能在 Dialog 里看，无法把固定窗口交给审计归档。新增管理员导出端点，
参数与历史列表一致，最多 5000 行；导出本身写下载审计，失败则 503（fail closed）。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/tools/{name}/history/export?changed_from=&changed_to=`；管理员，UTC 日期范围同 `/history` |
| CSV | `tool_name,changed_at,changed_by,source,before,after`；before/after 为排序 JSON；BOM/CRLF/公式防护复用 `csv_document` |
| 审计 | `resource=tool_setting_history`；`filters` 为 tool + 日期，`row_count` 为实际行数，`content_sha256` 为返回正文 SHA-256 |
| 资源 | `export_audits` CHECK 扩为 8 种，迁移 `0026`；降级先删该资源审计行再回 7 种 |
| 前端 | 历史 Dialog「导出 CSV」使用已应用日期；切筛选/关闭 Dialog 失效在途导出；提示条数与截断 |
| 范围 | 不提供分页/总数，超 5000 行只返回前 5000 行；不做异步/XLSX/产物下载 |
| 验证 | 默认 531+41、PG 569+3、PG+Redis 572；ruff / format 208、mypy 119；前端 27 files/135 tests、lint 131、format 139、build 2938 modules；迁移 `0026` 往返 |

详见 [ADR-0099](decisions/0099-tool-history-export.md)。

---

## W6 后补：工具配置变更历史分页与总数（ADR-0100）

历史查询只有 `limit`，窗口内超过 100 条无法继续看，也没有总数。本 ADR 增加 keyset 分页
`(changed_at, id)` 与首屏 total；无迁移，沿用现有索引。

| 事项 | 落地 |
|---|---|
| 存储 | `ToolSettingStore.history(..., before=(changed_at, id))`；`count_history(name, *, since, until)`；内存/PG 同口径 |
| 游标 | base64url JSON `{t,i,f}`；`f` 为工具名+日期窗口 SHA-256 前 16 hex；换筛选 `400 INVALID_CURSOR` |
| 接口 | `GET /admin/tools/{name}/history?limit=&cursor=&changed_from=&changed_to=`；首屏 `total`，后续 `null`；取满且还有更多才给 `next_cursor` |
| 并发 | 计数/列表非同一快照，`total < len(items)` 时 total 降级 `null` |
| 前端 | 历史 Dialog 显示「共 N 条 · 已加载 M 条」，有 `next_cursor` 时「加载更多」；切日期/关闭取消在途请求 |
| 范围 | 不做页码/跳页、读取审计；变更人/来源过滤由 ADR-0101 补上，游标过期由 ADR-0102 补上；导出仍是一次最多 5000 行 |
| 验证 | 默认 532+42、PG 571+3、PG+Redis 574；ruff 208 / format 208 / mypy 119；前端 27 files/136 tests、lint 132、format 140、build 2939 modules |

详见 [ADR-0100](decisions/0100-tool-history-pagination.md)。

---

## W6 后补：工具配置变更历史按变更人/来源过滤（ADR-0101）

ADR-0100 的分页只能按工具名/日期窗口收窄；管理员复核一次矩阵调整或某人的操作时仍要翻页
肉眼筛，导出也无法直接按「谁改的/从哪改的」交付。本 ADR 增加精确等值过滤，列表、total、
游标与导出共用同一口径；无迁移。

| 事项 | 落地 |
|---|---|
| 存储 | `history`/`count_history` 增加 `changed_by`/`source`；内存/PG 同口径；`total` 为过滤后数量 |
| 游标 | 指纹纳入工具名、日期、`changed_by`、`source`；改任一筛选复用旧游标 `400 INVALID_CURSOR` |
| 接口 | `/history` 与 `/history/export` 增加 `changed_by`（1–64）与 `source`（`tool|matrix`）；非法 source 422 |
| 前端 | Dialog 增加变更人输入/来源下拉；应用/清除同时作用于列表与导出；空态按已应用过滤提示 |
| 范围 | 不做模糊/多选变更人、不新增索引/迁移；导出审计记录本次过滤与哈希 |
| 验证 | 默认 533+42、PG 572+3、PG+Redis 575；ruff 208 / format 208 / mypy 119；前端 27 files/138 tests、lint 133、format 141、build 2940 modules |

详见 [ADR-0101](decisions/0101-tool-history-filters.md)。

---

## W6 后补：工具配置变更历史游标过期（ADR-0102）

ADR-0100 的游标只要筛选不变就一直可用，历史 Dialog 放很久后再翻页仍会从旧位置继续。
本 ADR 给游标加 1 小时有效期，过期后明确 `400 CURSOR_EXPIRED`，前端提示重新加载；无迁移。

| 事项 | 落地 |
|---|---|
| 游标 | base64url JSON 增加 `e`（Unix 秒，签发 + 3600）；缺 `e`/格式错仍 `INVALID_CURSOR` |
| 过期 | `e < now` 返回 `400 {"code":"CURSOR_EXPIRED"}`；接口仍先做管理员鉴权 |
| 范围 | 不做签名/HMAC/加密；TTL 默认 60 分钟、可由 `ONCALL_TOOL_HISTORY_CURSOR_TTL_MINUTES` 调整（ADR-0105）；导出不用游标 |
| 前端 | 「加载更多」失败保留已加载列表，显示错误；`CURSOR_EXPIRED` 时提供「重新加载」按钮（ADR-0103），按已应用筛选取第一页 |
| 验证 | 默认 533+42、PG 572+3、PG+Redis 575；ruff 208 / format 208 / mypy 119；前端 27 files/140 tests（ADR-0103 补 2 个错误码用例） |

详见 [ADR-0102](decisions/0102-tool-history-cursor-expiry.md)。

## W6 后补：工具历史游标过期后的原地重新加载（ADR-0103）

ADR-0102 过期后只显示错误，用户必须关闭 Dialog 再重新打开。本 ADR 在「加载更多」错误行旁
加「重新加载」，按已应用筛选重新取第一页；不自动重放、不改后端、无迁移。

| 事项 | 落地 |
|---|---|
| 错误码 | `ApiError` 增加可选 `code`；`toApiError` 解析统一错误体，无 code 的旧错误保持 `null` |
| 状态 | `HistoryState.loadMoreErrorCode` 记录加载更多失败的错误码；成功/新请求清空 |
| 按钮 | 仅 `CURSOR_EXPIRED` 显示「重新加载」；其他错误只显示消息，不提供误导性重试 |
| 范围 | 用 `appliedFrom/appliedTo/appliedBy/appliedSource` 取第一页，不自动重放；草稿会重置为已应用值；日期校验失败同时清旧游标错误 |
| 验证 | 前端 27 files/140 tests、oxlint 133 files、oxfmt 141 files、build 通过；后端沿用 533+42 / 572+3 / 575 |

详见 [ADR-0103](decisions/0103-tool-history-cursor-reload.md)。

## W6 后补：工具历史游标 TTL 可配置（ADR-0105）

ADR-0102 把游标有效期写成 1 小时常量。现场审计节奏不同：有的部署需要更短窗口减少陈旧翻页，
有的需要更长窗口跨天复核。本 ADR 把 TTL 改为部署配置，默认仍 60 分钟；无迁移。

| 事项 | 落地 |
|---|---|
| 配置 | `ONCALL_TOOL_HISTORY_CURSOR_TTL_MINUTES`，默认 60，允许 1–1440；启动时校验，越界拒绝启动 |
| 游标 | `e = 签发 Unix 秒 + TTL 秒`；解码仍比较绝对值，改配置不追溯已签发游标 |
| 边界 | 第 119/120 秒有效、第 121 秒 `CURSOR_EXPIRED`；缺 `e`/类型错仍 `INVALID_CURSOR` |
| 范围 | 不做按用户/按筛选的不同 TTL；不做滑动续期/签名；导出不用游标 |
| 验证 | 默认 534+42、PG 573+3、PG+Redis 576；ruff 208 / format 208 / mypy 119；前端未改 28 files/144 tests |

详见 [ADR-0105](decisions/0105-tool-history-cursor-ttl-config.md)。

## W6 后补：工具配置变更历史双向排序（ADR-0106）

ADR-0100 只支持从新到旧加载，并留下「是否需要跳到最早/最新」的待定。审计时经常要先看
窗口内最早的一次变更；本 ADR 在同一个端点加 `order`，复用同一窗口/过滤/总数与游标指纹。

| 事项 | 落地 |
|---|---|
| 参数 | `/history` 与 `/history/export` 增加 `order=latest|earliest`，默认 `latest` |
| 存储 | `latest` 用 `(changed_at,id) < before` 倒序；`earliest` 用 `(changed_at,id) > after` 升序；不新增索引/迁移 |
| 游标 | 指纹纳入 `order`，换排序复用旧游标 400 `INVALID_CURSOR`；`total`/`has_more` 语义不变 |
| 前端 | 历史 Dialog 增加「最新在前/最早在前」，应用后才改变列表；加载更多与导出都用已应用 order |
| 导出 | CSV 行序随 `order`；审计 filters 只在 `earliest` 时附加 `order=earliest` |
| 范围 | 不做页码/跳页、行号增量、游标签名；不持久化排序 |
| 验证 | 默认 534+42、PG 573+3、PG+Redis 576；ruff 208 / format 208 / mypy 119；前端 28 files/146 tests、build 2942 |

详见 [ADR-0106](decisions/0106-tool-history-order.md)。
## W6 后补：导出审计日期快捷预设（ADR-0107）

导出审计页只有手填起止日期，管理员核对最近导出行为时输入成本高。恢复审计页与
置顶审计页已有五个 UTC 日期预设；本 ADR 复用同一算法，把筛选卡抽出并加预设按钮。

| 事项 | 落地 |
|---|---|
| 预设 | 近 7/30/90 天、本月、上月；UTC 自然日闭区间，与导出 API 的 `[from 00:00Z, to+1d 00:00Z)` 对齐 |
| 交互 | 点击预设立即应用（合并当前用户/资源草稿后走同一 `commitFilters`）；日期仍要求两端同时选择 |
| 高亮 | 只由已应用过滤反推；手填日期但未筛选不提前高亮 |
| 状态 | 由 ADR-0118 补上：独立 key `oncall.export-audit-date-preset.v1`，刷新后自动应用上次预设；无后端/迁移 |
| 结构 | 筛选卡抽到 `ExportAuditFilterBar`，草稿/转换放到 `exportAuditDraft`，页面 ≤300 行 |
| 范围 | 不做带时刻的预设；上次预设记忆由 ADR-0118 补上；不改导出接口 |
| 验证 | 前端 29 files/149 tests、lint 139、format 147、build 2944；后端未改 534+42 / 573+3 / 576 |

详见 [ADR-0107](decisions/0107-export-audit-date-presets.md)。

---

## W6 后补：恢复已移除会话时恢复置顶（ADR-0108）

ADR-0069/0072 选择隐藏即清置顶、恢复后不恢复；实际使用中用户把常用会话从侧栏移除，
恢复后还要逐个重新置顶。ADR-0108 在隐藏行记录 `was_pinned`，恢复时按容量尽力恢复。

| 事项 | 落地 |
|---|---|
| 表 | `hidden_sessions.was_pinned BOOLEAN NOT NULL DEFAULT false`；迁移 `0027` 只加列，旧行默认 false |
| 隐藏 | 同一事务记录移除时是否置顶，再删 `pinned_sessions`；重复移除保留首次 `was_pinned` |
| 恢复 | 用户 advisory lock 内先 `DELETE ... RETURNING session_id, was_pinned`，清 restored 的置顶行，再按请求顺序与 `pin_limit - 当前置顶数` 尽力 `INSERT ... ON CONFLICT DO NOTHING` |
| 容量 | 容量不足的会话仍恢复，但保持未置顶；已有置顶不被挤掉 |
| 审计 | 恢复触发的置顶不写 `session_pin_audits`；显式审计仍只记用户 pin/unpin |
| 兼容 | 旧隐藏行 `was_pinned=false`，升级后首次恢复不自动置顶 |
| 范围 | 不做置顶时间恢复、不跨用户、不做批量置顶；无新表/索引 |

验证：默认 534+42、PG 573+3、PG+Redis 576；ruff 209 / format 209 / mypy 119；
前端未改 29 files/149 tests。迁移 `0027` 往返通过。

详见 [ADR-0108](decisions/0108-hidden-restore-pin.md)。

---

## W6 后补：窄屏会话抽屉左滑关闭（ADR-0104）

抽屉已有遮罩、Escape、X 等关闭路径，但移动端单手操作时右上角 X 较远；左滑是常见手势。
本 ADR 在松手时按总位移判定关闭，不做实时跟手动画，也不引入手势库。

| 事项 | 落地 |
|---|---|
| 阈值 | `DRAWER_SWIPE_CLOSE_PX=80`；左滑至少 80px 且水平位移 ≥ 垂直位移 1.5 倍 |
| 触发 | 仅 `mobileOpen` 且单指触摸；`touchstart` 记起点，`touchend` 用 `changedTouches[0]` 计算，`touchcancel` 清空；起手在输入/下拉/可编辑元素时不启动 |
| 行为 | 命中阈值调用 `onCloseMobile()`；不改变抽屉宽度、不做 transform、不阻止内部按钮/输入 |
| 范围 | 不支持右滑打开；不新增持久化、后端接口或迁移 |
| 验证 | 前端 28 files/144 tests、oxlint 0/0（135 files）、oxfmt 143 files、build 2941 modules；后端沿用 533+42 / 572+3 / 575 |

详见 [ADR-0104](decisions/0104-session-drawer-swipe-close.md)。

---

## W6 后补：恢复审计记录恢复置顶数（ADR-0109）

ADR-0108 让恢复时按容量尽力恢复置顶，但审计只记恢复会话数，管理员看不出「恢复成功但
容量不足未置顶」与「当时未置顶」的差异。

| 事项 | 落地 |
|---|---|
| 列 | `session_restore_audits.repinned_count INTEGER NOT NULL DEFAULT 0`（迁移 `0028`） |
| 值 | 恢复路径容量分配后实际插入的置顶数，`0 <= repinned_count <= restored_count`；不是 `was_pinned` 的数量 |
| 审计 | 恢复触发的置顶仍不写 `session_pin_audits`；`repinned_count` 只在本行记录 |
| 接口 | 管理员列表 JSON 与 CSV 增加 `repinned_count`；CSV 插在 `restored_count` 之后 |
| 前端 | 恢复审计表增加「恢复置顶」列；0 显示 `—` |
| 兼容 | 旧审计行无法回填，统一为 0；无新端点、无保留期变化 |

验证：默认 535+42、PG 574+3、PG+Redis 577；ruff 210 / format 210 / mypy 119；
前端 29 files/149 tests。迁移 `0028` 往返通过。

详见 [ADR-0109](decisions/0109-restore-repinned-count.md)。

## W6 后补：恢复审计统计的恢复置顶汇总（ADR-0110）

ADR-0109 让每条恢复审计记录实际恢复的置顶数，但统计卡只有操作/用户/会话三个汇总；
容量是否吃紧仍要逐行相加。ADR-0110 在统计接口、CSV 与前端统计卡补一个窗口内
`repinned` 总和，与既有 `restores`/`users`/`sessions` 同窗口、同过滤；当时不新增日趋势，按日 `repinned` 后由 ADR-0125 补上。

| 事项 | 落地 |
|---|---|
| 汇总 | `SessionRestoreAuditStats.repinned` 为窗口内 `repinned_count` 之和；内存遍历、PG `coalesce(sum(...),0)` |
| 接口 | `/admin/session-restores/stats` 增加 `repinned`，旧客户端可忽略 |
| CSV | `summary` 增加 `repinned` 行；响应头增加 `X-Export-Repinned` |
| 前端 | 恢复审计统计卡增加「恢复置顶」第四项，当时仅总数；按日小表由 ADR-0125 补上 |
| 范围 | 无迁移；旧审计行按 0 计算；不做按日/按小时/按用户趋势；未恢复置顶数提示见 ADR-0111 |

验证：默认 535+42、PG 574+3、PG+Redis 577；ruff 210 / format 210 / mypy 119；
前端 29 files/149 tests、build 2944 modules。用例锁定 7/30 天窗口的 0/3 与 CSV 汇总。

详见 [ADR-0110](decisions/0110-restore-audit-repinned-stats.md)。

---

## W6 后补：恢复审计统计卡标注未恢复置顶数（ADR-0111）

统计卡已有「恢复会话 / 恢复置顶」两个数字，但管理员仍要手算差值。前端按
`max(0, sessions - repinned)` 派生「未恢复置顶」数量，仅在大于 0 时显示一行提示；
只标注数量，不判断是原本未置顶还是容量不足。

| 事项 | 落地 |
|---|---|
| 派生 | `countUnrestoredPins(stats)` 纯函数；不改 API、不加迁移 |
| 展示 | 恢复审计统计卡在差值 > 0 时提示「其中 N 个恢复会话未恢复置顶（原本未置顶或容量不足）」 |
| 语义 | 不把差值称为失败；`repinned > sessions` 的异常值按 0 兜底 |
| 范围 | 不做比例条、按用户拆分；按日趋势由 ADR-0125 补上 |

验证：后端未改；前端 30 files / 152 tests、`tsc`、`oxlint`、`oxfmt --check` 149 files、
`pnpm build` 2945 modules。

详见 [ADR-0111](decisions/0111-restore-audit-unrestored-hint.md)。

---

## W6 后补：工具配置变更历史回滚（ADR-0112）

历史页只能看，误禁用/矩阵改错只能手工重建。新增
`POST /admin/tools/{name}/history/{change_id}/rollback`：读取该条历史的 `before`
快照写回；`before=null` 删除覆盖，代码已禁用的工具不能被回滚开启；真实变化追加一条
`source="tool"` 的新记录，不修改旧记录、不加迁移。

| 事项 | 落地 |
|---|---|
| 存储 | `get_history(name, change_id)` 按 id+tool 查单条；内存/PG 一致 |
| 权限 | 管理员；工具未注册 `404 TOOL_NOT_FOUND`；历史不属于该工具 `404 HISTORY_NOT_FOUND` |
| 目标 | `before=null` 删除覆盖；`{enabled, roles}` 重建覆盖，`roles=[]` 为所有登录用户 |
| 硬边界 | 代码禁用工具回滚开启返回 `422 TOOL_LOCKED`；与 PATCH 一致 |
| 历史 | 有变化才追加 `source="tool"` 记录；无变化/重复回滚不新增 |
| 前端 | 历史行「回滚」按钮打开差异预览 Dialog（ADR-0113）；确认后刷新工具列表与历史，提示结果 |
| 范围 | 不做批量回滚、矩阵整批撤销；不新增 `rollback` source |

验证：默认 **537 passed + 42 skipped**、PG-only **576 passed + 3 skipped**、
PG+Redis **579 passed**；`ruff check` / `ruff format --check` 210 files /
`mypy app` 119 files；前端 30 files / 153 tests、`oxlint`、`oxfmt --check`、
`pnpm build` 通过。

详见 [ADR-0112](decisions/0112-tool-setting-rollback.md)。

---

## W6 后补：工具配置回滚前的差异预览（ADR-0113）

ADR-0112 的 `window.confirm` 看不到 `before → after`；改为独立确认 Dialog，展示
记录时配置、回滚目标与「实际 before 可能不同」的提示，确认后才写入。只改前端，
不改后端/迁移。

| 事项 | 落地 |
|---|---|
| 数据 | 直接用历史列表已返回的 `ToolChange.before/after`，不额外请求 |
| 交互 | 回滚按钮打开 Dialog；取消/关闭不写；确认后执行并刷新历史 |
| 提示 | 记录时快照仅用于预览；实际写入 `before` 是执行瞬间当前配置（last-write-wins） |
| 范围 | 不做执行瞬间当前配置预取、角色 diff 高亮、批量回滚 |

验证：前端 **31 files / 157 tests**、`tsc`、`oxlint`、`oxfmt --check`、`pnpm build`
通过；后端未改。

详见 [ADR-0113](decisions/0113-rollback-preview.md)。

---

## W6 后补：工具回滚使用独立来源（ADR-0114）

ADR-0112 的回滚记录沿用 `source="tool"`，与普通启用开关混在一起；ADR-0113 的
待定项也提到是否给回滚独立来源。`tool_setting_changes.source` 已是 `String(16)`，
无需迁移，直接新增 `"rollback"`。

| 事项 | 落地 |
|---|---|
| 写入 | 回滚追加的新记录 `source="rollback"`；普通 PATCH 仍 `tool`，矩阵仍 `matrix` |
| 查询 | `/tools/{name}/history` 与 `/history/export` 的 `source` 枚举扩为 `tool|matrix|rollback`；游标指纹随筛选变化 |
| 旧数据 | 已有回滚记录保持 `source="tool"`，不回填；无法可靠推断 |
| 前端 | 来源 Select 增加「回滚」，历史行来源显示「回滚」；导出沿用同一筛选 |
| 范围 | 不做来源图标、旧记录人工标记、批量回滚；无迁移 |

验证：后端 `test_tool_history.py` 18 passed；默认 **537+42**、PG-only **576+3**、
PG+Redis **579**；前端 **31 files / 157 tests**、`tsc`、`oxlint`、`oxfmt --check`、
`pnpm build`（2946 modules）通过。

详见 [ADR-0114](decisions/0114-tool-rollback-source.md)。

---

## W6 后补：审批统计自动刷新（ADR-0115）

审批统计原本只在进入页面、切 7/30/90 天或分组时拉取；管理员停留页面盯积压时数据不会更新。
新增纯前端 30 秒轮询：仅在标签页可见时请求，重新可见立即补拉；显示「更新于 HH:mm:ss」与
手动「刷新」按钮；自动刷新失败保留上一份统计，手动刷新失败才清空。

| 事项 | 落地 |
|---|---|
| 触发 | 页面可见时每 30 秒；`visibilitychange` 变可见立即补拉 |
| 参数 | 沿用当前 `statsDays` 与 `statsGroup`；切窗口/分组重置定时器 |
| 展示 | 「更新于 HH:mm:ss」+「页面可见时每 30 秒自动刷新」；「刷新」按钮 |
| 失败 | 自动刷新静默保留旧统计；手动刷新失败回到空统计 |
| 范围 | 不做 SSE/WebSocket、服务端缓存、告警、推送、持久化；无后端/迁移 |

验证：前端 **32 files / 160 tests**、`tsc`、`oxlint` 0/0（145 files）、`oxfmt --check`
153 files、`pnpm build`（2947 modules）通过；后端未改。

详见 [ADR-0115](decisions/0115-approval-stats-auto-refresh.md)。

---

## W6 后补：审批统计自动刷新开关与失败提示（ADR-0116）

ADR-0115 的 30 秒轮询无法暂停，且自动刷新失败是静默的。本页增加「自动刷新：开/关」：
关闭时移除定时器与可见性监听，重新打开立即补拉；自动刷新失败显示「自动刷新失败，稍后
重试」，保留旧统计，手动成功或下一次静默成功清除；暂停前在途的失败不会重新点亮提示；
手动失败仍清空。开关默认开启；ADR-0122 起按浏览器持久化，切换账号清理。无后端/迁移。

| 事项 | 落地 |
|---|---|
| 开关 | 默认开；关闭即清 interval/visibilitychange，重开立即静默补拉 |
| 失败 | 自动失败保留旧统计并显示提示；手动失败清空统计/更新时间与提示 |
| 展示 | 「自动刷新：开/关」、暂停文案、失败提示 |
| 范围 | 不持久化开关、不做告警/推送/自定义间隔；无后端/迁移 |

验证：前端 **32 files / 161 tests**、`tsc`、`oxlint` 0/0（145 files）、`oxfmt --check`
153 files、`pnpm build`（2947 modules）通过；后端未改。

详见 [ADR-0116](decisions/0116-approval-stats-auto-refresh-toggle.md)。

---

## W6 后补：回滚预览读取执行瞬间当前配置（ADR-0117）

ADR-0113 的确认 Dialog 只有记录时快照与文字说明，看不到服务端当前配置。新增只读预览接口，
Dialog 打开时读取当前覆盖、目标、是否变化与是否可回滚；预览与执行之间仍可能被其他管理员
改配置，执行阶段重新读取并以执行瞬间为准。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/tools/{name}/history/{change_id}/preview`，仅管理员；只读 |
| 响应 | `current`/`target`/`changed`/`rollbackable`/`reason` |
| Dialog | 打开即读；读取中/失败/`changed=false`/不可回滚时禁用确认；显示记录时、执行瞬间与目标 |
| 执行 | 仍重新读取当前配置；代码禁用开启返回 422 `TOOL_LOCKED`；预览不写历史/审计 |
| 范围 | 不做批量预览、不加表/迁移；预览值不是 CAS/锁 |

验证：前端 **32 files / 162 tests**、`tsc`、`oxlint` 0/0（145 files）、`oxfmt --check`
153 files、`pnpm build`（2947 modules）通过；后端默认 537+42、PG-only 576+3、PG+Redis 579。

详见 [ADR-0117](decisions/0117-rollback-current-preview.md)。

---

## W6 后补：回滚预览附带代码默认配置（ADR-0120）

`current=null` 只表示「没有覆盖」，管理员看不到工具代码里的默认启用状态和默认角色。预览响应
增加 `code_default`，Dialog 增加「代码默认配置」行；`current=null` 时显示「无覆盖，按代码默认生效」。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /admin/tools/{name}/history/{change_id}/preview` 增加必填 `code_default` |
| 字段 | `enabled` 来自 `ToolSpec.enabled`；`roles` 来自 `ToolSpec.roles`，`[]` 表示所有登录用户 |
| 前端 | Dialog 展示代码默认；无覆盖时解释按默认生效，不把 `null` 误读为禁用 |
| 只读 | 不写历史/审计/配置；仍读取当前覆盖（库不可用 503），执行回滚仍以执行瞬间当前配置为准 |
| 范围 | 不新增表/迁移、不做批量预览；`code_default` 只用于确认预览 |

验证：后端默认 537+42（本次无 store/迁移改动，PG-only/PG+Redis 未重跑，沿用 ADR-0117 基线 576+3/579）；
ruff 210 / format 210 / mypy 119；
前端 33 files/167 tests、`tsc`、`oxlint` 0/0（148 files）、`oxfmt --check` 156 files、
`pnpm build`（2949 modules）通过。

详见 [ADR-0120](decisions/0120-rollback-code-default.md)。

---
## 每周固定动作

| 时点 | 动作 |
|---|---|
| 周一上午 | 看本周验收项，确认范围 |
| 每天结束 | 提交代码 + 更新 `docs/` 里对应章节的"实现状态" |
| 周三 | 自测一次端到端，早发现集成问题 |
| 周五 | 录 30 秒演示 GIF，发一条进度记录（为后面的文章积累素材） |

## 砍功能优先级（时间不够时从下往上砍）

1. 保留：三条剧本、工具治理、审批、引用溯源、成本计量、私有化部署
2. 可砍：移动端适配 → 知识库切片预览 → 工具 Schema 可视化编辑 → 运行列表分页
3. 可延后：Langfuse 集成、多副本部署、Tauri 桌面端、多 Agent 编排

## 里程碑检查点

| 检查点 | 判定 | 不达标怎么办 |
|---|---|---|
| W2 末 recall@5 < 0.6 | RAG 不成立 | 砍 rerank，先保引用与拒答；把召回问题写进复盘 |
| W3 末审批链路不通 | 核心价值缺失 | 砍掉只读诊断工具，保审批；必要时用轮询代替 SSE 续传 |
| W4 末成本对不上 | 计量不可信 | 先修埋点，宁可少统计也别统计错 |
| W5 末后台没做完 | 交付感不足 | 后台降级为"配置文件 + 只读页面" |
| W6 末跑不起来 | 交付失败 | 用 docker 全量打包，README 只保留一条命令 |


## W6 后补：置顶/导出审计页记住日期预设（ADR-0118）

恢复审计页从 ADR-0075 起记住快捷预设；置顶审计（ADR-0091）和导出审计（ADR-0107）页
只有预设按钮，刷新仍回空筛选。本 ADR 给这两页各加独立 key，记住上次预设。

| 事项 | 落地 |
|---|---|
| key | `oncall.pin-audit-date-preset.v1`、`oncall.export-audit-date-preset.v1`；恢复审计页仍用 `oncall.audit-date-preset.v1` |
| 读取 | 打开页面校验枚举并生成 UTC 日期窗口作为初始筛选，避免先空请求再切预设 |
| 写入 | 点击预设或「筛选」且日期区间精确匹配预设时写；手填非预设窗口/清除删除 |
| 保留 | 只改用户/会话/动作过滤不删除；三页互不覆盖 |
| 清理 | 切换账号时 `clearLocalPreferences` 删除两个新 key |
| 范围 | 只存预设 ID；不存手填的非预设日期；不跨设备；无后端/迁移 |

验证：前端 32 files / 163 tests、`oxlint` 0/0（145 files）、`oxfmt --check` 153 files、
`build` 2947 modules；后端未改 537+42 / 576+3 / 579。
详见 [ADR-0118](decisions/0118-audit-preset-memory.md)。


## W6 后补：置顶/导出审计页记住非日期过滤（ADR-0119）

ADR-0118 只记住两页的日期预设；用户、会话、动作（置顶/取消）以及导出页的资源过滤刷新仍丢。
本 ADR 给两页各加独立过滤 key，只存非日期字段，日期继续由 ADR-0118 管理。

| 事项 | 落地 |
|---|---|
| key | `oncall.pin-audit-filters.v1`、`oncall.export-audit-filters.v1`；与日期预设 key 分离 |
| 置顶页 | 记住 `userId`/`sessionId`/`action`（`all|pin|unpin`） |
| 导出页 | 记住 `userId`/`resource`（空字符串=全部资源） |
| 读取 | 打开时与日期预设合并为初始筛选；trim、id 长度 1–64、非法枚举忽略、损坏 JSON 回退空过滤 |
| 写入 | 点「筛选/应用」时写入本页 key；清除筛选同时删过滤与日期 key；只改日期时对象过滤保留 |
| 清理 | 切换账号时 `clearLocalPreferences` 删除两个新 key |
| 范围 | 不存日期、不跨页共享、不等同服务端权限；无后端/迁移 |

验证：前端 33 files / 167 tests、`oxlint` 0/0（148 files）、`oxfmt --check` 156 files、
`build` 2949 modules；后端未改 537+42 / 576+3 / 579。
详见 [ADR-0119](decisions/0119-audit-page-filter-memory.md)。

## W6 后补：工具配置变更历史批量回滚（ADR-0121）

| 事项 | 落地 |
|---|---|
| 接口 | `POST /admin/tools/{name}/history/batch-rollback`，`{change_ids:[..]}` 1–50 条，仅管理员 |
| 目标 | 去重后按 `(changed_at,id)` 升序，回滚到**最早选中记录**的 `before`；不是逐条撤销净效果 |
| 返回 | `tool_name` / `rolled_back` / `changed` / `target`；当前已等于目标时 `changed=false` |
| 历史 | 有变化时只追加一条 `source="rollback"`，不逐条写；旧记录不变 |
| 错误 | 未知工具/历史 404、员工 403、代码禁用工具不能开启 422 `TOOL_LOCKED`、库不可用 503 |
| 前端 | 历史行 checkbox 多选；选中 >0 显示「已选 N 条」+批量回滚；确认 Dialog 复用最早一条的预览；批量/单条执行中互相禁用选择与回滚，避免并发写 |
| 范围 | 不做逐条部分成功、跨工具批量、异步任务、额外批量预览接口；无迁移 |

验证：默认 **538 passed + 42 skipped**、PG-only **577 passed + 3 skipped**、PG+Redis **580 passed**；`ruff check`、`ruff format --check` 210 files、`mypy app` 119 files；前端 33 files/169 tests、build 2950 modules。

详见 [ADR-0121](decisions/0121-tool-history-batch-rollback.md)。

## W6 后补：审批统计自动刷新开关持久化（ADR-0122）

| 事项 | 落地 |
|---|---|
| 存储 | `localStorage` key `oncall.approval-stats-auto-refresh.v1`，值 `on`/`off` |
| 读取 | 默认 `on`；缺失/损坏/存储不可用按开启处理 |
| 生命周期 | 首次渲染读入；`setAutoRefresh` 同步写；切换账号 `clearLocalPreferences` 删除 |
| 范围 | 不做服务端同步、自定义间隔、告警/推送；无后端/迁移 |

验证：前端 33 files / 172 tests、`tsc`、`oxlint` 0/0（148 files）、`oxfmt --check` 156 files、`pnpm build` 2950 modules；后端未改 538+42 / 577+3 / 580。

详见 [ADR-0122](decisions/0122-approval-refresh-preference.md)。

## W6 后补：审批统计自动刷新间隔可配置（ADR-0123）

| 事项 | 落地 |
|---|---|
| 存储 | `localStorage` key `oncall.approval-stats-refresh-interval.v1`，值 `15`/`30`/`60` |
| 默认 | 30 秒；缺失、损坏、越界、存储不可用都回退 30 |
| 交互 | 统计区增加「自动刷新间隔」下拉；只重启本地定时器，不立即请求 |
| 语义 | 仍只在页面可见时轮询；关闭开关不启动定时器；重开立即补拉一次 |
| 生命周期 | `setRefreshInterval` 同步写 key；切换账号 `clearLocalPreferences` 删除 |
| 范围 | 不做低峰自动降频、跨设备同步；自定义秒数见 ADR-0124 |

验证：前端 33 files / 174 tests、`tsc`、`oxlint` 0/0（148 files）、`oxfmt --check` 156 files、`pnpm build` 2950 modules；后端未改 538+42 / 577+3 / 580。

详见 [ADR-0123](decisions/0123-approval-refresh-interval.md)。


## W6 后补：审批统计自定义刷新间隔（ADR-0124）

| 事项 | 落地 |
|---|---|
| 输入 | 15/30/60 秒仍是快捷档；选「自定义…」或直接输入 5–300 秒整数 |
| 校验 | 只接受整数；越界/非法值恢复当前值，读取时回退 30 |
| 存储 | 同 ADR-0123 的 `oncall.approval-stats-refresh-interval.v1`，不再新增 key |
| 交互 | 回车或失焦应用；只重启本地定时器，不立即请求 |
| 范围 | 不做低峰自动降频、跨设备同步；无后端/迁移 |

验证：前端 33 files / 174 tests、`tsc`、`oxlint` 0/0（149 files）、`oxfmt --check` 157 files、`pnpm build` 2951 modules；后端未改 538+42 / 577+3 / 580。

详见 [ADR-0124](decisions/0124-approval-refresh-custom-interval.md)。

## W6 后补：恢复审计统计的按日恢复置顶数（ADR-0125）

| 事项 | 落地 |
|---|---|
| 数据 | `SessionRestoreAuditDayStats` 增加 `repinned`；与 `restores`/`sessions` 同一 UTC 日/窗口/过滤 |
| 后端 | 内存按日累加 `repinned_count`；PG 日聚合增加 `coalesce(sum(repinned_count), 0)`；无迁移 |
| 接口 | `/stats` 的 `daily` 每项增加 `repinned`；统计 CSV 每个日期增加 `("daily","repinned",day,value)` |
| 前端 | 统计卡在总数下展示最近 7 个有活动的 UTC 日期（恢复/会话/置顶四列） |
| 范围 | 不做图表、按小时、未恢复置顶日均；日汇总之和与窗口总 `repinned` 一致 |

验证：后端 `test_admin_sessions.py` 14 passed；默认 538+42 / PG 577+3 / PG+Redis 580；前端 33 files/174 tests、`tsc`、`oxlint` 0/0（149 files）、`oxfmt --check` 157 files、`build` 2951 modules。

详见 [ADR-0125](decisions/0125-restore-audit-daily-repinned.md)。

## W6 后补：置顶审计统计窗口按浏览器记住（ADR-0126）

| 事项 | 落地 |
|---|---|
| 偏好 | `oncall.pin-audit-stats-window.v1` 只存 `7`/`30`/`90`；默认 30 不写 key |
| 初始化 | PinAuditPage 懒读偏好作为 `statsDays` 初始值；非法/损坏/存储不可用回退 30 |
| 写入 | 点 7/30/90 时写入；切回 30 删除 key |
| 清除 | 清除过滤同时清日期预设、非日期过滤与统计窗口 |
| 账号 | `clearLocalPreferences` 清该 key |
| 范围 | 不改 API/后端/迁移；不跨设备同步 |

验证：前端 34 files / 177 tests、`tsc`、`oxlint` 0/0（151 files）、`oxfmt --check` 151 files、`pnpm build` 2952 modules；后端未改 538+42 / 577+3 / 580。

详见 [ADR-0126](decisions/0126-pin-audit-stats-window.md)。
---

## W6 后补：审批统计窗口按浏览器记住（ADR-0127）

审批统计 7/30/90 天窗口原先每次打开都回 7 天，与自动刷新开关/间隔的本地记忆不一致。现在：

| 事项 | 落地 |
|---|---|
| 存储 | `localStorage` 键 `oncall.approval-stats-window.v1`，只存 `7`/`30`/`90`；默认 7 天或非法写入不写并删除，清除/切账号删除 |
| 读取 | 首屏惰性读；缺失/损坏/越界回退 7 |
| 写入 | 点击 7/30/90 后立即写；7 天删除键，回默认 |
| 范围 | 只影响审批统计窗口；不改自动刷新开关/间隔；不跨设备；无后端/迁移 |

验证：前端 35 files/180 tests、`tsc --noEmit`、`oxlint` 0/0（153 files）、`oxfmt --check` 161 files、`pnpm build` 2953 modules；后端未改 538+42 / 577+3 / 580。

详见 [ADR-0127](decisions/0127-approval-stats-window.md)。
---

## W6 后补：审批统计分组按浏览器记住（ADR-0128）

审批统计的「不分组/按工具/按审批人」原先刷新后回到不分组，与窗口偏好（ADR-0127）不一致。现在：

| 事项 | 落地 |
|---|---|
| 存储 | `localStorage` 键 `oncall.approval-stats-group.v1`，只存 `none`/`tool`/`approver`；默认 `none` 不写，非法写入按 `none` 删除 |
| 读取 | 首屏惰性读；缺失/损坏/非法值回退 `none` |
| 写入 | 切换分组先失效统计导出，再写 key；`none` 删除 key |
| 范围 | 统计卡与统计导出共用；不改窗口/自动刷新开关/间隔；不跨设备；无后端/迁移 |

验证：前端 36 files/183 tests、`tsc --noEmit`、`oxlint` 0/0（155 files）、`oxfmt --check` 163 files、`pnpm build` 2954 modules；后端未改 538+42 / 577+3 / 580。

详见 [ADR-0128](decisions/0128-approval-stats-group.md)。

---

## W6 后补：工具配置变更历史保留清理（ADR-0129）

`tool_setting_changes` 此前「长期保留」，管理 API 每次真正变化一行，表随操作次数无限增长。ADR-0129

新增独立保留期，默认 365 天，由 `RetentionSweeper` 按 `changed_at` 清理，不并入事件/正文/审批快照。

| 事项 | 落地 |
|---|---|
| 配置 | `ONCALL_TOOL_HISTORY_RETENTION_DAYS`，默认 365，必须 >= 1 |
| 清理 | `ToolSettingStore.prune_history` 按 `(changed_at,id)` 批量删除；`dry_run` 只计数 |
| 链路 | 顺序在导出审计之后、计量之前；结果含 `tool_history_before` / `tool_history` |
| 兼容 | 无迁移；超过保留期的历史不可回滚、不可导出 |
| 范围 | 不做冷归档/按工具保留；需要回滚的变更应在保留期内完成 |

验证：默认 **539 passed + 43 skipped**、PG-only **579 passed + 3 skipped**、PG+Redis **582 passed**；

`ruff check` / `ruff format --check` 211 files / `mypy app` 119 files；前端未改 36 files/183 tests、build 2954。

详见 [ADR-0129](decisions/0129-tool-history-retention.md)。

---

## W6 后补：工具历史保留清理时间索引（ADR-0130）

`tool_setting_changes` 原先只有 `(tool_name, changed_at DESC)` 索引；保留清理跨工具按 `changed_at` 裁剪，用不上该索引，会退化成全表扫描 + 排序。

| 事项 | 落地 |
|---|---|
| 索引 | 新增 `idx_tool_setting_changes_time (changed_at, id)`；保留按工具查询索引 |
| 迁移 | `0029` 只创建/删除索引，不改表结构 |
| 范围 | 不改清理语义、API、前端；真实数据量的 `EXPLAIN` 验证留待后续 |
| 兼容 | 可逆；无数据回填 |

验证：默认 **539 passed + 43 skipped**、PG-only **579 passed + 3 skipped**、PG+Redis **582 passed**；`ruff check` / `ruff format --check` 211 files / `mypy app` 119 files；前端未改 36 files/183 tests、build 2954。

详见 [ADR-0130](decisions/0130-tool-history-time-index.md)。

---

## W6 后补：会话列表翻页去重（ADR-0131）

会话列表用 `(updated_at, session_id)` keyset 游标翻页；翻页期间实时聚合/置顶状态变化时，已加载会话可能再次出现在后续页，直接拼接会产生重复行和 React key 冲突。

| 事项 | 落地 |
|---|---|
| 去重 | `mergeSessionPage(current, incoming)` 按 `session_id` 保留首次位置；较新 `updated_at` 的后页副本覆盖字段，页内重复保留第一个 |
| 接线 | `useSessionList.loadMore` 用它替换 `[...prev, ...page.items]`；首屏刷新仍整体替换 |
| 范围 | 只解决重复；旧游标跳过的页仍靠刷新重置，README 明说 |
| 兼容 | 纯前端，无 API/后端/迁移；空页返回原引用，避免无意义渲染 |

验证：前端 **37 files / 188 tests**、`tsc --noEmit`、`oxlint` 0/0（157 files）、`oxfmt --check` 165 files、`pnpm build` 2955 modules；后端未改 539+43 / 579+3 / 582。

详见 [ADR-0131](decisions/0131-session-page-dedup.md)。

---

## W6 后补：已移除会话列表显示移除时置顶（ADR-0132）

`hidden_sessions` 已保存 `was_pinned`（ADR-0108），但折叠区只显示标题/轮数/移除时间，用户看不到恢复后是否会重新置顶。

| 事项 | 落地 |
|---|---|
| 接口 | `GET /sessions/hidden` 的 `items[]` 增加只读 `was_pinned`；旧行默认 `false` |
| 存储 | 内存用 `_hidden_session_pins`；PG 直接读 `hidden_sessions.was_pinned`，与恢复逻辑同源 |
| 前端 | 移除时间后显示「移除时置顶（恢复按容量尽力）」；不承诺一定恢复 |
| 范围 | 无新表/迁移；不做恢复后预计置顶，实际以恢复结果为准 |

验证：前端 **37 files / 188 tests**、`tsc --noEmit`、`oxlint` 0/0（157 files）、`oxfmt --check` 165 files、`pnpm build` 2955 modules；后端未改 539+43 / 579+3 / 582。

详见 [ADR-0132](decisions/0132-hidden-session-pin-flag.md)。

---

### W6 后补：置顶超限提示（ADR-0133）

| 项 | 落地 |
|---|---|
| 触发 | `pinnedCount > pinLimit`（配置调小、既有置顶未清理） |
| 展示 | 会话侧栏顶部 warn 提示「已置顶 X 个，超过上限 Y 个；新置顶已禁用，请取消置顶或调高上限」 |
| 语义 | 只提示，不自动取消置顶；取消置顶始终可用；新增置顶仍由后端 409 兜底 |
| 范围 | 纯前端；不做一键清理超限、容量管理页 |
| 验证 | 默认 539+43 / PG 579+3 / PG+Redis 582；前端 38 files/191 tests、oxlint 159、format 167、build 2956 |

---

### W6 后补：已移除会话列表首屏总数（ADR-0134）

| 项 | 落地 |
|---|---|
| 接口 | `GET /sessions/hidden` 首屏增加 `total`；有 `cursor` 的后续页为 `null` |
| 计数 | `count_hidden_sessions` 与列表同口径（有 run、标题搜索）；计数/列表失败都 503 |
| 降级 | 两次查询非同一快照；`total < len(items)` 时置 `null`，避免「共 0 条 · 已加载 1 条」 |
| 前端 | 首屏显示「共 N 条 · 已加载 M 条」；`total=null` 时只显示已加载；单条恢复本地减一，批量恢复重拉首屏 |
| 范围 | 无迁移；不做页码/跳页、总数缓存、已移除排序切换 |

验证：默认 **540 passed + 43 skipped**、PG-only **580 passed + 3 skipped**、PG+Redis **583 passed**；ruff 211 / format 211 / mypy 119；前端 **38 files / 191 tests**、oxlint 159、format 167、build 2956。

### W6 后补：已办审批筛选按浏览器记住（ADR-0135）

| 项 | 落地 |
|---|---|
| 入口 | 审批中心「已办」筛选卡；待办不显示筛选 |
| 记忆 | `oncall.approval-filters.v1`：工具/审批人/决议开始/结束；只存已办 |
| 语义 | 进待办仍空筛选、不删记忆；切到已办恢复；三个已办状态间保留；清除/空筛选删 key |
| 校验 | trim、id ≤64、日期 `YYYY-MM-DD`；损坏 JSON/存储异常忽略 |
| 范围 | 不记状态、不写 URL、不跨设备；无 API/迁移 |

验证：前端 39 files / 198 tests、tsc、oxlint 161、format 169、build 2957；后端未改 540+43 / 580+3 / 583。

---

## W6 后补：恢复审计统计按日未恢复置顶数（ADR-0136）

`daily` 已有 `repinned`，但「恢复但未置顶」只能前端用 `sessions - repinned` 相减，CSV 与第三方调用方各自推导。现在服务端直接返回 `unrestored`：

| 事项 | 落地 |
|---|---|
| 数据 | `SessionRestoreAuditDayStats` 增加 `unrestored`；内存按日累加 `restored_count - repinned_count`，PG 用 `coalesce(sum(restored_count - repinned_count), 0)` |
| 接口 | `/stats` 的 `daily` 每项增加 `unrestored`；旧客户端可忽略 |
| CSV | 每个日期增加 `("daily","unrestored",day,value)`，列结构不变 |
| 前端 | 统计卡最近 7 个活动日表增加「未恢复」列；不再在前端相减 |
| 范围 | 不改窗口/过滤/权限/游标；不做按用户/会话拆分；无迁移 |

验证：默认 540+43 / PG 580+3 / PG+Redis 583；ruff 211 / format 211 / mypy 119；
前端 39 files/198 tests、`tsc`、`oxlint` 0/0、`oxfmt --check`、`build` 2957 modules。

详见 [ADR-0136](decisions/0136-restore-audit-unrestored.md)。

---

## W6 后补：恢复审计统计未恢复置顶总数（ADR-0137）

ADR-0136 只给 `daily` 增加 `unrestored`，窗口汇总仍要由调用方对 `daily` 求和。现在 `summary` 直接返回总量：

| 事项 | 落地 |
|---|---|
| 数据 | `SessionRestoreAuditStats` 增加 `unrestored`；内存/ PG 均累加 `restored_count - repinned_count` |
| 接口 | `/stats` 顶层增加 `unrestored`；与 `daily[*].unrestored` 求和一致 |
| CSV | `summary` 增加 `("summary","unrestored","",value)`，列结构不变 |
| 前端 | `SessionRestoreAuditStats` 类型同步字段；统计卡布局不变 |
| 范围 | 不改窗口/过滤/权限/游标；无迁移；统计仍读 `REPEATABLE READ` 快照 |

验证：默认 540+43 / PG 580+3 / PG+Redis 583；ruff 211 / format 211 / mypy 119；
前端 39 files/198 tests、`tsc`、`oxlint` 0/0、`oxfmt --check`、`build` 2957 modules。

详见 [ADR-0137](decisions/0137-restore-audit-unrestored-total.md)。

## W6 后补：恢复审计统计提示使用服务端未恢复数（ADR-0138）

ADR-0137 已把窗口 `unrestored` 放进统计 summary；前端提示仍从 `sessions - repinned`
派生，等于维护第二套口径。现在 `countUnrestoredPins` 优先使用服务端字段：

- 服务端返回有限数字时直接使用（0 也是有效值）；
- 字段缺失或 `NaN` 时回退 `max(0, sessions - repinned)`，覆盖滚动升级窗口；
- API/统计卡布局/文案不变，无迁移，后端无改动。

验证：`restoreAuditStats.test.ts` 5 用例；前端 39 files / 200 tests、`tsc`、
`oxlint` 0/0（161 files）、`oxfmt --check` 169 files、`build` 2957；后端沿用
540+43 / 580+3 / 583。

详见 [ADR-0138](decisions/0138-restore-audit-unrestored-source.md)。

## W6 后补：恢复审计统计导出补未恢复置顶响应头（ADR-0139）

ADR-0137 把 `unrestored` 放进统计 `summary`，但导出响应头仍只有 `Repinned`。现在
`GET /admin/session-restores/stats/export` 增加：

- `X-Export-Unrestored: <int>`，与 `X-Export-Repinned` 并列；
- 前端 `SessionRestoreAuditStatsExport` 解析该头，旧后端缺头按 0；
- CSV、查询参数、窗口、权限、下载审计均不变；无迁移。

验证：后端统计导出断言 `x-export-unrestored == "1"`；前端
`sessionAudits.test.ts` 断言 `unrestored: 3`；默认 540+43 / PG 580+3 /
PG+Redis 583；前端 39 files/200 tests、`tsc`、`oxlint`、`oxfmt`、`build`。

详见 [ADR-0139](decisions/0139-restore-stats-unrestored-header.md)。

## W6 后补：恢复审计统计卡显示未恢复置顶（ADR-0140）

ADR-0136/0137 已有按日与窗口 `unrestored`，ADR-0138 让提示优先使用服务端字段；但顶部四项汇总仍没有「未恢复」。ADR-0140 把统计卡顶部改为五项：

- 恢复操作、涉及用户、恢复会话、恢复置顶、未恢复置顶；
- 未恢复优先取服务端 `unrestored`，旧后端回退 `max(0, sessions - repinned)`；
- 原来提示里的数字改为解释「未恢复置顶包含原本未置顶与置顶容量不足（ADR-0108/0109）」；
- 只改展示，无 API/后端/迁移。

验证：前端 39 files/200 tests、`tsc`、`oxlint` 0/0（161 files）、`oxfmt --check` 169 files、`build` 2957；后端沿用 540+43 / 580+3 / 583。

详见 [ADR-0140](decisions/0140-restore-audit-card-unrestored.md)。

## W6 后补：已移除会话按移除时置顶过滤（ADR-0141）

已移除列表已有 `was_pinned` 与首屏总数，但只能逐条翻。ADR-0141 增加只读过滤：

- `GET /sessions/hidden?was_pinned=true|false`，缺省不过滤；
- 内存/PG 的 list、count、total 同口径；
- 带过滤的游标含 `w`，过滤变化后旧游标 `400 INVALID_CURSOR`；无过滤旧游标兼容；
- 折叠区「移除时：全部/已置顶/未置顶」，切换重置游标/总数/勾选，保留搜索词；
- 无迁移、无索引。

验证：默认 541+43、PG 581+3、PG+Redis 584；前端 39 files/201 tests、build 2957。


## W6 后补：已移除会话过滤记忆（ADR-0142）

ADR-0141 的「移除时是否置顶」过滤原先只存在组件状态，刷新后回「全部」。ADR-0142 用
`oncall.hidden-pin-filter.v1` 只记 `true`/`false`；隐藏会话触发的 `reset()` 只清折叠区状态、保留过滤，切换账号才清除；搜索词不记。
无后端、无迁移。

验证：前端 40 files/204 tests、tsc、oxlint 163、format 171、build 2958；后端沿用
541+43 / 581+3 / 584。


## W6 后补：未恢复置顶解释仅在非零时显示（ADR-0143）

ADR-0140 的解释行原先固定显示。ADR-0143 改为仅 `unrestoredPins > 0` 时显示，0 时仍保留指标，
避免暗示异常。纯前端、无迁移。

验证：tsc、oxlint、format、现有 204 个前端测试与 build。

## W6 后补：工具历史变更人前缀过滤（ADR-0144）

ADR-0101 的 `changed_by` 原为精确等值，记不全 `user_id` 时只能翻页。ADR-0144 改为前缀匹配：

| 事项 | 落地 |
|---|---|
| 存储 | 内存 `startswith`；PG `LIKE prefix%` + `autoescape`，`%`/`_` 按字面量处理 |
| 接口 | `/history` 与 `/history/export` 的 `changed_by` 语义改为前缀；空串仍 422 |
| 游标 | 指纹仍绑定 `changed_by` 字符串；换前缀复用旧游标 400 |
| 前端 | 输入框改「变更人（前缀）」；完整 id 仍可精确命中 |
| 范围 | 不做多选/全文模糊/大小写不敏感/新索引 |

验证：默认 541+43 / PG 581+3 / PG+Redis 584；ruff 211 / mypy 119；前端 40/204、build 2958。

---

## W6 后补：恢复审计统计卡活动日可展开（ADR-0145）

统计卡默认仍显示最近 7 个活动日；当 `daily` 超过 7 个时提供「查看全部 N 个活动日」，展开后可收回「只看最近 7 个活动日」。

- 范围：纯前端组件内状态；不持久化、不新增接口、不改统计语义、无迁移。
- 活动日仍为 UTC 稀疏日期，展开不补零；最多渲染 365 行。
- 验证：前端 41 files / 207 tests；`tsc`、`oxlint` 0/0（165 files）、`oxfmt --check` 173 files、`build` 2959 modules；后端未改 541+43 / 581+3 / 584。
---

## W6 后补：置顶/导出审计页记住手填日期范围（ADR-0146）

ADR-0118 只记住五个 UTC 预设；手填非预设区间刷新即丢。ADR-0146 把日期并入 ADR-0119 的过滤 key：

- 两页的过滤 key 增加可选 `createdFrom` / `createdTo`，两端同时存在才保存；预设 key 有有效值时优先。
- 清除过滤与切换账号同时删除过滤 key 与预设 key；旧版本无日期字段按无日期处理。
- 范围：纯前端；不新增接口 / 后端 / 迁移；日期格式只做 `YYYY-MM-DD` 语法校验，真实范围仍由后端 422 兜底。
- 验证：前端 41 files / 209 tests；`tsc`、`oxlint` 0/0（165 files）、`oxfmt --check` 173 files、`build` 2959 modules；后端未改 541+43 / 581+3 / 584。

---

## W6 后补：已移除会话搜索词按浏览器记住（ADR-0147）

折叠区的标题搜索原先只存在组件状态，刷新/收起/隐藏其他会话后回到空搜索。ADR-0147 新增独立 localStorage key：

- `oncall.hidden-session-query.v1` 只存搜索词；读取 trim、最长 100 字；空搜索删除 key。
- 打开/收起折叠区、隐藏其他会话、恢复会话后保留；用户主动清空搜索才删除。
- 切换账号由 `clearLocalPreferences` 清理；存储不可用时静默回退，搜索仍按当前输入工作。
- 范围：纯前端；不改查询契约/分页/游标/置顶过滤；无迁移。
- 验证：前端 42 files / 212 tests；`tsc`、`oxlint` 0/0（167 files）、`oxfmt --check` 175 files、`build` 2960 modules；后端未改 541+43 / 581+3 / 584。

---

## W6 后补：工单创建收集问题描述（ADR-0148）

`create_ticket` 原先只收标题/分类/优先级/资产，`tickets.description` 永远为空，自建工单详情没有「问题」行。本轮补上可选描述：

- `input_schema` 增加可选 `description`（1–500 字）；规则计划与模型计划缺省时用用户原句（截 500）补齐，模型显式值优先。
- `TicketRepository.create` 内存/PG 都写入 `tickets.description`；详情仍按 ADR-0038 展示，列表在标题后展示摘要（ADR-0149）。
- 旧工单不回填；描述与标题同边界（用户原句，最多 500 字），不新增脱敏/编辑能力。
- 范围：工具参数 + 计划 + 仓储；无迁移，不改审批/权限/回答格式。
- 验证：默认 543+43 / PG 583+3 / PG+Redis 586；`test_tickets.py`、`test_agent_graph.py`、`test_playbooks.py` 定向 25 passed；ruff 211 / format 211 / mypy 119。

---

## W6 后补：工单列表回答显示问题描述摘要（ADR-0149）

`query_tickets` 的列表回答原先只显示 id/状态/优先级/标题/日期，多张标题相似的工单无法区分。
ADR-0149 在回答层补摘要：

- 每行标题后追加 `；问题：<前 60 字>`；描述先折叠空白，避免多行输入撑乱列表。
- 描述与完整标题相同则不重复（旧规则计划可能把用户原句同时写进 title/description）。
- 标题仍显示前 60 字，但比较使用完整标题；完整描述仍在详情里看。
- 范围：纯回答层；不改工具 schema / API / 表 / 审批；无迁移。
- 验证：默认 543+43 / PG 583+3 / PG+Redis 586；`test_agent_graph.py` 19 passed；ruff 211 / format 211 / mypy 119；前端未改 42/212、build 2960。

---

### W6 后补：工单列表回答显示真实总数（ADR-0150）

| 事项 | 落地 |
|---|---|
| 问题 | `query_tickets` 的 `count` 是本次返回条数（受 `limit` 影响），finalize 却当作总数 |
| 仓储 | `count_for_requester(requester, *, status=None)`，内存/PG 与列表同过滤 |
| 工具 | 列表结果增加 `total` 与 `status`；`count` 仍表示本次返回条数 |
| 回答 | `total` 存在时「共有 N 张，先列最近 M 张」；有 `status` 时标注「你名下「已解决」工单共有 N 张」，避免把筛选数说成全部；缺失时回退旧文案 |
| 范围 | 只读、身份只来自 token；详情路径不变；无 API/迁移 |
| 验证 | 默认 543+43 / PG 583+3 / PG+Redis 586；ruff 211 / format 211 / mypy 119 |

---

### W6 后补：工单空结果按状态说明（ADR-0151）

| 事项 | 落地 |
|---|---|
| 触发 | `query_tickets` 带 `status` 过滤且结果为空 |
| 回答 | `你名下没有查到「已解决」工单。`；无 status 仍用旧文案 |
| 范围 | 只读回答层；不改工具/API/权限/表；无迁移 |
| 验证 | 默认 543+43 / PG 583+3 / PG+Redis 586；ruff 211 / format 211 / mypy 119；前端未改 42/212、build 2960 |

---

### W6 后补：工单列表显示处理人（ADR-0152）

| 事项 | 落地 |
|---|---|
| 触发 | `query_tickets` 列表结果带非空 `assignee` |
| 回答 | 行尾追加「处理人：{assignee}」；未分配不显示 |
| 范围 | 只读回答层；无迁移/API/前端 |
| 验证 | 默认 543+43 / PG 583+3 / PG+Redis 586；ruff 211 / format 211 / mypy 119 |

---

### W6 后补：工单列表显示完成日期（ADR-0153）

| 事项 | 落地 |
|---|---|
| 触发 | `query_tickets` 列表结果的工单有非空 `resolved_at` |
| 回答 | 创建日期后追加「完成：YYYY-MM-DD」；未解决不显示 |
| 范围 | 只读回答层；无迁移/API/前端 |
| 验证 | 默认 543+43；ruff 211 / format 211 / mypy 119 |

---

### W6 后补：工单查询按状态词过滤（ADR-0154）

`query_tickets` 的 schema 从 ADR-0029 起就支持 `status`，但规则计划只传 `limit`；
「我已解决的工单」「处理中的工单」会列出名下全部。

| 事项 | 落地 |
|---|---|
| 状态词 | `classify.py` 的 `TICKET_STATUS_FILTERS`：已解决/已完成→resolved，处理中/进行中→in_progress，待处理/未处理→open，已关闭/关单→closed；须同时带「工单/报修/单号」语境 |
| 意图 | `wants_ticket_status()` 把「状态词 + 工单语境」视为查单；「如何处理中文字符」不命中；「处理到哪」不带状态，仍查全部 |
| 计划 | `rule_plan` 列表分支带 `status`；有 `ticket_id` 时按单号查详情，不带状态 |
| 范围 | 只改规则计划；工具 schema/仓储/API 未改；无迁移 |
| 验证 | 默认 545+43 / PG 585+3 / PG+Redis 588；ruff 211 / format 211 / mypy 119 |

---

### W6 后补：工单查询索引（ADR-0155）

`query_tickets` 的列表与 `count_for_requester` 都按 `requester` 过滤、`created_at` 倒序；`tickets` 原先只有主键。

| 事项 | 落地 |
|---|---|
| 索引 | `idx_tickets_requester_created (requester, created_at DESC)`；`idx_tickets_requester_status_created (requester, status, created_at DESC)` |
| 迁移 | `0030` 只创建/删除索引，不改表结构/API/回答 |
| 范围 | 无前端变更；资产 `owner_id` 索引见 ADR-0156 |
| 验证 | 迁移 0030 往返；默认 545+43；PG+Redis 588；ruff 212 / format 212 / mypy 119 |

---

### W6 后补：资产查询 owner_id 索引（ADR-0156）

`query_cmdb` 按 `owner_id` 查本人资产；`assets` 原先只有主键，数据量增长后会全表扫描。

| 事项 | 落地 |
|---|---|
| 索引 | `idx_assets_owner (owner_id)` |
| 迁移 | `0031` 只创建/删除索引，不改表结构/API/前端 |
| 范围 | 不建 `(owner_id, status)` 组合索引；资产列表总数见 ADR-0157；分页/搜索、共享设备权限仍不做 |
| 验证 | 迁移 0031 往返；默认 545+43；PG+Redis 588；ruff 213 / format 213 / mypy 119 |

---

### W6 后补：资产列表回答显示真实总数（ADR-0157）

`query_cmdb` 最多返回 20 台，`finalize` 原先用返回条数当总数。

| 事项 | 落地 |
|---|---|
| 仓储 | `AssetRepository.count_for_owner(owner_id, *, asset_id=None)`，内存/PG 同过滤 |
| 工具 | `query_cmdb` 返回 `count` 与 `total`；只有取满 20 台才查 count |
| 回答 | `total > len(assets)` 时写「共有 N 台，先列 M 台（按资产号）」；单台/空/失败不变 |
| 范围 | 不做分页/搜索/共享权限；无 API/前端/迁移 |
| 验证 | 默认 546+43 / PG 586+3 / PG+Redis 589；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |

---

### W6 后补：资产查询按状态词过滤（ADR-0158）

`query_cmdb` 原先只支持资产号；用户问「我名下离线的资产」时会列出全部。

| 事项 | 落地 |
|---|---|
| 工具 | schema 增加 `status` enum `online/offline/repairing`；`AssetRepository.list_for_owner`/`count_for_owner` 同过滤 |
| 规则计划 | `asset_status_from_query` 映射「维修/故障/坏了 → repairing」「离线/掉线 → offline」「在线/正常 → online」；只在 `asset_check` 意图下生效 |
| 回答 | 有状态时「你名下「维修中」资产…」；空结果「没有查到「离线」资产」 |
| 范围 | 不做类型/位置/保修期组合、多状态；无 API/前端/迁移 |
| 验证 | 默认 549+43 / PG 589+3 / PG+Redis 592；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |

---

### W6 后补：资产查询按类型词过滤（ADR-0159）

`query_cmdb` 原先只支持资产号/状态；用户问「我的打印机」「维修中的显示器」时
会返回名下全部资产。

| 事项 | 落地 |
|---|---|
| 工具 | schema 增加 `asset_type` enum `laptop/desktop/monitor/printer/server`；仓储 list/count 同过滤 |
| 规则计划 | `asset_type_from_query` 只映射明确设备名（打印机/显示器/笔记本/台式机/服务器）；需出现在「我的/我名下」之后或句中有状态词；「电脑」不映射 |
| 回答 | scope 支持「状态 + 类型」：`你名下「维修中」的「显示器」资产`；空结果同口径 |
| 范围 | 不做位置/保修期/多类型/分页；无 API/前端/迁移 |
| 验证 | 默认 551+43 / PG 591+3 / PG+Redis 594；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |

---

### W6 后补：资产回答显示保修期（ADR-0160）

`query_cmdb` 已返回 `warranty_until`，但资产回答原先只写型号/资产号/状态；
用户问「我的电脑保修到什么时候」时拿不到日期。

| 事项 | 落地 |
|---|---|
| 触发 | `finalize` 从问句识别 `保修`/`过保`/`到期`/`保质` |
| 回答 | 单台与列表在状态后追加 `保修至 YYYY-MM-DD`；`warranty_until` 为空不显示 |
| 范围 | 不加参数/过滤/迁移；故障问句不追加；保修期过滤（如「下月过保」）未做（过保/在保两桶由 ADR-0167 补上，相对时间仍不做） |
| 验证 | 默认 552+43；PG 592+3 / PG+Redis 595 未重跑（按新增 1 测试推算）；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |

---

### W6 后补：资产回答显示位置（ADR-0161）

`query_cmdb` 已返回 `location`，但资产回答原先不显示；用户问「我的电脑在哪」时只能去后台查。

| 事项 | 落地 |
|---|---|
| 触发 | 问句含「在哪/位置/放在/位于/工位」；单台与列表共用 `extras` |
| 输出 | 状态后追加 `，位置 <location>`；空值不显示 |
| 范围 | 不加参数/过滤/迁移；位置过滤未做 |
| 验证 | `test_agent_graph.py` 30 passed；默认 554+43；ruff 213 / format 213 / mypy 119 |

---

### W6 后补：工单列表按优先级过滤（ADR-0162）

`query_tickets` 已支持按状态过滤，但没有优先级过滤；问「我的高优先级工单」仍列全部。

| 事项 | 落地 |
|---|---|
| 工具 | schema 增加 `priority` enum `P0/P1/P2/P3`；仓储 list/count 同过滤 |
| 规则计划 | `ticket_priority_from_query`：P0–P3、最高/高/普通/低优先级、紧急 → 对应 P 级；必须带「工单/单号」语境，「紧急报修」不命中 |
| 回答 | 状态+优先级拼 scope；空结果同 scope |
| 范围 | 不做多优先级、按优先级排序、日期组合；无迁移 |
| 验证 | 默认 557+43 / PG+Redis 600；PG-only 597+3 由同套件跳过 3 条 Redis 用例推得（未单独重跑）；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |

---

### W6 后补：工单列表按分类过滤（ADR-0163）

`query_tickets` 已支持状态/优先级过滤，但「我的网络工单」「打印机工单」仍列全部。

| 事项 | 落地 |
|---|---|
| 工具 | schema 增加 `category` enum `hardware/network/software/account`；仓储 list/count 同过滤 |
| 规则计划 | 分类词（网络/打印机/密码/软件）只在带「工单」时映射到 `category`；「打印机坏了」仍走知识/资产排查 |
| 回答 | 状态+优先级+分类拼 scope；空结果同口径 |
| 范围 | 不做多分类/分类统计；无迁移 |
| 验证 | 默认 560+43 / PG-only 600+3 / PG+Redis 603；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |
---

### W6 后补：工单列表与详情显示关联资产（ADR-0164）

工单列表已有工单号/状态/优先级/标题/日期/问题/处理人，但没有显示工单关联的资产；用户有多张相似工单时无法区分设备。

| 事项 | 落地 |
|---|---|
| 回答 | `_tickets_answer` 列表行与 `_ticket_detail_answer` 详情行都读取 `asset_id`，非空显示 |
| 范围 | 不做按资产筛选、不额外查询资产表；列表与详情同口径 |
| 验证 | 列表与详情用例均断言 `资产：PC-20481`；`test_agent_graph.py` 34 passed；默认 560+43；ruff 213 / format 213 / mypy 119 |
---

### W6 后补：工单按关联资产过滤（ADR-0165）

`query_tickets` 已支持状态/优先级/分类过滤，`tickets.asset_id` 也已存在，但「PC-20481 的工单」仍返回全部。

| 事项 | 落地 |
|---|---|
| 工具 | schema 增加 `asset_id`（1–32 字）；仓储 list/count 同过滤 |
| 规则计划 | `ticket_asset_id_from_query`：2–4 位字母 + 连字符 + 至少 3 位数字（`PC-20481`）；排除 `TCK-`；需带「工单/报修/单号」语境 |
| 回答 | scope 增加「资产 PC-20481 的」；空结果/总数标题同口径 |
| 范围 | 不做资产类型/位置查工单；无迁移 |
| 验证 | 默认 561+43 / PG-only 601+3（由跳过 3 条 Redis 用例推得）/ PG+Redis 604；ruff 213 / format 213 / mypy 119；前端 42/212、build 2960 |

---

### W6 后补：工单关联资产查询索引（ADR-0166）

ADR-0165 的按资产查本人工单与 count 使用 `requester + asset_id + created_at DESC`；原索引只有 requester/status 前缀。

| 事项 | 落地 |
|---|---|
| 索引 | `idx_tickets_requester_asset_created (requester, asset_id, created_at DESC)` |
| 迁移 | `0032` 只建/删索引；不改表 |
| 范围 | 无 API/前端/回答变更；不做 `asset_id IS NULL` |
| 验证 | 迁移 0032 往返；默认 561+43 / PG-only 601+3 / PG+Redis 604；ruff 214 / format 214 / mypy 119；前端 42/212、build 2960 |

### W6 后补：资产查询按保修状态过滤（ADR-0167）

`query_cmdb` 已支持资产号/状态/类型，但「我名下过保的资产 / 在保的笔记本」
仍返回全部；`warranty_until` 只用于回答展示，不能过滤。

| 事项 | 落地 |
|---|---|
| 过滤 | 仓储 list/count 增加 `warranty=expired\|active`；过期 `< UTC 今天`、在保 `>= UTC 今天`，空日期不进两桶 |
| 计划 | `asset_warranty_from_query`：过保/保修过期/保修到期 → expired；在保/未过保/保修中 → active，active 先匹配 |
| 回答 | scope 追加「（已过保）」/「（在保）」；`warranty_until` 是否展示仍由 ADR-0160 触发词决定 |
| 范围 | 不做相对时间窗口（如下月过保）、位置/保修/类型组合、分页；无迁移 |

验证：默认 564+44（tests=608）、PG-only 605+3、PG+Redis 608；ruff 214 / format 214 / mypy 119；前端 42/212、build 2960。


### W6 后补：资产查询按位置过滤（ADR-0168）

`query_cmdb` 已支持资产号/状态/类型/保修，但「我名下 3F 的资产 / 东区的笔记本」
仍返回全部；位置只用于回答补充。

| 事项 | 落地 |
|---|---|
| 过滤 | 仓储 list/count 增加 `location`；按 `-` 分段匹配，`3F`/`东区`/`3F-东区` 命中，`13F` 不命中 `3F` |
| 计划 | `asset_location_from_query`：楼层/区域 token，只在 `asset_check` 意图下传 `location` |
| 回答 | scope 增加「位于「3F」的」；空结果同口径；位置展示仍由 ADR-0161 触发 |
| 范围 | 不做位置字典/同义词、分页、跨用户、位置权限；无迁移 |

验证：默认 565+44（tests=609）、PG-only 606+3、PG+Redis 609；ruff 214 / format 214 / mypy 119；前端 42/212、build 2960。

### W6 后补：工单列表与详情显示分类（ADR-0169）

- 列表行与详情标题在状态/优先级后显示分类标签，空值显示「未分类」。
- 只改回答层；不新增查询参数、迁移或前端改动。

**验证**

- 默认 565 passed + 44 skipped；PG+Redis 609 passed。
- ruff 214 / format 214 / mypy 119；前端未改 42 files / 212 tests、build 2960。

### W6 后补：工单回答显示优先级中文标签（ADR-0170）

- 工单列表行/详情标题的优先级位从 `P0`–`P3` 改为「最高/高/普通/低优先级」。
- 只改回答层；筛选仍传代码，无 API/迁移/前端改动。

**验证**

- 默认 565 passed + 44 skipped；PG+Redis 609 passed。
- ruff 214 / format 214 / mypy 119；前端未改 42 files / 212 tests、build 2960。

### W6 后补：资产回答显示状态中文标签（ADR-0171）

- 单台/列表资产回答的状态位从 `online`/`offline`/`repairing` 改为「在线/离线/维修中」。
- 只改回答层；无 API/迁移/前端改动。

**验证**

- 默认 565 passed + 44 skipped；ruff 214 / format 214 / mypy 119。

### W6 后补：资产回答显示类型中文标签（ADR-0172）

- 单台/列表资产回答在资产号后显示「笔记本/台式机/显示器/打印机/服务器」。
- 只改回答层；无 API/迁移/前端改动。

**验证**

- 默认 565 passed + 44 skipped；ruff 214 / format 214 / mypy 119。

### W6 后补：资产回答按需显示 IP（ADR-0173）

- 问句含 `IP`/`ip地址`/`网络地址` 时，单台/列表资产回答追加 `IP x.x.x.x`。
- 只改回答层；无 API/迁移/前端改动。

**验证**

- 默认 566 passed + 44 skipped；ruff 214 / format 214 / mypy 119。

### W6 后补：资产回答区分在保与已过保（ADR-0174）

- 保修日期早于 UTC 今天时显示「已过保（日期）」，否则「保修至 日期」。
- 只改回答层；无 API/迁移/前端改动。

**验证**

- 默认 566 passed + 44 skipped；ruff 214 / format 214 / mypy 119。

### W6 后补：工单列表按 UTC 日期范围过滤（ADR-0175）

- `query_tickets` 支持 `created_from`/`created_to`（闭区间，含当天），规则计划识别
  「今天/昨天/最近 N 天/本周/本月」并带「工单」语境。
- 仓储 list/count 同过滤；无迁移。

**验证**

- 默认 570 passed + 44 skipped（tests=614）；PG-only/PG+Redis 在审阅修复后未重跑，按新增 1 条测试推算为 610+3 / 613。
- ruff 214 / format 214 / mypy 119。

### W6 后补：资产查询按 IP 精确过滤（ADR-0176）

- `query_cmdb` 增加 `ip` 精确过滤；规则计划在 IP + 资产语境下传参。
- 无迁移；仅本人资产。

**验证**

- 默认 572 passed + 44 skipped；PG/PG+Redis 未在当前审阅后重跑（按新增 2 测试推算 612+3 / 615）。
- ruff 214 / format 214 / mypy 119。


### W6 后补：工单日期范围支持上周/上个月/近一周/近一个月（ADR-0177）

- `ticket_created_range_from_query` 增加「上周」「上个月/上月」、滚动「近一周/近一个月/近三个月/近半年」与显式 `YYYY-MM-DD` / 区间、今年/去年、本季度/上季度；周月用 UTC 自然边界，滚动窗口含今天共 7/30 天，显式日期需含「工单」。
- 无迁移、无前端变更；仍要求「工单」语境，经 ADR-0175 的日期 scope 回答。

**验证**

- 固定 `today=2026-01-10` 的上周/上个月边界用例；默认 572 passed + 44 skipped。
- ruff 214 / format 214 / mypy 119。

### ADR-0178：工单列表按问句数量词返回

| 事项 | 落地 |
|---|---|
| 触发 | 「最近 3 张工单」「最新 1 条工单」等显式数量词 |
| 规则 | `ticket_limit_from_query` 提取 1–20，计划 `limit` 使用它 |
| 不变 | 单号详情、日期/状态/优先级/分类/资产过滤、回答字段 |
| 范围 | 不做「全部工单」翻页；问句没写数量仍默认 5 条 |
| 验证 | 默认 573+44；ruff 214 / mypy 119；前端 42/212 |

### ADR-0179：资产列表按问句数量词返回

| 事项 | 落地 |
|---|---|
| 触发 | 「最近 3 台资产」「查看 50 个设备」等显式数量词 |
| 规则 | `asset_limit_from_query` 提取 1–50；计划只在显式时传 `limit` |
| 不变 | 单资产详情、其他过滤、回答字段 |
| 范围 | 不做资产分页/全部资产翻页；默认仍 20 台 |
| 验证 | 默认 574+44；ruff 214 / mypy 119；前端 42/212 |

### ADR-0180：列表数量词支持「全部/所有」

- 工单「所有/全部工单」→ `limit=20`；资产「所有/全部设备」→ `limit=50`。
- 仍受工具 schema 上限约束，超过时由既有 total 说明截断；无迁移。

## W6 后补：工具历史筛选记忆（ADR-0181）

- 工具变更历史 Dialog 按工具记住日期范围、变更人前缀、来源与排序；一个 `oncall.tool-history-filters.v1` key，值为 `{tool: filters}`，最多 20 个工具，超出淘汰最久未写入项。
- 单端/倒置日期整对丢弃；清除筛选删除 key；关闭 Dialog 保留，切换账号清理。
- 纯前端，无 API/迁移。


## W6 后补：工单列表按关键词过滤（ADR-0182）

- `query_tickets` 增加 `keyword`（2–40 字），标题或描述包含即命中，不区分大小写；`%`/`_`/`\` 按字面量。
- 规则计划只识别「标题/描述/问题 + 包含/含有/提到」的显式说法，且问句必须带「工单」。
- 回答 scope 增加「关于「X」的」；空结果/总数标题同口径。
- 无迁移、无新索引；默认 576+44、PG 616+3、PG+Redis 619（按新增 2 测试推算，PG 未重跑）。

## W6 后补：资产查询按型号过滤（ADR-0183）

- `query_cmdb` 增加 `model`（1–64 字），大小写不敏感包含匹配；`%`/`_`/`\` 按字面量。
- 规则计划只认显式「型号/机型 + 是/为/：」且带资产语境；回答 scope 显示「型号「X」的」。
- 无迁移、无新索引；内存/PG 同条件。

## W6 后补：工单关键词按字段过滤（ADR-0184）

- `keyword_field=title|description` 限定关键词只查标题或描述；不传仍两列都查。
- 规则计划按显式「标题/描述/问题」前缀传入；回答 scope 前缀「标题/描述关于「X」的」。
- 无迁移；内存/PG 同条件。
