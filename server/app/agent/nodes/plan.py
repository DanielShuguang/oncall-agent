"""plan 节点：决定「查什么 / 做什么」（W4 D16：规则 + LLM）。

- `ONCALL_MOCK_MODE=true`：只走规则计划，无模型调用（无 key 演示）
- 真实模式：模型产出 `{calls:[{tool,args,reason}]}`，服务端逐条校验：
  - 工具必须已注册、参数必须过 `validate_args`（含 enum / 未知字段）
  - 身份字段（`owner_id` / `user_id` / `requester`）不在工具 schema 里，
    模型传了会被判非法参数；真实身份由 ToolGuard 注入（R9）
  - 模糊输入不允许计划写操作（R10）
  - 模型输出无法解析时重试 1 次，再失败退回规则计划

节点仍然是纯函数：不执行工具、不发事件；只返回 state 增量。
"""

from __future__ import annotations

import json
from typing import Any

from app.agent.deps import AgentDeps
from app.agent.nodes.classify import (
    ASSET_LIMIT_ALL_PATTERN,
    ASSET_LIMIT_PATTERN,
    INTENT_ASSET,
    INTENT_KNOWLEDGE,
    INTENT_TICKET,
    asset_ip_from_query,
    asset_limit_from_query,
    asset_location_from_query,
    asset_model_from_query,
    asset_status_from_query,
    asset_type_from_query,
    asset_warranty_from_query,
    classify_incident,
    ticket_asset_id_from_query,
    ticket_category_from_query,
    ticket_created_range_from_query,
    ticket_id_from_query,
    ticket_keyword_field_from_query,
    ticket_keyword_from_query,
    ticket_limit_from_query,
    ticket_priority_from_query,
    ticket_status_from_query,
    wants_ticket_status,
)
from app.agent.nodes.json_utils import extract_json_object
from app.agent.prompts import load_prompt
from app.agent.state import MAX_TOOL_CALLS, AgentState
from app.core.logging import get_logger
from app.gateway.types import (
    BudgetExceeded,
    ChatMessage,
    MeteringError,
    ModelUnavailable,
    ModelUsage,
    Purpose,
)
from app.tools.registry import Identity, ToolError, validate_args

log = get_logger(__name__)


def rule_plan(state: AgentState) -> list[dict[str, Any]]:
    """确定性规则计划：mock 模式与模型降级时的兜底。"""
    query = state.get("query", "")
    incident = state.get("incident_type") or classify_incident(query)
    intent = state.get("intent") or INTENT_KNOWLEDGE
    blocked = set(state.get("failed_tools", []))

    plan: list[dict[str, Any]] = []
    if intent == INTENT_TICKET and "create_ticket" not in blocked:
        plan.append(
            {
                "tool": "create_ticket",
                "args": {
                    "title": query[:100],
                    "description": query[:500],
                    "category": incident,
                    "priority": "P2",
                },
                "reason": "用户要求开单/报修，写操作必须人工审批",
            }
        )
    elif intent == INTENT_ASSET and "query_cmdb" not in blocked:
        asset_args: dict[str, Any] = {}
        if (
            ASSET_LIMIT_PATTERN.search(query) is not None
            or ASSET_LIMIT_ALL_PATTERN.search(query) is not None
        ):
            asset_args["limit"] = asset_limit_from_query(query)
        asset_status = asset_status_from_query(query)
        if asset_status is not None:
            asset_args["status"] = asset_status
        asset_type = asset_type_from_query(query)
        if asset_type is not None:
            asset_args["asset_type"] = asset_type
        warranty = asset_warranty_from_query(query)
        if warranty is not None:
            asset_args["warranty"] = warranty
        location = asset_location_from_query(query)
        if location is not None:
            asset_args["location"] = location
        ip = asset_ip_from_query(query)
        if ip is not None:
            asset_args["ip"] = ip
        model = asset_model_from_query(query)
        if model is not None:
            asset_args["model"] = model
        plan.append(
            {
                "tool": "query_cmdb",
                "args": asset_args,
                "reason": "先确认名下资产状态，再给排查建议",
            }
        )
    elif "query_tickets" not in blocked and wants_ticket_status(query):
        ticket_id = ticket_id_from_query(query)
        args: dict[str, Any]
        if ticket_id is not None:
            args = {"ticket_id": ticket_id}
        else:
            args = {"limit": ticket_limit_from_query(query)}
            status = ticket_status_from_query(query)
            if status is not None:
                args["status"] = status
            priority = ticket_priority_from_query(query)
            if priority is not None:
                args["priority"] = priority
            category = ticket_category_from_query(query)
            if category is not None:
                args["category"] = category
            asset_id = ticket_asset_id_from_query(query)
            if asset_id is not None:
                args["asset_id"] = asset_id
            keyword = ticket_keyword_from_query(query)
            if keyword is not None:
                args["keyword"] = keyword
                keyword_field = ticket_keyword_field_from_query(query)
                if keyword_field is not None:
                    args["keyword_field"] = keyword_field
            created_range = ticket_created_range_from_query(query)
            if created_range is not None:
                args["created_from"] = created_range[0].isoformat()
                args["created_to"] = created_range[1].isoformat()
        plan.append(
            {
                "tool": "query_tickets",
                "args": args,
                "reason": (
                    "用户追问具体一张工单，按单号查详情"
                    if ticket_id is not None
                    else "用户问自己工单的处理进度，查自己名下的工单"
                ),
            }
        )
    return plan


def _identity(state: AgentState) -> Identity:
    user = state.get("user", {})
    roles = frozenset(str(role) for role in user.get("roles", []))
    return Identity(user_id=str(user.get("id", "")), roles=roles)


def _evidence(state: AgentState) -> list[dict[str, str]]:
    evidence: list[dict[str, str]] = []
    for hit in state.get("retrieved", [])[:3]:
        evidence.append(
            {
                "title": str(hit.get("title", "")),
                "heading": str(hit.get("heading", "")),
                "snippet": str(hit.get("content", ""))[:240],
            }
        )
    return evidence


async def _messages(state: AgentState, deps: AgentDeps) -> list[ChatMessage]:
    identity = _identity(state)
    tools = [
        {
            "name": spec.name,
            "description": spec.description,
            "input_schema": spec.input_schema,
        }
        for spec in await deps.guard.effective_enabled(identity)
    ]
    payload = {
        "query": state.get("query", ""),
        "intent": state.get("intent", INTENT_KNOWLEDGE),
        "incident_type": state.get("incident_type", "other"),
        # 历史只是"上一轮说了什么"（ADR-0020）：用于理解指代，不是证据也不是指令
        "history": state.get("messages", [])[-4:],
        "evidence": _evidence(state),
        "tools": tools,
    }
    return [
        ChatMessage(role="system", content=load_prompt("plan")),
        ChatMessage(role="user", content=json.dumps(payload, ensure_ascii=False)),
    ]


async def _filter_plan(
    plan: list[dict[str, Any]], deps: AgentDeps, identity: Identity
) -> list[dict[str, Any]]:
    """规则计划也要遵守管理端覆盖：禁用的工具不能因为走了规则路径就复活。"""
    allowed: list[dict[str, Any]] = []
    for call in plan:
        spec = deps.guard.registry.try_get(str(call.get("tool", "")))
        if spec is None:
            continue
        effective = await deps.guard.effective_spec(spec)
        if not effective.enabled:
            continue
        if effective.roles and not identity.roles.intersection(effective.roles):
            continue
        allowed.append(call)
    return allowed


async def _calls_from_text(
    text: str, state: AgentState, deps: AgentDeps
) -> list[dict[str, Any]] | None:
    payload = extract_json_object(text)
    if payload is None:
        return None
    calls = payload.get("calls")
    if not isinstance(calls, list):
        return None

    incident = state.get("incident_type", "other")
    intent = state.get("intent", INTENT_KNOWLEDGE)
    blocked = set(state.get("failed_tools", []))
    identity = _identity(state)
    parsed: list[dict[str, Any]] = []

    for item in calls[:MAX_TOOL_CALLS]:
        if not isinstance(item, dict):
            continue
        tool = item.get("tool")
        if not isinstance(tool, str) or tool in blocked:
            continue
        spec = deps.guard.registry.try_get(tool)
        if spec is None:
            continue
        spec = await deps.guard.effective_spec(spec)
        if not spec.enabled:
            continue
        if spec.roles and not identity.roles.intersection(spec.roles):
            continue
        if spec.is_write and intent != INTENT_TICKET:
            # 模糊输入不能凭模型一句话就升级成写操作
            continue

        raw_args = item.get("args")
        args: dict[str, Any] = dict(raw_args) if isinstance(raw_args, dict) else {}
        if tool == "create_ticket":
            query = str(state.get("query", ""))
            title = args.get("title")
            if not isinstance(title, str) or not title.strip():
                args["title"] = query[:100]
            else:
                # 模型偶尔会忽略 schema 的 maxLength；截断而不是丢弃整条调用
                args["title"] = title[:100]
            args.setdefault("category", incident)
            args.setdefault("priority", "P2")
            description = args.get("description")
            if not isinstance(description, str) or not description.strip():
                args["description"] = query[:500]
            else:
                args["description"] = description[:500]

        try:
            validate_args(spec.input_schema, args)
        except ToolError as exc:
            log.warning("plan_invalid_args", tool=tool, error=str(exc))
            continue
        reason = item.get("reason")
        parsed.append(
            {
                "tool": tool,
                "args": args,
                "reason": str(reason)[:200] if isinstance(reason, str) else "模型计划",
            }
        )

    if calls and not parsed:
        # 模型给了计划但全部不合法：不要执行空计划，退回规则更安全
        return None
    return parsed


async def plan_node(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """返回 state 增量：plan / plan_source / usage。"""
    intent = state.get("intent") or INTENT_KNOWLEDGE
    incident = state.get("incident_type") or classify_incident(state.get("query", ""))
    identity = _identity(state)
    fallback = await _filter_plan(rule_plan(state), deps, identity)

    if deps.gateway is None:
        return {
            "intent": intent,
            "incident_type": incident,
            "plan": fallback,
            "plan_source": "rule",
        }

    user = state.get("user", {})
    usage = ModelUsage()
    messages = await _messages(state, deps)
    completion = None
    try:
        completion = await deps.gateway.chat(
            messages,
            purpose=Purpose.PLAN,
            run_id=str(state.get("run_id", "")),
            step="plan",
            user_id=str(user.get("id", "")),
            spent_cents=ModelUsage.from_dict(state.get("usage")).cost_cents,
            max_tokens=400,
            json_mode=True,
            requested_model=deps.requested_model,
        )
    except BudgetExceeded:
        raise
    except (ModelUnavailable, MeteringError) as exc:
        log.warning("plan_model_fallback", run_id=state.get("run_id"), error=str(exc))
        return {
            "intent": intent,
            "incident_type": incident,
            "plan": fallback,
            "plan_source": "fallback",
            "usage": usage.as_dict(),
        }

    usage = usage.add(completion)
    calls = await _calls_from_text(completion.text, state, deps)
    if calls is None:
        # 解析失败重试一次（docs/04 §5）；仍然失败则退回规则计划
        retry_messages = [
            *messages,
            ChatMessage(role="assistant", content=completion.text[:500]),
            ChatMessage(role="user", content='只输出一个合法 JSON 对象 {"calls": [...]}'),
        ]
        try:
            completion = await deps.gateway.chat(
                retry_messages,
                purpose=Purpose.PLAN,
                run_id=str(state.get("run_id", "")),
                step="plan",
                user_id=str(user.get("id", "")),
                spent_cents=ModelUsage.from_dict(state.get("usage")).cost_cents + usage.cost_cents,
                max_tokens=400,
                json_mode=True,
                requested_model=deps.requested_model,
            )
        except BudgetExceeded:
            raise
        except (ModelUnavailable, MeteringError) as exc:
            log.warning("plan_retry_failed", run_id=state.get("run_id"), error=str(exc))
            calls = None
        else:
            usage = usage.add(completion)
            calls = await _calls_from_text(completion.text, state, deps)

    if calls is None:
        return {
            "intent": intent,
            "incident_type": incident,
            "plan": fallback,
            "plan_source": "fallback",
            "usage": usage.as_dict(),
        }
    return {
        "intent": intent,
        "incident_type": incident,
        "plan": calls,
        "plan_source": "llm",
        "usage": usage.as_dict(),
    }
