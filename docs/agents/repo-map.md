# 仓库地图

> 从 [AGENTS.md](../../AGENTS.md) 拆出：§2 仓库地图（含禁止事项）。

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
