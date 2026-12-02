"""8 节点图（W3 D11/D13）：转移表、意图识别、verify 重规划。"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from app.agent.deps import AgentDeps
from app.agent.graph import NODES, next_node
from app.agent.nodes import finalize
from app.agent.nodes.classify import (
    asset_ip_from_query,
    asset_status_from_query,
    classify_incident,
    classify_intent,
    classify_node,
    needs_model,
    ticket_asset_id_from_query,
    ticket_created_range_from_query,
    ticket_id_from_query,
    ticket_priority_from_query,
    wants_explicit_create,
    wants_ticket_status,
)
from app.agent.nodes.finalize import compose_answer
from app.agent.nodes.plan import plan_node, rule_plan
from app.agent.nodes.verify import verify_node
from app.agent.runtime import stream
from app.agent.state import initial_state
from app.tools.builtin import default_registry
from app.tools.registry import (
    Identity,
    ToolError,
    ToolErrorKind,
    ToolGuard,
    ToolRegistry,
    ToolSpec,
)

EMPLOYEE = Identity(user_id="u_102", roles=frozenset({"employee"}))


def test_graph_has_eight_nodes_in_documented_order() -> None:
    assert NODES == (
        "intake",
        "classify",
        "retrieve",
        "plan",
        "act",
        "verify",
        "approve",
        "finalize",
    )


def test_next_node_paths() -> None:
    assert next_node("intake") == "classify"
    assert next_node("classify") == "retrieve"
    assert next_node("retrieve") == "plan"
    assert next_node("plan") == "act"
    assert next_node("act") == "verify"
    assert next_node("verify", verify_ok=True) == "finalize"
    assert next_node("verify", verify_ok=False, replan_count=1) == "plan"
    # 防御：重规划次数已用完就继续 finalize，不能无限循环
    assert next_node("verify", verify_ok=False, replan_count=2) == "finalize"
    assert next_node("approve") == "act"
    assert next_node("finalize") is None


def test_classify_splits_intent_from_incident() -> None:
    assert classify_incident("打印机蓝屏了") == "hardware"
    assert classify_incident("VPN 连不上") == "network"
    assert classify_incident("想装个软件") == "software"

    assert classify_intent("帮我开一张报修工单", "hardware") == "ticket_create"
    assert classify_intent("打印机离线了", "hardware") == "asset_check"
    assert classify_intent("VPN 连不上怎么办", "network") == "knowledge"


def test_classify_policy_question_is_not_asset_check() -> None:
    # 出现设备名但在问保修/时长 → 知识问答，不能去查资产
    assert classify_intent("公司电脑保修几年", "hardware") == "knowledge"
    assert classify_intent("笔记本电池保修多久", "hardware") == "knowledge"
    # 明确报修仍然是资产查询
    assert classify_intent("打印机卡纸了", "hardware") == "asset_check"


def test_classify_personal_warranty_stays_asset_check() -> None:
    # 多跳保修问题带个人指代/故障症状，必须查资产，不能被政策守卫误伤
    assert classify_intent("我的电脑保修到什么时候", "hardware") == "asset_check"
    assert classify_intent("笔记本电池不耐用，保修多久", "hardware") == "asset_check"
    assert classify_intent("显示器接扩展坞闪烁，算保修范围吗", "hardware") == "asset_check"


def test_classify_incident_keyword_coverage() -> None:
    assert classify_incident("台式机风扇很响") == "hardware"
    assert classify_incident("公司统一代理地址是多少") == "network"
    assert classify_incident("我的设备连不上网") == "network"
    # software 优先于 account：「软件安装权限」主领域是软件
    assert classify_incident("帮我申请软件安装权限") == "software"
    # 平板是资产，但症状仍然是网络
    assert classify_intent("平板连不上 WiFi", classify_incident("平板连不上 WiFi")) == (
        "asset_check"
    )


async def test_classify_node_returns_delta() -> None:
    state = initial_state(
        run_id="r1", user={"id": "u_102", "roles": ["employee"]}, query=" 打印机 离线 "
    )
    # intake 之后 query 才是规范化后的；这里直接验证节点产出的意图字段
    delta = await classify_node(
        {**state, "query": "打印机离线"}, AgentDeps(guard=ToolGuard(default_registry()))
    )
    assert delta["intent"] == "asset_check"
    assert delta["incident_type"] == "hardware"
    assert delta["classified_by"] == "rule"
    assert delta["usage"] == {"token_in": 0, "token_out": 0, "cost_cents": 0, "calls": 0}


async def test_verify_reports_failure_once_and_plan_skips_it() -> None:
    deps = AgentDeps(guard=ToolGuard(default_registry()))
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="打印机离线")
    state["intent"] = "asset_check"
    state["tool_results"] = [{"tool": "query_cmdb", "status": "timeout", "error_kind": "timeout"}]

    first = verify_node(state, deps)
    assert first["verify_ok"] is False
    assert first["replan_count"] == 1
    assert first["failed_tools"] == ["query_cmdb"]

    replanned = {**state, **first}
    assert (await plan_node(replanned, deps))["plan"] == []
    assert verify_node(replanned, deps)["verify_ok"] is True


def test_verify_ignores_terminal_errors() -> None:
    deps = AgentDeps(guard=ToolGuard(default_registry()))
    state = initial_state(run_id="r1", user={"id": "u_none"}, query="打印机离线")
    state["tool_results"] = [{"tool": "query_cmdb", "status": "error", "error_kind": "not_found"}]
    # 资产不存在重规划也没用，直接降级
    assert verify_node(state, deps) == {"verify_ok": True}


async def _run_with_failing_cmdb() -> list[tuple[object, dict[str, object]]]:
    async def failing(**_: object) -> dict[str, object]:
        raise ToolError(ToolErrorKind.TIMEOUT, "模拟超时")

    spec: ToolSpec = replace(default_registry().require("query_cmdb"), handler=failing)
    registry = ToolRegistry()
    registry.register(spec)
    deps = AgentDeps(guard=ToolGuard(registry), retriever=None, top_k=5)
    return [
        event
        async for event in stream(
            run_id="run_replan",
            identity=EMPLOYEE,
            query="打印机离线",
            model="test",
            deps=deps,
        )
    ]


async def test_runtime_replans_once_then_degrades() -> None:
    events = await _run_with_failing_cmdb()
    types = [etype.value for etype, _ in events]
    steps = [payload["node"] for etype, payload in events if etype.value == "step.started"]

    assert steps.count("plan") == 2
    assert steps.count("verify") == 2
    assert types[-1] == "run.completed"

    answer = next(
        payload["text"] for etype, payload in events if etype.value == "message.completed"
    )
    assert "数据可能过期" in answer


def test_ticket_status_question_is_not_a_new_write() -> None:
    # 「我报修的」是过去时：问进度不能被 WRITE_KEYWORDS 里的「报修」误判成开单
    assert wants_ticket_status("我报修的打印机修好了吗") is True
    assert classify_intent("我报修的打印机修好了吗", "hardware") == "knowledge"
    assert needs_model("我的工单处理到哪了") is False

    # 明确的开单动作仍然优先
    assert classify_intent("帮我报修打印机", "hardware") == "ticket_create"
    assert classify_intent("帮我开一张报修工单", "hardware") == "ticket_create"


def test_past_tense_ticket_question_is_not_a_new_write() -> None:
    # 「开单了」是过去时：问进度不能又被当成开新单
    assert wants_ticket_status("我开单了，进度怎么查") is True
    assert classify_intent("我开单了，进度怎么查", "other") == "knowledge"
    assert classify_intent("开单了吗", "other") == "knowledge"

    # 同一句里有明确请求（要报修）时仍按写操作走
    assert classify_intent("我的工单里打印机又坏了，要报修", "hardware") == "ticket_create"


async def test_rule_plan_queries_tickets_for_status_question() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的工单处理到哪了")
    state["intent"] = "knowledge"
    plan = rule_plan(state)
    assert [call["tool"] for call in plan] == ["query_tickets"]
    assert plan[0]["args"] == {"limit": 5}

    write_state = initial_state(run_id="r2", user={"id": "u_102"}, query="帮我报修打印机")
    write_state["intent"] = "ticket_create"
    plan = rule_plan(write_state)
    assert [call["tool"] for call in plan] == ["create_ticket"]
    assert plan[0]["args"]["description"] == "帮我报修打印机"


def test_rule_plan_filters_ticket_list_by_keyword() -> None:
    state = initial_state(run_id="r-keyword", user={"id": "u_102"}, query="标题里包含打印机的工单")
    state["intent"] = "knowledge"
    plan = rule_plan(state)
    query = next(call for call in plan if call["tool"] == "query_tickets")
    assert query["args"]["keyword"] == "打印机"
    assert query["args"]["keyword_field"] == "title"

    result = {
        "tickets": [],
        "count": 0,
        "total": 0,
        "keyword": "打印机",
        "keyword_field": "title",
        "status": None,
        "priority": None,
        "category": None,
        "created_from": None,
        "created_to": None,
    }
    state["tool_results"] = [{"tool": "query_tickets", "status": "ok", "result": result}]
    answer, _ = compose_answer(state)
    assert "标题关于「打印机」的工单" in answer

    desc_state = initial_state(
        run_id="r-keyword-desc", user={"id": "u_102"}, query="描述里包含远程办公的工单"
    )
    desc_state["intent"] = "knowledge"
    desc_plan = rule_plan(desc_state)
    desc_query = next(call for call in desc_plan if call["tool"] == "query_tickets")
    assert desc_query["args"]["keyword"] == "远程办公"
    assert desc_query["args"]["keyword_field"] == "description"

    problem_state = initial_state(
        run_id="r-keyword-problem", user={"id": "u_102"}, query="问题里包含蓝屏的工单"
    )
    problem_state["intent"] = "knowledge"
    problem_plan = rule_plan(problem_state)
    problem_query = next(call for call in problem_plan if call["tool"] == "query_tickets")
    assert problem_query["args"]["keyword"] == "蓝屏"
    assert problem_query["args"]["keyword_field"] == "description"


def test_rule_plan_filters_ticket_list_by_status_words() -> None:
    cases = {
        "我已解决的工单": "resolved",
        "处理中的工单": "in_progress",
        "还没处理的工单": "open",
        "已关闭的工单": "closed",
    }
    for query, status in cases.items():
        state = initial_state(run_id="r-status", user={"id": "u_102"}, query=query)
        state["intent"] = "knowledge"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_tickets"]
        assert plan[0]["args"] == {"limit": 5, "status": status}


def test_rule_plan_filters_ticket_list_by_priority_words() -> None:
    cases = {
        "我的高优先级工单": "P1",
        "我的紧急工单": "P1",
        "最高优先级工单": "P0",
        "我的 P3 工单": "P3",
        # 中文紧邻时 \b 失效；这里专门覆盖「P0工单」这种写法。
        "P0工单": "P0",
    }
    for query, priority in cases.items():
        state = initial_state(run_id="r-priority", user={"id": "u_102"}, query=query)
        state["intent"] = "knowledge"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_tickets"]
        assert plan[0]["args"] == {"limit": 5, "priority": priority}


def test_priority_words_without_ticket_context_are_not_list_queries() -> None:
    # 「紧急报修」更像开单；只有「工单/单号」才当列表查询。
    assert wants_ticket_status("紧急报修打印机") is False
    assert wants_ticket_status("我的紧急工单") is True
    assert ticket_priority_from_query("P0工单") == "P0"
    assert ticket_priority_from_query("IP0 工单") is None


def test_ticket_created_range_from_query() -> None:
    today = date(2026, 1, 10)
    assert ticket_created_range_from_query("今天的工单", today=today) == (today, today)
    assert ticket_created_range_from_query("最近 3 天的工单", today=today) == (
        date(2026, 1, 8),
        today,
    )
    assert ticket_created_range_from_query("今天的资产", today=today) is None
    assert ticket_created_range_from_query("上周的工单", today=today) == (
        date(2025, 12, 29),
        date(2026, 1, 4),
    )
    assert ticket_created_range_from_query("上个月的工单", today=today) == (
        date(2025, 12, 1),
        date(2025, 12, 31),
    )
    assert ticket_created_range_from_query("近一周的工单", today=today) == (
        date(2026, 1, 4),
        today,
    )
    assert ticket_created_range_from_query("近一个月的工单", today=today) == (
        date(2025, 12, 12),
        today,
    )
    assert ticket_created_range_from_query("近三个月的工单", today=today) == (
        today - timedelta(days=89),
        today,
    )
    assert ticket_created_range_from_query("近半年的工单", today=today) == (
        today - timedelta(days=179),
        today,
    )
    assert ticket_created_range_from_query("2026-01-05 的工单", today=today) == (
        date(2026, 1, 5),
        date(2026, 1, 5),
    )
    assert ticket_created_range_from_query("2026-01-01 到 2026-01-07 的工单", today=today) == (
        date(2026, 1, 1),
        date(2026, 1, 7),
    )
    assert ticket_created_range_from_query("2026-02-30 的工单", today=today) is None
    yesterday = today - timedelta(days=1)
    before_yesterday = today - timedelta(days=2)
    assert ticket_created_range_from_query("前天的工单", today=today) == (
        before_yesterday,
        before_yesterday,
    )
    assert ticket_created_range_from_query("昨天的工单", today=today) == (
        yesterday,
        yesterday,
    )
    assert ticket_created_range_from_query("今年的工单", today=today) == (
        date(2026, 1, 1),
        today,
    )
    assert ticket_created_range_from_query("去年的工单", today=today) == (
        date(2025, 1, 1),
        date(2025, 12, 31),
    )
    assert ticket_created_range_from_query("本季度的工单", today=today) == (
        date(2026, 1, 1),
        today,
    )
    assert ticket_created_range_from_query("上季度的工单", today=today) == (
        date(2025, 10, 1),
        date(2025, 12, 31),
    )


def test_rule_plan_filters_asset_list_by_limit_words() -> None:
    for query, expected in [
        ("最近 3 台资产", 3),
        ("查看 50 个设备", 50),
        ("查 99 台电脑", 50),
        ("我最近的 2 台设备", 2),
        ("所有资产", 50),
        ("全部设备", 50),
        ("我的资产", None),
    ]:
        plan = rule_plan({"query": query, "intent": "asset_check"})
        if expected is None:
            assert "limit" not in plan[0]["args"]
        else:
            assert plan[0]["args"]["limit"] == expected


def test_rule_plan_filters_ticket_list_by_limit_words() -> None:
    for query, expected in [
        ("最近 3 张工单", 3),
        ("最新 1 条工单", 1),
        ("查看 20 个工单", 20),
        ("查 99 张工单", 20),
        ("最近的 3 张工单", 3),
        ("所有工单", 20),
        ("全部工单", 20),
        ("我的工单", 5),
    ]:
        plan = rule_plan({"query": query, "intent": "ticket_status"})
        assert plan[0]["args"]["limit"] == expected


def test_rule_plan_filters_ticket_list_by_date_words() -> None:
    today = datetime.now(UTC).date()
    state = initial_state(run_id="r-ticket-date", user={"id": "u_102"}, query="今天的工单")
    plan = rule_plan(state)
    assert plan[0]["tool"] == "query_tickets"
    assert plan[0]["args"] == {
        "limit": 5,
        "created_from": today.isoformat(),
        "created_to": today.isoformat(),
    }


def test_rule_plan_filters_ticket_list_by_category_words() -> None:
    cases = {
        "我的网络工单": "network",
        "打印机工单": "hardware",
        "密码工单": "account",
        "软件工单": "software",
    }
    for query, category in cases.items():
        state = initial_state(run_id="r-category", user={"id": "u_102"}, query=query)
        state["intent"] = "knowledge"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_tickets"]
        assert plan[0]["args"] == {"limit": 5, "category": category}

    asset_state = initial_state(
        run_id="r-asset-ticket", user={"id": "u_102"}, query="PC-20481 的工单"
    )
    asset_state["intent"] = "knowledge"
    asset_plan = rule_plan(asset_state)
    assert [call["tool"] for call in asset_plan] == ["query_tickets"]
    assert asset_plan[0]["args"] == {"limit": 5, "asset_id": "PC-20481"}


def test_category_words_without_ticket_context_are_not_list_queries() -> None:
    assert wants_ticket_status("打印机坏了") is False
    assert wants_ticket_status("我的打印机工单") is True
    # 「开一张报修工单」没有「开单」二字，但仍是明确写操作，不能被分类查单抢走。
    assert wants_explicit_create("帮我开一张报修工单") is True
    # 分类词 + 明确开单：意图必须先走开单，不能被分类查单抢走。
    assert classify_intent("打印机坏了，帮我开一张报修工单", "hardware") == "ticket_create"
    # 资产号只取「字母 + 纯数字」，工单号 TCK-… 不能被当成资产。
    assert ticket_asset_id_from_query("PC-20481 的工单") == "PC-20481"
    assert ticket_asset_id_from_query("TCK-12345678 的工单") is None


def test_rule_plan_filters_asset_list_by_status_words() -> None:
    cases = {
        "我名下离线的资产": "offline",
        "我维修中的设备": "repairing",
        "我名下的在线资产": "online",
    }
    for query, status in cases.items():
        state = initial_state(run_id="r-asset-status", user={"id": "u_102"}, query=query)
        state["intent"] = "asset_check"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_cmdb"]
        assert plan[0]["args"] == {"status": status}


def test_rule_plan_filters_asset_list_by_type_words() -> None:
    cases = {
        "我的打印机": {"asset_type": "printer"},
        "我名下的一台打印机": {"asset_type": "printer"},
        "我的笔记本电脑": {"asset_type": "laptop"},
        "维修中的显示器": {"status": "repairing", "asset_type": "monitor"},
        "型号是 ThinkPad 的资产": {"model": "ThinkPad"},
    }
    for query, args in cases.items():
        state = initial_state(run_id="r-asset-type", user={"id": "u_102"}, query=query)
        state["intent"] = "asset_check"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_cmdb"]
        assert plan[0]["args"] == args


def test_asset_status_words_ignore_negation() -> None:
    assert asset_status_from_query("我的笔记本不正常") is None
    assert asset_status_from_query("电脑不可用") is None
    assert asset_status_from_query("电脑不太正常") is None
    assert asset_status_from_query("正常的资产") == "online"


def test_rule_plan_filters_asset_list_by_warranty_words() -> None:
    cases = {
        "我名下过保的资产": "expired",
        "我名下在保的资产": "active",
    }
    for query, warranty in cases.items():
        state = initial_state(run_id="r-asset-warranty", user={"id": "u_102"}, query=query)
        state["intent"] = "asset_check"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_cmdb"]
        assert plan[0]["args"] == {"warranty": warranty}


def test_rule_plan_and_finalize_asset_location() -> None:
    cases = {
        "我名下 3F 的资产": "3F",
        "我名下东区的设备": "东区",
        "我名下 3F-东区 的笔记本": "3F-东区",
        "我名下 3f 的资产": "3f",
    }
    for query, location in cases.items():
        state = initial_state(run_id="r-asset-location", user={"id": "u_102"}, query=query)
        state["intent"] = "asset_check"
        plan = rule_plan(state)
        assert [call["tool"] for call in plan] == ["query_cmdb"]
        assert plan[0]["args"] == {"location": location}

    state = initial_state(run_id="r-asset-location", user={"id": "u_102"}, query="我名下 3F 的资产")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {"assets": [], "count": 0, "total": 0, "location": "3F"},
        }
    ]
    answer, _ = compose_answer(state)
    assert "你名下没有查到位于「3F」的资产" in answer


def test_finalize_asset_warranty_empty_answer() -> None:
    state = initial_state(run_id="r-asset-warranty", user={"id": "u_102"}, query="我名下过保的资产")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {"assets": [], "count": 0, "total": 0, "warranty": "expired"},
        }
    ]
    answer, _ = compose_answer(state)
    assert "你名下没有查到「已过保」资产" in answer


def test_finalize_asset_type_empty_answer() -> None:
    state = initial_state(run_id="r-asset-type", user={"id": "u_102"}, query="我的打印机")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {"assets": [], "count": 0, "total": 0, "asset_type": "printer"},
        }
    ]
    answer, _ = compose_answer(state)
    assert "你名下没有查到「打印机」资产" in answer

    state["tool_results"][0]["result"] = {"assets": [], "model": "X1 Carbon"}
    answer, _ = compose_answer(state)
    assert "型号「X1 Carbon」的资产" in answer


def test_finalize_asset_status_empty_answer() -> None:
    state = initial_state(run_id="r-asset-status", user={"id": "u_102"}, query="我名下离线的资产")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {"assets": [], "count": 0, "total": 0, "status": "offline"},
        }
    ]
    answer, _ = compose_answer(state)
    assert "你名下没有查到「离线」资产" in answer


def test_rule_plan_ignores_status_words_without_ticket_context() -> None:
    for query in ("如何处理中文字符", "已完成的培训有哪些"):
        state = initial_state(run_id="r-status-context", user={"id": "u_102"}, query=query)
        state["intent"] = "knowledge"
        plan = rule_plan(state)
        assert all(call["tool"] != "query_tickets" for call in plan)


def test_finalize_answers_ticket_status_from_tool_result() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的工单到哪了")
    state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {
                "tickets": [
                    {
                        "id": "TCK-1A2B3C4D",
                        "title": "打印机离线",
                        "description": "三楼打印机无法连接网络",
                        "priority": "P2",
                        "category": "hardware",
                        "status": "in_progress",
                        "assignee": "it_zhang",
                        "asset_id": "PC-20481",
                        "created_at": "2026-11-11T09:00:00+00:00",
                    }
                ],
                "count": 1,
            },
        }
    ]
    answer, citations = compose_answer(state)
    assert "TCK-1A2B3C4D" in answer
    assert "处理中" in answer
    assert "问题：三楼打印机无法连接网络" in answer
    assert "硬件" in answer
    assert "处理人：it_zhang" in answer
    assert "资产：PC-20481" in answer
    assert "完成：" not in answer
    # 查自己的工单不需要知识库引用，也不能落成「知识库没有」的拒答
    assert citations == []
    assert "知识库里没有检索到" not in answer

    resolved_state = initial_state(run_id="r6", user={"id": "u_102"}, query="我的工单")
    resolved_state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {
                "tickets": [
                    {
                        "id": "TCK-RESOLVED",
                        "title": "VPN 无法连接",
                        "priority": "P2",
                        "status": "resolved",
                        "created_at": "2026-11-11T09:00:00+00:00",
                        "resolved_at": "2026-11-12T18:00:00+00:00",
                    }
                ],
                "count": 1,
            },
        }
    ]
    resolved_answer, _ = compose_answer(resolved_state)
    assert "完成：2026-11-12" in resolved_answer

    # 规则计划把原句同时写进 title/description；title 被截断时也不能重复展示前 60 字
    long_title = "打印机无法连接网络" * 10
    long_state = initial_state(run_id="r4", user={"id": "u_102"}, query="我的工单")
    long_state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {
                "tickets": [
                    {
                        "id": "TCK-LONG",
                        "title": long_title,
                        "description": long_title + "，请联系行政。",
                        "priority": "P2",
                        "status": "open",
                        "created_at": "2026-11-11T09:00:00+00:00",
                    }
                ],
                "count": 1,
            },
        }
    ]
    long_answer, _ = compose_answer(long_state)
    assert long_answer.count("问题：") == 0
    assert long_title[:60] in long_answer

    # 未分配工单不应伪造「处理人」；ADR-0152 决策 2
    unassigned_state = initial_state(run_id="r5", user={"id": "u_102"}, query="我的工单")
    unassigned_state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {
                "tickets": [
                    {
                        "id": "TCK-UNASSIGNED",
                        "title": "显示器闪烁",
                        "description": "外接显示器间歇闪烁",
                        "priority": "P3",
                        "status": "open",
                        "created_at": "2026-11-12T09:00:00+00:00",
                    }
                ],
                "count": 1,
            },
        }
    ]
    unassigned_answer, _ = compose_answer(unassigned_state)
    assert "TCK-UNASSIGNED" in unassigned_answer
    assert "处理人" not in unassigned_answer


def test_finalize_handles_empty_and_failed_ticket_query() -> None:
    empty = initial_state(run_id="r1", user={"id": "u_102"}, query="我的工单")
    empty["tool_results"] = [
        {"tool": "query_tickets", "status": "ok", "result": {"tickets": [], "count": 0}}
    ]
    answer, citations = compose_answer(empty)
    assert "没有查到工单" in answer
    assert citations == []

    filtered = initial_state(run_id="r3", user={"id": "u_102"}, query="已解决的工单")
    filtered["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {"tickets": [], "count": 0, "total": 0, "status": "resolved"},
        }
    ]
    filtered_answer, _ = compose_answer(filtered)
    assert "没有查到「已解决」工单" in filtered_answer

    priority = initial_state(run_id="r4", user={"id": "u_102"}, query="我的高优先级工单")
    priority["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {"tickets": [], "count": 0, "total": 0, "priority": "P1"},
        }
    ]
    priority_answer, _ = compose_answer(priority)
    assert "没有查到「高优先级」工单" in priority_answer

    category = initial_state(run_id="r5", user={"id": "u_102"}, query="我的网络工单")
    category["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {"tickets": [], "count": 0, "total": 0, "category": "network"},
        }
    ]
    category_answer, _ = compose_answer(category)
    assert "没有查到「网络」工单" in category_answer

    asset = initial_state(run_id="r6", user={"id": "u_102"}, query="PC-20481 的工单")
    asset["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {"tickets": [], "count": 0, "total": 0, "asset_id": "PC-20481"},
        }
    ]
    asset_answer, _ = compose_answer(asset)
    assert "没有查到资产 PC-20481 的工单" in asset_answer

    failed = initial_state(run_id="r2", user={"id": "u_102"}, query="我的工单")
    failed["tool_results"] = [{"tool": "query_tickets", "status": "error", "result": None}]
    answer, _ = compose_answer(failed)
    assert "暂时没查到" in answer


def test_finalize_caps_ticket_list_at_five() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的工单")
    tickets = [
        {
            "id": f"TCK-{index}",
            "title": "打印机离线",
            "priority": "P2",
            "status": "open",
            "created_at": "2026-11-11T09:00:00+00:00",
        }
        for index in range(6)
    ]
    state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {"tickets": tickets, "count": 6, "total": 10},
        }
    ]
    answer, _ = compose_answer(state)
    # 头部用真实总数 10，正文只展示最近 5 张
    assert "共有 10 张" in answer
    assert "先列最近 5 张" in answer
    assert answer.count("\n- ") == 5

    filtered = initial_state(run_id="r2", user={"id": "u_102"}, query="已解决的工单")
    filtered_tickets = [{**ticket, "status": "resolved"} for ticket in tickets[:2]]
    filtered["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {
                "tickets": filtered_tickets,
                "count": 2,
                "total": 3,
                "status": "resolved",
            },
        }
    ]
    filtered_answer, _ = compose_answer(filtered)
    assert "你名下「已解决」工单共有 3 张" in filtered_answer
    assert "先列最近 2 张" in filtered_answer


def test_finalize_lists_multiple_assets_from_cmdb() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="打印机离线")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {
                "assets": [
                    {
                        "asset_id": "PC-20481",
                        "model": "ThinkPad T14",
                        "status": "online",
                        "type": "laptop",
                        "warranty_until": "2027-03-31",
                        "location": "3F-东区",
                        "ip": "10.20.3.41",
                    },
                    {
                        "asset_id": "PC-20499",
                        "model": "Dell U2723QE",
                        "status": "online",
                        "type": "monitor",
                    },
                ],
                "count": 2,
            },
        }
    ]
    answer, _ = compose_answer(state)
    assert "已确认你名下 2 台资产" in answer
    assert "PC-20481" in answer
    assert "PC-20499" in answer
    assert "在线" in answer
    assert "笔记本" in answer
    assert "显示器" in answer
    assert "online" not in answer
    assert "保修至" not in answer
    assert "位置" not in answer


def test_finalize_reports_total_assets_beyond_limit() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的电脑保修到什么时候")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {
                "assets": [
                    {
                        "asset_id": "PC-20481",
                        "model": "ThinkPad T14",
                        "status": "online",
                        "warranty_until": "2027-03-31",
                    },
                    {
                        "asset_id": "PC-20499",
                        "model": "Dell U2723QE",
                        "status": "online",
                    },
                ],
                "count": 2,
                "total": 5,
            },
        }
    ]
    answer, _ = compose_answer(state)
    assert "你名下共有 5 台资产" in answer
    assert "先列 2 台（按资产号）" in answer
    assert "保修至 2027-03-31" in answer


def test_finalize_single_asset_includes_warranty() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的电脑保修到什么时候")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {
                "assets": [
                    {
                        "asset_id": "PC-20481",
                        "model": "ThinkPad T14",
                        "status": "online",
                        "warranty_until": "2027-03-31",
                    }
                ],
                "count": 1,
            },
        }
    ]
    answer, _ = compose_answer(state)
    assert "保修至 2027-03-31" in answer

    state["tool_results"][0]["result"]["assets"][0]["warranty_until"] = "2000-01-01"
    expired_answer, _ = compose_answer(state)
    assert "已过保（2000-01-01）" in expired_answer


def test_finalize_single_asset_includes_location() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的电脑在哪")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {
                "assets": [
                    {
                        "asset_id": "PC-20481",
                        "model": "ThinkPad T14",
                        "status": "online",
                        "location": "3F-东区",
                    }
                ],
                "count": 1,
            },
        }
    ]
    answer, _ = compose_answer(state)
    assert "位置 3F-东区" in answer


def test_finalize_single_asset_includes_ip_when_asked() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我的电脑IP是多少")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "result": {
                "count": 1,
                "total": 1,
                "assets": [
                    {
                        "model": "ThinkPad X1",
                        "asset_id": "PC-20481",
                        "status": "online",
                        "type": "laptop",
                        "ip": "10.20.3.41",
                    }
                ],
            },
        }
    ]
    answer = finalize._asset_prefix(state)
    assert answer is not None
    assert "IP 10.20.3.41" in answer


def test_finalize_lists_asset_locations_when_asked() -> None:
    state = initial_state(run_id="r1", user={"id": "u_102"}, query="我名下的资产在哪")
    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {
                "assets": [
                    {
                        "asset_id": "PC-20481",
                        "model": "ThinkPad T14",
                        "status": "online",
                        "location": "3F-东区",
                    },
                    {
                        "asset_id": "PC-20499",
                        "model": "Dell U2723QE",
                        "status": "online",
                        "location": "3F-西区",
                    },
                ],
                "count": 2,
            },
        }
    ]
    answer, _ = compose_answer(state)
    assert "位置 3F-东区" in answer
    assert "位置 3F-西区" in answer


def test_finalize_handles_empty_and_failed_asset_query() -> None:
    empty = initial_state(run_id="r1", user={"id": "u_102"}, query="我的电脑保修到什么时候")
    empty["tool_results"] = [
        {"tool": "query_cmdb", "status": "ok", "result": {"assets": [], "count": 0}}
    ]
    answer, _ = compose_answer(empty)
    assert "没有查到资产记录" in answer

    failed = initial_state(run_id="r2", user={"id": "u_102"}, query="我的电脑保修到什么时候")
    failed["tool_results"] = [{"tool": "query_cmdb", "status": "error", "result": None}]
    answer, _ = compose_answer(failed)
    assert "资产信息暂时没查到" in answer


def test_ticket_detail_query_by_ticket_id() -> None:
    query = "TCK-1A2B3C4D 处理到哪了"
    assert ticket_id_from_query(query) == "TCK-1A2B3C4D"
    assert wants_ticket_status(query) is True
    assert classify_intent(query, "hardware") == "knowledge"

    state = initial_state(run_id="r_detail", user={"id": "u_102"}, query=query)
    state["intent"] = "knowledge"
    plan = rule_plan(state)
    assert [call["tool"] for call in plan] == ["query_tickets"]
    assert plan[0]["args"] == {"ticket_id": "TCK-1A2B3C4D"}

    state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "args": {"ticket_id": "TCK-1A2B3C4D"},
            "result": {
                "ticket": {
                    "id": "TCK-1A2B3C4D",
                    "title": "打印机离线",
                    "description": "三楼打印机无法连接网络",
                    "priority": "P2",
                    "category": "hardware",
                    "status": "in_progress",
                    "assignee": "张工",
                    "asset_id": "PC-20481",
                    "created_at": "2026-11-11T09:00:00+00:00",
                    "resolved_at": "2026-11-12T10:30:00+00:00",
                }
            },
        }
    ]
    answer, citations = compose_answer(state)
    assert "你名下工单 TCK-1A2B3C4D（处理中 / 普通优先级 / 硬件）" in answer
    assert "三楼打印机无法连接网络" in answer
    assert "资产：PC-20481" in answer
    assert "处理人：张工" in answer
    assert "解决：2026-11-12" in answer
    assert citations == []

    missing = initial_state(run_id="r_detail_missing", user={"id": "u_102"}, query=query)
    # tool.result 的 payload 不带 args，单号要从计划里取
    missing["plan"] = [{"tool": "query_tickets", "args": {"ticket_id": "TCK-DEADBEEF"}}]
    missing["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {"ticket": None},
        }
    ]
    answer, _ = compose_answer(missing)
    assert "没有查到工单 TCK-DEADBEEF" in answer


def test_finalize_ticket_date_scope() -> None:
    from datetime import UTC, datetime, timedelta

    today = datetime.now(UTC).date().isoformat()
    state = initial_state(run_id="r-ticket-date-final", user={"id": "u_102"}, query="今天的工单")
    state["tool_results"] = [
        {
            "tool": "query_tickets",
            "status": "ok",
            "result": {
                "tickets": [],
                "count": 0,
                "total": 0,
                "created_from": today,
                "created_to": today,
            },
        }
    ]
    answer, _ = compose_answer(state)
    assert "你名下没有查到今天的工单" in answer

    last_week_end = datetime.now(UTC).date() - timedelta(
        days=datetime.now(UTC).date().weekday() + 1
    )
    last_week_start = last_week_end - timedelta(days=6)
    state["query"] = "上周的工单"
    state["tool_results"][0]["result"]["created_from"] = last_week_start.isoformat()
    state["tool_results"][0]["result"]["created_to"] = last_week_end.isoformat()
    answer, _ = compose_answer(state)
    assert "上周的工单" in answer

    state["query"] = "2026-01-05 的工单"
    state["tool_results"][0]["result"]["created_from"] = "2026-01-05"
    state["tool_results"][0]["result"]["created_to"] = "2026-01-05"
    answer, _ = compose_answer(state)
    assert "「2026-01-05」的工单" in answer

    state["query"] = "今年的工单"
    state["tool_results"][0]["result"]["created_from"] = f"{datetime.now(UTC).year}-01-01"
    state["tool_results"][0]["result"]["created_to"] = today
    answer, _ = compose_answer(state)
    assert "今年的工单" in answer

    now = datetime.now(UTC).date()
    quarter_start = now.replace(month=3 * ((now.month - 1) // 3) + 1, day=1)
    state["query"] = "本季度的工单"
    state["tool_results"][0]["result"]["created_from"] = quarter_start.isoformat()
    state["tool_results"][0]["result"]["created_to"] = today
    answer, _ = compose_answer(state)
    assert "本季度的工单" in answer

    before_yesterday = datetime.now(UTC).date() - timedelta(days=2)
    state["query"] = "前天的工单"
    state["tool_results"][0]["result"]["created_from"] = before_yesterday.isoformat()
    state["tool_results"][0]["result"]["created_to"] = before_yesterday.isoformat()
    answer, _ = compose_answer(state)
    assert "前天的工单" in answer


def test_asset_ip_filter_from_query_and_plan() -> None:
    assert asset_ip_from_query("IP 10.20.31.44 的资产") == "10.20.31.44"
    assert asset_ip_from_query("我的电脑 IP 是多少") is None
    assert classify_intent("IP 10.20.31.44 的资产", "other") == "asset_check"
    state = initial_state(run_id="r-asset-ip", user={"id": "u_102"}, query="IP 10.20.31.44 的资产")
    state["intent"] = "asset_check"
    plan = rule_plan(state)
    assert plan[0]["tool"] == "query_cmdb"
    assert plan[0]["args"] == {"ip": "10.20.31.44"}

    state["tool_results"] = [
        {
            "tool": "query_cmdb",
            "status": "ok",
            "result": {"assets": [], "count": 0, "total": 0, "ip": "10.20.31.44"},
        }
    ]
    answer, _ = compose_answer(state)
    assert "IP 10.20.31.44 的资产" in answer
