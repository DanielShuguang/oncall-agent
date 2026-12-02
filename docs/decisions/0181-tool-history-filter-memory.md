# ADR-0181 工具历史筛选按浏览器记住

## 背景

工具配置变更历史已支持日期范围、变更人前缀、来源、排序（ADR-0098/0101/0106），但每次打开历史 Dialog 都回到「无筛选、最新优先」。管理员反复核对同一工具时，需要重新输入相同条件。

## 备选方案

1. 不记住：实现最省，但重复操作成本高。
2. 按工具分别保存：更精细，但 localStorage 结构复杂，工具下线后留下孤儿键。
3. **按工具保存最近一次筛选**：一个 key 内存 `{tool: filters}`；每个工具复用各自条件，工具之间不串。

## 决策

1. 使用独立 key `oncall.tool-history-filters.v1`，值为 `{toolName: filters}`，与审计页过滤记忆解耦。
2. 记忆 `changedFrom`、`changedTo`、`changedBy`、`source`、`order`；日期必须成对且 `from <= to`，否则整对丢弃。
3. `openHistory` 读取当前工具的记忆并作为初始筛选；应用筛选、过期重载写回当前工具；清除筛选删除当前工具条目，空对象删除 key。
4. 关闭 Dialog 不删除记忆；切换账号由 `clearLocalPreferences` 删除。
5. 只影响管理后台的筛选草稿，不改 API、游标、查询语义，无迁移。

## 后果

- 每个工具独立保存；第一次打开某个工具不会继承其他工具的条件。
- 过滤值写进 localStorage，属于部署侧可清理的偏好数据；不包含工单/资产正文。
- 单端日期或倒置日期不会进入存储，避免恢复出无效窗口。

## 验证

- `toolHistoryFilterMemory.test.ts` 5 用例：按工具 roundtrip/隔离、单端日期丢弃、空值删除、损坏/不可用存储、整体清除。
- `localPreferences.test.ts` 断言切换账号清理该 key。
- 前端全量测试与 build。
