# 命令

> 从 [AGENTS.md](../../AGENTS.md) 拆出：§3 命令（不要自己造脚本）。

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
