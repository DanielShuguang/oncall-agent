# ADR-0141：已移除会话列表按移除时置顶过滤

## 背景

ADR-0132 让 `GET /sessions/hidden` 返回 `was_pinned`，折叠区能看到「移除时置顶」。
但会话多时，想找回「移除前是置顶」的会话仍只能逐条翻页；已移除列表已有标题搜索，
缺少按移除时置顶状态的过滤。

## 备选方案

1. **前端只过滤当前已加载页**：不改后端，但 `total`/翻页与过滤后的集合不一致，跨页找不到。
2. **新增索引/物化列**：`was_pinned` 已在 `hidden_sessions` 行上，列表本来就要读该列；不需要迁移。
3. **API 增加 `was_pinned` 过滤**：与标题搜索同层，`list`/`count` 同口径，游标绑定过滤；采纳。

## 决策

1. `GET /sessions/hidden` 增加可选 `was_pinned`（`true`/`false`）；缺省不过滤。
2. 内存与 PG 的 `list_hidden_sessions`/`count_hidden_sessions` 都按同一过滤；首屏 `total` 也按过滤统计。
3. 已移除列表游标增加可选 `w` 字段；请求过滤与游标不一致返回 `400 INVALID_CURSOR`。
   旧的两字段游标在无过滤时继续可用；有过滤时必须重新拉第一页。
4. 前端折叠区增加「移除时：全部/已置顶/未置顶」下拉；切换过滤重置游标、总数与勾选，
   当前搜索词保留；`加载更多` 带同一过滤。
5. 不新增索引、不改表结构；过滤只读 `hidden_sessions.was_pinned`。
6. 批量恢复完成后重拉第一页时使用**最新**过滤值，而不是发起请求时的闭包值；
   用户在恢复期间切换过滤，不会把列表拉回旧口径。
7. 不做多选过滤、按日期过滤、按恢复状态过滤。

## 后果

- `total`、列表、翻页三者同口径；切换过滤不会把旧集合的游标带过去。
- 过滤状态不持久化，收起/展开保留当前选择；刷新页面回「全部」。
- 旧客户端忽略 `w` 字段仍能解析无过滤游标；有过滤时旧游标会 400，需要刷新。
- 过滤不改变恢复语义：`was_pinned=true` 表示移除时置顶，恢复仍按当前容量尽力恢复。
- 批量恢复与过滤切换的竞态由 `hiddenWasPinnedRef` 收敛；列表始终按用户最后选择的过滤展示。

## 验证

- `server/tests/test_store_contract.py`：置顶/非置顶隐藏后按 `was_pinned` 列表与计数；
  内存/PG 契约。
- `server/tests/test_sessions_api.py`：`?was_pinned=true|false` 的 total/items；
  过滤游标换过滤返回 400、无过滤游标用于过滤返回 400。
- 前端 `sessions.test.ts`：URL 带 `was_pinned`；`tsc`/oxlint/全量测试/build。
- 无迁移；默认 541+43 / PG 581+3 / PG+Redis 584；前端 201 tests、build 2957。

## 待定

- ~~是否在折叠区记住过滤~~ 已由 ADR-0142 补上（只记 true/false）；
- 是否支持「恢复后置顶」与「移除时置顶」双过滤组合。
