# ADR-0171：资产回答显示状态中文标签

## 背景

资产回答一直显示 CMDB 里的原始状态代码（`online` / `offline` / `repairing`），
而筛选时已经映射成「在线 / 离线 / 维修中」。用户看到的回答与筛选口径不一致。

## 决策

1. 单台资产回答的「状态为 X」和列表括号内的状态位改用中文标签：
   `online → 在线`、`offline → 离线`、`repairing → 维修中`。
2. 未知/空状态回退原代码或「未知」，不隐藏状态位。
3. 只改回答层；查询参数/仓储/数据库/前端不变。

## 后果

- 回答与筛选 scope 的中文口径一致，不再暴露内部枚举。
- 旧测试若断言 `online` 需改为「在线」。
- 无 API/迁移/前端改动。

## 验证

- `test_finalize_lists_multiple_assets_from_cmdb` 断言「在线」且不含 `online`。
- `test_agent_graph.py` 37 passed；默认 565+44；ruff/mypy 通过。

## 待定

- 是否在筛选结果 scope 外，再显示状态代码供排障对照。
