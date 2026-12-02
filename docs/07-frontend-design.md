# 07 · 前端设计

## 1. 目标

前端在这个项目里的角色不是"画界面"，而是**把不可靠的 Agent 变成可理解的界面**：

- 让用户看到 Agent 在做什么（步骤、工具、参数）
- 让用户在关键处能拦住（审批、中断）
- 让断线、超时、失败都有明确出口（续传、重试、转人工）

## 2. 路由

| 路径 | 页面 | 阶段 |
|---|---|---|
| `/` | 对话（员工视角） | W1 D3 |
| `/runs` | 运行列表 | W4 D19 |
| `/runs/:id` | 运行详情 / 回放 | W4 D20 |
| `/console/kb` | 知识库管理 | W5 D21 |
| `/console/tools` | 工具注册 | W5 D22 |
| `/console/perms` | 权限矩阵 | W5 D23 |
| `/console/approvals` | 审批中心 | W5 D23 |
| `/console/cost` | 成本看板 | W4 D19 |
| `/console/audits` | 会话恢复审计 | W6 后补 |

> W4 已落地 `/runs`、`/runs/:id` 与 `/console/cost`：运行详情用 `runtimeReducer`
> 重放事件重建步骤/工具/消息，不重新执行 Agent；成本页按 day/model/user 分组，
> 直接调用 `/admin/cost/summary`。导航从「对话」扩展为 对话 / 运行 / 管理后台。
> 事件过了保留期（默认 180 天，ADR-0021）会被整场清理：详情页用 `events_pruned_at`
> 显示「事件已过保留期被清理」，时间线与工具调用标为不可用，摘要/计量/失败归因与最终回答（`run.output`）照常展示，引用角标退化为不可用。
> 回答引用的文档按当前可见性回收（ADR-0022）时，详情页用 `content_redacted` 显示
> 「引用的文档已不可见」并隐藏回答与回放（`output` 为 null、事件为空），`input`/摘要/计量照常；
> 提示里写明"可见范围恢复后内容自动恢复"，不要把它画成失败或已删除。
> 正文过了保留期（ADR-0023）时详情页用 `content_pruned_at` 显示「正文已过保留期，已清空」，
> 问题与回答都不再展示（`input` 是空串、`output` 为 null），只留摘要/计量/失败归因；
> 这种删除**不可恢复**，提示里不能写「恢复可见范围后内容自动恢复」——那是 ADR-0022 的语义。
>
> W5 已落地 `/console/kb`、`/console/tools`、`/console/perms`、`/console/approvals`：
> 这些页面与成本页都按路由懒加载，表格在小屏横向滚动。D25 的 iframe 嵌入形态**未做**：
> 它需要 `postMessage` 来源白名单与 CSP `frame-ancestors` 的部署决策，先不引入
> 一个说不清边界的外嵌入口。

> 本地偏好：`oncall.last-session.v1`（刷新恢复上次会话，ADR-0079）、
> `oncall.audit-filters.v1` 与 `oncall.audit-date-preset.v1`（审计过滤/日期预设，
> ADR-0075/0078）均按浏览器保存，不跨设备。TokenDialog 保存新 token 时解析 JWT
> `sub`，subject 变化（含从无 token 切换到有 subject）就清空这三个键，避免同一
> 浏览器换账号后继承上一位的会话/审计过滤值；同 subject 续签不清。token 字符串
> 变化后整页刷新，清掉旧账号已加载的页面数据；其它标签页收到 `storage` 的
> `oncall.token` 事件也刷新；清空 token 后即使同账号重登也会清一次偏好（ADR-0080）。
>
## 3. 状态机

Agent 界面最容易写崩的地方是"用一堆 boolean 拼状态"。这里用显式状态 + 转移表。

```ts
export type ChatPhase =
  | 'idle'               // 可输入
  | 'running'            // Agent 执行中
  | 'awaiting_approval'  // 等待人工审批
  | 'completed'          // 本轮完成
  | 'failed'             // 失败（可重试）
  | 'interrupted'        // 用户中断 / 断线
```

| 事件 \ 状态 | idle | running | awaiting_approval | completed | failed | interrupted |
|---|---|---|---|---|---|---|
| `SEND` | running | — | — | running | running | running |
| `run.started` | — | running | — | running | running | — |
| `step.*` / `tool.*` / `message.*` | — | running | — | — | — | — |
| `approval.required` | — | **awaiting_approval** | — | — | — | — |
| `approval.resolved` | — | running | running | — | — | — |
| `run.completed` | — | **completed** | — | — | — | — |
| `run.failed` | — | **failed** | failed | — | — | — |
| `ABORT`（用户） | — | interrupted | interrupted | — | — | — |
| `RECONNECTED` | — | running | running | — | — | **running** |
| `RESET` | idle | — | — | idle | idle | idle |

非法转移**直接丢弃并打日志**（不要 throw，线上会炸）。

实现：`src/features/chat/machine.ts`（纯函数 reducer + `TRANSITIONS` 表），配单测覆盖所有非法转移。

## 4. 流式客户端

不用 `EventSource`，因为需要 POST + 鉴权头：

```ts
const res = await fetch('/api/chat/stream', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
  body: JSON.stringify(payload),
  signal,                        // AbortController 支持用户中断
});
const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
```

解析要点：

1. 按 `\n\n` 分帧，**不要按 `\n`**（data 里可能有换行）
2. 每帧解析 `id:` / `event:` / `data:` 三类行
3. `: heartbeat` 注释行忽略，但可用于探测"连接是否还活着"
4. 缓冲区要处理"半帧"（上一次读到的最后一段可能不完整）

token 来源：v1 没有登录页，token 存在 `localStorage.oncall.token`，右上角「设置 Token」粘贴
（签发见 docs/11 §2.1）；`api/client.ts` 的 `authHeaders()` 统一注入，换 SSO 时只改这里。

## 5. 组件树

```
ChatPage（首屏列表确认后恢复上次会话，ADR-0079）
|-- SessionList            会话侧栏：新会话 + 标题搜索 + 最近会话（置顶优先、组内按最近活动）+ 加载更多（翻页按 session_id 去重，ADR-0131），点击回看并继续、行内置顶/取消置顶（旧后端无 `pinned` 字段时隐藏；达到上限时禁用未置顶行、仍可取消；超出上限时提示「已置顶 X 个，超过上限 Y 个」，ADR-0133；409 时显示错误）、行内重命名、行内确认后从列表移除、「管理」模式下勾选已加载页批量移除（全选仅覆盖已加载页；搜索/刷新后只保留仍可见的勾选，失败逐条提示）、已移除会话折叠区（置顶过滤按浏览器记住，ADR-0142）（标题搜索 + 分页 + 勾选批量恢复）；窄屏 <640px 由标题栏菜单按钮以抽屉打开（遮罩/Escape/右上角 X/选择或新会话/左滑关闭；打开聚焦 X、Tab 在抽屉内循环、背景滚动锁定、关闭回菜单按钮）（ADR-0030/0033/0039/0040/0041/0043/0047/0049/0055/0069/0072/0074/0076/0077/0104）
├─ MessageList             直接渲染（未做虚拟滚动）
│  ├─ UserMessage
│  ├─ AssistantMessage
│  │  ├─ MarkdownText      流式中渲染，代码块/表格
│  │  ├─ CitationList      角标 [1][2]，点击跳原文
│  │  │  └─ CitationPreviewDialog 全文按切片重组 + 引用段高亮（ADR-0018）
│  │  └─ RunTimeline       历史回答的工具/审批折叠区（ADR-0035，默认收起）
│  ├─ StepTimeline         step.started/completed
│  ├─ ToolCard             tool.call/result：参数、状态、耗时、错误
│  └─ ApprovalCard         approval.required
│     ├─ ArgsPreview       参数人类可读化（不是裸 JSON）
│     ├─ RiskBadge         风险等级
│     └─ Actions           批准 / 拒绝 / 本会话允许
├─ Composer                输入框，Enter 发送，Shift+Enter 换行
└─ ConnectionBanner        断线提示 + "正在恢复…"
```

> 已实现会话列表（ADR-0030）：左侧列出最近会话，点开可回看只读 transcript 并继续对话；
> 列表底部可「加载更多会话」，消息区顶部可「加载更早的对话」（keyset 游标，ADR-0033）。
> 打开会话与加载更早都只发**一次**请求（ADR-0036）：服务端批量返回正文、引用与运行过程，
> 前端不再逐条拉详情/事件。
> 历史回答的引用角标按快照还原、仍可点开全文预览（ADR-0031）；工具与审批不再以实时卡片
> 回放，而是正文下方的「运行过程」折叠区：按事件投影出工具参数/结果与审批状态，最多 20 项。
> 折叠区可按类型（工具/审批/异常）与工具名筛选，并在标题行汇总工具耗时、标出最慢一次调用
> （ADR-0045，纯前端计算，不额外请求）；审批卡片另显示从发起到决议的等待时长
> （ADR-0046，与工具耗时分开，不混进汇总）。
> 正文可见但事件已清理时显示「运行过程不可用」；正文被回收或正文缺失时不渲染折叠区，
> 避免把「内容不可见」误说成「过程已过保留期」（ADR-0035）。
>
> 视觉布局：App 外壳全宽（不再限制 `max-w-4xl`），会话侧栏 288px；会话行采用「标题 + 元信息」
> 两行结构，置顶/改名/移除收进 hover 浮层，避免操作按钮挤压标题；消息列最大 `3xl` 居中，
> 用户消息右对齐实色气泡、助手消息带 Bot 头像与浅色气泡；空态提供可点击的示例问题；
> Composer 为圆角卡片，状态与本轮成本在下方单独一行。
> 窄屏（<640px）会话栏改为抽屉：标题栏菜单按钮打开，遮罩、Escape、右上角 X、选择会话或新会话、左滑关闭；打开聚焦 X、Tab 焦点在抽屉内循环、背景锁定滚动，关闭焦点回菜单按钮；
> ≥640px 恢复常驻侧栏。刷新后仍不自动恢复上次会话（ADR-0076）。
> 会话可**行内重命名**（ADR-0040）：铅笔进入输入框，Enter 保存、Escape 取消，
> 最多 60 字；留空恢复默认标题。保存成功后按当前搜索词刷新第一页；标题只影响列表显示，
> 不改变 run、事件与排序。
> 会话也可从列表移除（ADR-0041）：垃圾桶按钮先展开行内确认，确认后 `DELETE`；
> 只影响列表与搜索，run/事件/审批仍按保留期保存，隐藏当前会话时切到新会话。
> 已移除的会话在侧栏底部「已移除的会话」折叠区里查看并恢复（ADR-0043/0047/0049）：首次展开才请求，
> 每条显示标题、轮数与移除时间；若移除时处于置顶，追加「移除时置顶（恢复按容量尽力）」，
> 只描述历史状态，不承诺恢复后一定置顶（ADR-0132）。折叠区可按「移除时：全部/已置顶/未置顶」
> 过滤（ADR-0141）；切换过滤重置游标、总数与勾选，搜索词按浏览器记住（ADR-0147）。折叠区里可再按标题搜索，底部「加载更多」走
> `(hidden_at, session_id)` keyset 游标；首屏显示「共 N 条 · 已加载 M 条」，
> 后续页只显示已加载条数（ADR-0134）。搜索/翻页都受请求 token 保护，旧响应不会覆盖新结果。
> 折叠区支持勾选（含「全选已加载」）后批量恢复，一次最多 50 个；成功后重新拉一页已移除列表
> 并刷新普通列表，部分成功以服务端结果为准；服务端返回 `items` 时，折叠区用中性提示
> 说明「已恢复 N 个；M 个未恢复（可能已被恢复或不在本人已移除列表）」，全部未恢复
> 时提示「没有会话被恢复」（ADR-0055）。
> 恢复只删 `hidden_sessions` 行，随后刷新普通列表。
> 过滤状态不持久化；仍未做「最近删除」排序。
> 仍未做消息虚拟滚动，长会话直接渲染（后续可加）。

通用样式原语（Button / Tag / Card / Alert / Tabs）在 `src/components/ui.tsx`，页面只做组合，不重复写按钮/标签样式（见 §11）。

管理后台：

```
ConsolePage（Tabs，路径 /console/:panel）
├─ KbPage         上传（含可见范围）、列表、切片预览、改可见范围、重建索引
├─ ToolsPage（历史 Dialog 的日期/变更人/来源/排序按工具在浏览器记住（最多 20 个工具），ADR-0181）      工具卡片、Schema 查看（只读）、启用开关、试调用、配置变更历史（ADR-0037；历史支持 UTC 日期范围筛选，ADR-0098；按已应用窗口导出 CSV，ADR-0099；keyset「加载更多」与首屏总数，ADR-0100；按变更人/来源过滤，ADR-0101；游标 1 小时过期，过期后原地重新加载，ADR-0102/0103；最新/最早双向排序，ADR-0106；历史回滚生成新记录，ADR-0112；回滚前差异预览与二次确认，ADR-0113；回滚记录来源独立，ADR-0114；预览 Dialog 读取服务端当前配置，ADR-0117；预览附带工具代码默认值，ADR-0120；多选历史批量回滚到最早选中记录之前，ADR-0121；批量/单条执行中互斥禁用选择与回滚；变更人按前缀过滤，ADR-0144）
├─ PermsPage      角色 × 工具矩阵（勾选即保存，变更同样进历史）
├─ ApprovalsPage  待办/已办可筛，逐条决议（理由 + 授权范围）；顶部积压/等待统计与 7/30/90 天窗口、按日趋势卡、按小时分布卡、按工具/审批人分组（ADR-0048/0050/0051/0058），页面可见时按 15/30/60 秒快捷档或 5–300 秒自定义间隔自动刷新（默认 30 秒）并显示「更新于」，可暂停，失败显示提示（ADR-0115/0116），开关与间隔按浏览器记住（ADR-0122/0123），统计窗口按浏览器记住（ADR-0127），分组维度按浏览器记住（ADR-0128），已办筛选按浏览器记住（ADR-0135）；列表支持「加载更多」keyset 翻页（ADR-0052）；第一页显示同状态/筛选口径的「共 N 条」，加载更多后显示已显示条数（ADR-0057）；已办按决议时间倒序、表头显示「决议时间」，待办仍显示到期时间（ADR-0053）；已办可按工具/审批人/决议日期筛选，筛选条件随游标绑定（ADR-0054）；「导出 CSV」按当前状态/已应用筛选下载（最多 5000 条，截断有提示，ADR-0056）；「导出统计」按当前 7/30/90 天窗口与分组下载长表（ADR-0068）；切换分组时等新数据返回再显示分组表
├─ AuditPage      会话恢复审计：按用户/会话精确过滤、UTC 日期范围过滤（ADR-0067）与近 7/30/90 天/本月/上月快捷预设（ADR-0071）、记住上次预设（ADR-0075）与用户/会话过滤、统计窗口（ADR-0078）、keyset 翻页（20 条/页）、第一页显示同过滤总数（ADR-0064）、恢复置顶数（ADR-0109）、恢复置顶汇总（ADR-0110）、未恢复置顶数提示与顶部五项汇总（ADR-0111/0140；数值优先取服务端 `unrestored`，回退派生，ADR-0138）与最近 7 个活动日按日恢复/会话/置顶/未恢复小表（ADR-0125/0136），可展开全部活动日（ADR-0145）、近 7/30/90 天统计卡（ADR-0065）且统计跟随已应用过滤（ADR-0066）、按当前过滤导出 CSV（最多 5000 条）与统计长表 CSV（ADR-0070）；应用过滤/切换统计窗口时立即清旧列表、旧统计与在途导出；只读，不显示正文（ADR-0059–0078）
├─ PinAuditPage   置顶审计：按用户/会话/动作/UTC 日期范围过滤、近 7/30/90 天/本月/上月快捷预设（一键应用并记住上次预设，ADR-0091/0118；记住用户/会话/动作过滤，ADR-0119；记住手填日期范围，ADR-0146；记住统计窗口，ADR-0126）、keyset 翻页（20 条/页）、第一页显示同过滤总数（ADR-0088）、按已应用过滤导出 CSV（最多 5000 条）；顶部统计卡跟随已应用过滤（置顶/取消次数、用户/会话数、最近活动日期与 UTC 小时分布），无过滤时 7/30/90 天切换，带日期范围时显示「按筛选日期」，可导出统计长表 CSV（ADR-0090/0092）；应用/清除过滤时立即清旧行与失效在途请求；只读，不显示正文（ADR-0085/0086/0087/0088/0089/0090/0091）
├─ ExportAuditsPage CSV 导出下载审计：按用户/资源/UTC 日期范围过滤、keyset 翻页（20 条/页）、第一页显示同过滤总数；表格展示导出时间/操作人/资源/行数（截断标识）/过滤条件，行数下方显示 `content_sha256` 前 12 位（完整值在 title，ADR-0097）；只读，不回放导出文件；保留 365 天（ADR-0095）；「导出 CSV」导出当前过滤的审计列表，导出自身写一条 `export_audits` 记录（ADR-0096）；顶部五个 UTC 日期预设，点击即按已应用过滤加载并记住上次预设（ADR-0107/0118）、记住用户/资源过滤（ADR-0119）、手填日期范围（ADR-0146）
└─ CostPage       日/模型/用户三段聚合 + 趋势图 + Top 花费 run + 个人日预算配置与今日账本用量（ADR-0026/0028）
```

## 6. 交互细节（这些才是"体验"）

| 场景 | 处理 |
|---|---|
| 流式输出中 | 光标闪烁，自动滚到底；用户手动上滚后**停止自动滚动** |
| 工具执行中 | 卡片显示 loading + 已耗时；超过超时阈值显示"可能较慢" |
| 审批 | 卡片置顶 + 页面 title 变化 + 声音提示（可关）；不能滚动走 |
| 中断 | 发送按钮变"停止"，点击后 abort + 发 `ABORT`，保留已收到内容 |
| 失败 | 显示 `error_code` 对应的人话 + "重试"按钮；重试会移除失败气泡、用**新的** `client_msg_id` 重发（原 id 会命中幂等回放，拿回同一条失败 run） |
| 断线 | 顶部条"连接已断开，正在恢复"，自动重连 + 补拉 |
| 引用 | 角标 hover 显示片段；点击打开 Dialog：按切片顺序展示全文、引用段高亮并滚到视野中央（`chunk_id` 优先、`ord` 兜底），加载失败退回片段并说明「不是全文」；只有登录要求，与检索同一可见性（[ADR-0018](decisions/0018-citation-fulltext-preview.md)）。受限文档返回 404，前端走同一个「文档不存在或已更新」兜底，不区分「无权限」与「没这篇」（[ADR-0019](decisions/0019-document-level-access.md)） |
| 长会话 | 消息虚拟滚动；事件时间线按需折叠（默认收起中间步骤） |
| 多轮 | `session_id` 是一段对话的上下文作用域：`reset()`（新会话）生成新的 ID，否则新会话的第一句会带着上一段的上下文（[ADR-0020](decisions/0020-multi-turn-context.md)）。刷新页面会开一个当前会话，**历史在左侧列表**，点开即可回看并沿用同一个 `session_id` 继续；v1 不自动恢复最后一次会话。后端按「用户 + session」取最近 3 轮，客户端不传历史 |

### 6.1 断线续传的实现（W1 D4）

- `streamChat` 抛错且已收到 `run.started`（有 `runId`）时，不直接判失败：按
  `lastSeq` 调 `GET /runs/{id}/events?after_seq=`，只应用 `seq > lastSeq` 的事件
- `run_status == "running"` → 每秒轮询，最长 2 分钟；`awaiting_approval` / 终态立即停止
- 用户主动 `abort` 不触发补拉；补拉是**重放**而不是增量猜测，UI 仍由归约器重建
- 事件必须按 `seq` 幂等应用：重复帧、补拉与实时流交错都不能产生重复卡片
- 服务端空闲每 15s 发 `: heartbeat`；幂等 replay 遇到 `running` 会继续跟到终态（上限 5 分钟）

## 7. 性能

| 风险 | 措施 |
|---|---|
| 流式高频 setState | 用 `requestAnimationFrame` 批量合并 delta（每帧一次） |
| 长会话 DOM 爆炸 | TanStack Virtual 虚拟滚动 |
| 事件数组无限增长 | 中间步骤默认折叠，只保留最近 N 条展开态 |
| Markdown 重复解析 | 只在 `message.completed` 或每 100ms 节流解析一次 |

> 你简历里"1 万点位迁 Web Worker"的经验在这里可以复用叙事：**瓶颈通常在数据处理而非渲染**，同样的判断方法适用。

## 8. 类型同源

```
Pydantic 模型 ──► OpenAPI ──► openapi-typescript ──► src/api/generated.ts
```

- 后端改接口 → `pnpm gen:api` → 前端类型自动更新
- 事件 payload 也用 Pydantic 定义，前端生成对应类型
- **禁止手写重复的接口类型**

## 9. 可访问性与国际化

- 对话区域 `aria-live="polite"`，流式完成时整体播报一次（不是每个 delta）
- 审批按钮有明确 `aria-label`，键盘可达
- i18n 只做 zh-CN（v1 不引入 i18n 框架，文案集中在一个 `text.ts`，避免散落）

## 10. 前端验收清单

- [ ] 断网 10 秒再恢复，消息不丢不重
- [ ] 审批卡出现时，刷新页面能恢复（从事件补拉重建）
- [x] 审批卡可提交（W3 D14）：批准/拒绝走 `POST /approvals/{id}/resolve`，随后轮询事件到终态
- [ ] 点中断后，已收到内容保留，且不再有新事件
- [ ] 未知事件类型不崩溃
- [x] 任意历史 run 可按 seq 回放（W4 D20）：`/runs/:id` 拉全量事件后走同一个 reducer
- [x] 超过保留期的 run 显示「事件已清理」，不把空时间线伪装成没有步骤（W6 后补，ADR-0021）
- [x] 引用文档收权后，详情页隐藏回答与回放并标明原因，不画成失败（W6 后补，ADR-0022）
- [x] 正文过保留期后详情页只留摘要，标明「已清空且不可恢复」，与「不可见」区分（W6 后补，ADR-0023）
- [x] 成本看板与 `model_calls` 对得上（W4 D19）：`/console/cost` 展示分/调用/token
- [x] 不写代码能上传文档、看切片、重建索引（W5 D21）
- [x] 不写代码能设「公开 / 指定角色」，列表显示可见范围且不重切就能改（W6 后补，ADR-0019）
- [x] 受限文档在员工侧检索不到、引用跳全文 404，管理员仍可读（同一规则两处实现）
- [x] 工具试调用走治理链路，写工具不会真的落单（W5 D22）
- [x] 权限矩阵可编辑、审批中心待办/已办可筛（W5 D23）
- [x] 失败后重试不重复用户气泡，且改用新的 `client_msg_id`（W5 D24）
- [ ] iframe + postMessage 嵌入形态（W5 D25，暂缓，见 §2 说明）
- [ ] 运行列表在 10 万条 run 下的分页体验（当前游标分页，未压测）
- [ ] 1000 条消息的会话滚动流畅
- [x] 引用角标能跳到正确原文位置（W5 D24 收尾）：引用段高亮并自动滚动，失效引用不假装定位

## 11. 样式系统与代码约束

### 11.1 Tailwind CSS 4

- 接入方式：`@tailwindcss/vite` 插件（`vite.config.ts`），**不用** PostCSS 配置
- 唯一入口：`src/styles/global.css` 里 `@import 'tailwindcss'`
- 设计令牌：全部写在 `@theme` 里，Tailwind 会生成对应 utility
  （`--color-panel` → `bg-panel`，`--color-muted-fg` → `text-muted-foreground`）

| 令牌 | utility | 用途 |
|---|---|---|
| `--color-canvas` | `bg-canvas` | 页面底色 |
| `--color-panel` | `bg-panel` | 卡片 / 输入框底色 |
| `--color-line` | `border-line` | 分隔线与边框 |
| `--color-ink` | `text-ink` | 正文 |
| `--color-muted` | `bg-muted` | 弱背景（shadcn `--muted`） |
| `--color-muted-fg` | `text-muted-foreground` | 次要信息文字 |
| `--color-brand` | `text-brand` / `bg-brand` | 主色 |
| `--color-ok` / `--color-warn` / `--color-danger` | `text-ok` … | 状态语义 |

约定：

- 组件里**只有** utility class，不写内联 `style`、不新增 `.oncall-xxx` 全局类
- 条件样式用 `cn()`（shadcn 官方的 `cn` 包，即编译版 clsx + tailwind-merge）拼接
- 通用组件用 shadcn（见 §11.3），业务组件不重复实现按钮 / 标签 / 卡片

> 为什么不用运行时组件库：antd 的 CSS-in-JS 与 Tailwind 的 preflight 会互相覆盖，样式优先级要靠加载顺序
> 去赌，排障成本远高于「复制源码 + 令牌映射」。取舍记录见 [decisions/0006](decisions/0006-tailwind-and-oxc.md)。

### 11.3 组件层：shadcn/ui（源码复制）

- 配置：`web/components.json`（`style: new-york`、`baseColor: neutral`、`css: src/styles/global.css`、`rsc: false`）
- 添加组件：`pnpm dlx shadcn@latest add <name>`，输出到 `src/components/ui/`
- **只加用得到的组件**，不要 `add --all`；当前已加：button / badge / card / alert / tabs / textarea / input / label / separator / table / dialog / dropdown-menu / select / tooltip（后八个为 W5 后台预置，未 import 不进产物）
- 交互与 a11y 由 `radix-ui` 提供（Dialog 焦点陷阱、Select 键盘导航、Table 语义），样式仍由 Tailwind 决定
- `TooltipProvider` 只在 `src/main.tsx` 挂一次

颜色映射（**只此一处**，组件里不写色值）：

| shadcn 令牌 | 映射到 |
|---|---|
| `--background` / `--card` / `--popover` | `--color-panel` |
| `--foreground` | `--color-ink` |
| `--primary` / `--ring` | `--color-brand` |
| `--muted-foreground` | `--color-muted-fg` |
| `--destructive` | `--color-danger` |
| `--border` / `--input` | `--color-line` |

页面底色仍是 `--color-canvas`（`bg-canvas`，body 设置），`--background` 指「面板白」，不要混用。

### 11.4 代码约束（oxc）

| 工具 | 命令 | 配置 |
|---|---|---|
| `oxlint` | `pnpm lint` / `pnpm lint:fix` | `web/.oxlintrc.json` |
| `oxfmt` | `pnpm format` / `pnpm format:check` | `web/.oxfmtrc.json` |

- 规则集：`correctness` 报错、`suspicious` 与 `perf` 告警；插件开 react / jsx-a11y / typescript / unicorn / import / promise / vitest
- 单文件行数：新增 JS/TS 文件不超过 **300 行**（空白行与注释不计）；超限应拆分模块，而不是继续堆逻辑
- 8 个历史超限文件（`ChatPage.tsx`、`SessionList.tsx`、`ApprovalsPage.tsx`、`AuditPage.tsx`、`KbPage.tsx`、`PinAuditPage.tsx`、`ToolsPage.tsx`、`RunDetailPage.tsx`）已全部拆分到 300 行以内，`web/.oxlintrc.json` 不再保留 `overrides`；`max-lines` 对所有文件强制生效
- 行宽 100、单引号，与 `.editorconfig` 一致
- 与后端的分工不变：oxc 只管 JS/TS/JSON/Markdown 的格式与静态检查，类型仍由 `tsc --noEmit` 把关
- **Biome 已移除**，不要混用两套格式化器（会让 diff 来回震荡）
