# ADR-0163：工单列表按分类词过滤

## 背景

`query_tickets` 已支持按状态（ADR-0154）和优先级（ADR-0162）过滤，但用户问
「我的网络工单」「打印机工单」时仍会列出全部工单。`tickets.category` 列早已存在
（`hardware` / `network` / `software` / `account`），只是工具入参和规则计划没有暴露。

## 备选方案

| 方案 | 取舍 |
|---|---|
| 前端/回答层按标题猜分类 | 不可靠；标题不一定包含分类词 |
| 自由文本 `category` 精确匹配 | 模型容易传「网络」「硬件」等中文值，和库内英文枚举对不上 |
| 在工具 schema 固定四个枚举，规则层从问句映射 | 采纳；与库内值一致，模型也知道合法值 |

## 决策

1. `query_tickets` 列表模式增加可选 `category`，取值
   `hardware` / `network` / `software` / `account`；详情模式（有 `ticket_id`）忽略它。
2. `TicketRepository.list_for_requester` / `count_for_requester` 增加 `category`
   可选过滤；内存与 PG 同口径，PG 用 `Ticket.category == category`。
3. 规则计划只从**明确的分类词 + 「工单」语境**推导：网络/断网/WiFi/VPN → `network`；
   硬件/打印机/电脑/显示器/蓝屏/电池 → `hardware`；软件/应用/邮箱/邮件 → `software`；
   账号/账户/密码/登录/权限 → `account`。词表顺序固定，先命中先得。
4. 只有分类词、没有「工单」时不算查单，避免「打印机坏了」「密码过期」被误判为
   `query_tickets`；这与 ADR-0154/0162 的语境门槛一致。
5. 回答层把 `category` 映射成中文标签，与状态/优先级一起组成 scope：
   「你名下「网络」工单」「你名下「已解决」的「硬件」工单」。空结果同样使用该 scope。
6. 不做分页/排序变更；分类与状态、优先级可以组合，仓储过滤条件并联。
7. 无迁移：`tickets.category` 已存在，也没有新增枚举约束。

## 后果

- 「我的网络工单」不再返回全部工单；「打印机坏了」仍走知识/资产排查，不会误查工单。
- 分类词是启发式。用户说「网络打印机工单」会先命中 `network`，与业务上可能想要的
  `hardware` 不一致；需要精确分类时仍可由模型计划显式传 `category`。
- 分类值来自历史 seed，没有 CHECK 约束；若库内出现未知值，过滤仍可工作，回答会
  回退显示原始值。

## 验证

- 默认全量 `pytest`：**560 passed + 43 skipped**；PG-only **600 passed + 3 skipped**；
  PG+Redis **603 passed**。
- `ruff check` / `ruff format --check` **213 files**、`mypy app` **119 files** 通过。
- 前端未改：42 files / 212 tests、build 2960。
- 迁移无变化（仍 0031）。

## 待定

- 是否把分类词扩展为可配置表（与工具配置覆盖一起管理）。
- 是否在回答中同时展示分类（当前只在过滤时进入 scope，未作为每行字段）。

