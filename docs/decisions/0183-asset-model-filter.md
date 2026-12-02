# ADR-0183 资产查询按型号过滤

## 背景

`query_cmdb` 已支持资产号、状态、类型、IP、保修状态、位置；「型号是 ThinkPad 的资产」仍返回全部。型号是资产回答的主标识，用户常用它缩小范围。

## 备选方案

1. **前端/回答层过滤**：只能过滤当前 20 台，超过会漏；不采纳。
2. **精确匹配**：`ThinkPad T14` 必须全等，用户只写 `ThinkPad` 不命中；不采纳。
3. **不区分大小写的包含匹配**：`thinkpad` 命中 `ThinkPad T14`；采纳。

## 决策

1. `AssetRepository.list_for_owner` / `count_for_owner` 增加 `model: str | None`；内存用 casefold 包含，PG 用 `ilike`。
2. `query_cmdb` 增加 `model`（1–64 字），返回实际过滤值。
3. 规则计划只识别显式「型号/机型 + 是/为/：」的说法，且问句必须带资产语境；不从裸型号猜。
4. `_asset_scope` 增加 `model_label`，空结果/多资产标题显示「型号「X」的」。
5. 无迁移；`assets.model` 无独立索引，当前数据量下顺序扫描可接受，需要时再评估。

## 后果

- `%`/`_`/`\` 由 `_like_pattern` 转义，按字面量匹配。
- 型号匹配是包含语义，`ThinkPad` 会命中所有 ThinkPad 子型号；这是有意的模糊查找。
- 不新增索引；资产量大时可能需要 `(owner_id, model)` 索引。

## 验证

- 内存/PG：`thinkpad`/`THINKPAD` 命中 PC-20481，`macbook` 不命中；`model="%"`/`"_"` 不误匹配；`model` 与类型/状态/保修组合时仍同时生效。
- 规则计划：`型号是 ThinkPad 的资产` → `model=ThinkPad`。
- 回答空结果：`型号「X1 Carbon」的资产`。
- 测试：`tests/test_assets.py tests/test_agent_graph.py` 50 passed；默认全量 576+44。

## 待定

- 是否支持按型号前缀/模糊算法（trigram）。
