# ADR-0184 工单关键词按字段过滤

## 背景

ADR-0182 的 `keyword` 同时匹配标题和描述。「描述里包含蓝屏的工单」如果在标题里恰好也有「蓝屏」，会返回标题命中但描述不命中的单；用户显式指定字段时，结果应收窄到该字段。

## 决策

1. `TicketRepository.list_for_owner` / `count_for_requester` 增加 `keyword_field: str | None`；`None` 表示标题或描述任一命中，`title` 只看标题，`description` 只看描述。
2. 内存实现统一走 `_matches_keyword`；PG 用 `_keyword_condition`，`title`/`description` 时生成单列 `ilike`，否则 `or_` 两列。
3. 规则计划只在显式「标题/描述/问题 + 包含/含有/提到」时传 `keyword_field`；「问题」映射为描述。
4. 回答 scope 前缀「标题关于「X」的」/「描述关于「X」的」；未指定字段保持「关于「X」的」。
5. 无迁移；通配符仍按字面量转义。

## 后果

- 不传 `keyword_field` 的行为与 ADR-0182 完全一致，旧调用不受影响。
- 字段只影响关键词，状态/优先级/分类/资产/日期过滤照常叠加。
- 只支持标题/描述两列；不做全文索引或多字段搜索。

## 验证

- 内存：`keyword="离线", keyword_field="title"` 命中标题含「离线」的打印机工单；`description` 同日返回空。
- PG：`keyword="远程办公", keyword_field="description"` 命中，`title` 为空。
- 规则计划：`标题里包含打印机的工单` → `keyword=打印机`、`keyword_field=title`。
- 测试：`tests/test_tickets.py tests/test_agent_graph.py` 55 passed；默认全量 576+44；PG 票据用例通过。

## 待定

- 是否支持 `keyword_field=any` 的显式枚举（当前用不传表示）。
