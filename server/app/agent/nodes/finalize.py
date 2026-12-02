"""finalize 节点：拼装回答 + 引用（W2 D9）。

规则：
1. 有检索结果 → 抽取式回答，每条引用标注 `[1] [2]`，并只保留真正用到的引用
2. 无检索结果 / 低于阈值 → 固定兜底话术，不生成、不臆造（docs/05 §5.4）
3. 工具结果（资产状态 / 已创建的工单）作为前缀，工具失败不中断回答

W3 接模型后，这里保留「无引用不回答」的校验：模型给出的引用必须来自
本次 `retrieved`，否则丢弃该句并降级为兜底（docs/04 §5）。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from app.agent.deps import AgentDeps
from app.agent.state import AgentState
from app.rag.text import tokenize

MAX_CITATIONS = 3
MAX_SENTENCE_CHARS = 180
#: Markdown 列表标记：回答自己会加 "1. "，正文里原有的编号要去掉，否则出现 "1. 2. …"
_LIST_MARKER = re.compile(r"^(?:\d+[.)]|[-*+•])\s+")

REFUSAL = (
    "知识库里没有检索到可直接引用的处理方法。"
    "可以补充设备型号与报错信息，或让我帮你开一张工单转 IT 服务台。"
)
_TAIL = "如果以上步骤仍不能解决，我可以帮你开一张报修工单。"


def _first_tool(state: AgentState, tool: str) -> dict[str, Any] | None:
    for item in state.get("tool_results", []):
        if item.get("tool") == tool:
            return item
    return None


def _sentences(text: str) -> list[str]:
    # Markdown 里一行可能只是软换行；先接回整句，列表项（- / 1.）保留边界
    normalized = re.sub(r"\n(?![ \t]*(?:[-*+]|\d+\.)\s)", "", text.replace("\r", ""))
    for separator in ("。", "！", "？", "!", "?", "；", ";"):
        normalized = normalized.replace(separator, "\n")
    lines = (_LIST_MARKER.sub("", line.strip()).strip() for line in normalized.splitlines())
    return [line for line in lines if line]


def _best_sentence(content: str, query_tokens: set[str]) -> str:
    candidates = _sentences(content)
    if not candidates:
        return content.strip()[:MAX_SENTENCE_CHARS]

    def weight(token: str) -> float:
        # 型号/错误码/数字单位（P0、25MB）比单字更能决定答案是否命中
        if token.isascii():
            return 3.0
        return 2.0 if len(token) >= 2 else 1.0

    total = sum(weight(token) for token in query_tokens) or 1.0
    best = candidates[0]
    best_score = -1.0
    for sentence in candidates:
        overlap = query_tokens & set(tokenize(sentence))
        score = sum(weight(token) for token in overlap) / total
        # 太短的句子信息量不足，同分时优先信息更完整的
        if 10 <= len(sentence) <= MAX_SENTENCE_CHARS:
            score += 0.01
        if score > best_score:
            best, best_score = sentence, score
    if len(best) > MAX_SENTENCE_CHARS:
        best = best[:MAX_SENTENCE_CHARS].rstrip() + "…"
    return best


def _asset_prefix(state: AgentState) -> str | None:
    asset_call = _first_tool(state, "query_cmdb")
    result = asset_call.get("result") if asset_call is not None else None
    if asset_call is None:
        return None
    assets = result.get("assets") if isinstance(result, dict) else None
    if not isinstance(assets, list):
        # 工具失败不中断 run，按 docs/06 §6 的降级话术继续给建议
        return "资产信息暂时没查到（数据可能过期），我按通用步骤给你建议。"
    applied_status = result.get("status") if isinstance(result, dict) else None
    status_label = (
        _ASSET_STATUS_LABELS.get(applied_status, applied_status)
        if isinstance(applied_status, str) and applied_status
        else None
    )
    applied_type = result.get("asset_type") if isinstance(result, dict) else None
    type_label = (
        _ASSET_TYPE_LABELS.get(applied_type, applied_type)
        if isinstance(applied_type, str) and applied_type
        else None
    )
    applied_warranty = result.get("warranty") if isinstance(result, dict) else None
    warranty_label = (
        _ASSET_WARRANTY_LABELS.get(applied_warranty, applied_warranty)
        if isinstance(applied_warranty, str) and applied_warranty
        else None
    )
    applied_location = result.get("location") if isinstance(result, dict) else None
    location_label = (
        applied_location.strip()
        if isinstance(applied_location, str) and applied_location.strip()
        else None
    )
    applied_ip = result.get("ip") if isinstance(result, dict) else None
    ip_label = applied_ip.strip() if isinstance(applied_ip, str) and applied_ip.strip() else None
    applied_model = result.get("model") if isinstance(result, dict) else None
    model_label = (
        applied_model.strip() if isinstance(applied_model, str) and applied_model.strip() else None
    )
    scope = _asset_scope(
        status_label,
        type_label,
        warranty_label,
        location_label,
        ip_label,
        model_label,
    )
    if not assets:
        if scope:
            return f"你名下没有查到{scope}资产（CMDB 里没有登记），我按通用步骤给你建议。"
        return "你名下暂时没有查到资产记录（CMDB 里没有登记），我按通用步骤给你建议。"
    query = state.get("query") or ""
    wants_warranty = any(word in query for word in ("保修", "过保", "到期", "保质"))
    wants_location = any(word in query for word in ("在哪", "位置", "放在", "位于", "工位"))
    wants_ip = bool(re.search(r"(?<![a-z])ip(?![a-z])|ip地址|网络地址", query, re.IGNORECASE))

    def extras(item: object) -> str:
        if not isinstance(item, dict):
            return ""
        parts: list[str] = []
        warranty = str(item.get("warranty_until") or "").strip()
        if wants_warranty and warranty:
            try:
                expired = datetime.fromisoformat(warranty[:10]).date() < datetime.now(UTC).date()
            except ValueError:
                expired = False
            parts.append(f"已过保（{warranty}）" if expired else f"保修至 {warranty}")
        location = str(item.get("location") or "").strip()
        if wants_location and location:
            parts.append(f"位置 {location}")
        ip = str(item.get("ip") or "").strip()
        if wants_ip and ip:
            parts.append(f"IP {ip}")
        return f"，{'，'.join(parts)}" if parts else ""

    if len(assets) == 1 and isinstance(assets[0], dict):
        asset = assets[0]
        status = str(asset.get("status") or "")
        status_label = _ASSET_STATUS_LABELS.get(status, status or "未知")
        asset_type = str(asset.get("type") or "")
        type_label = _ASSET_TYPE_LABELS.get(asset_type, asset_type) if asset_type else ""
        meta = f"{asset.get('asset_id', '-')}"
        if type_label:
            meta = f"{meta}，{type_label}"
        return (
            f"已确认你名下的 {asset.get('model', '设备')}"
            f"（{meta}）状态为 {status_label}{extras(asset)}。"
        )

    def describe(item: object) -> str:
        if not isinstance(item, dict):
            return "设备"
        status = str(item.get("status") or "")
        status_label = _ASSET_STATUS_LABELS.get(status, status or "未知")
        asset_type = str(item.get("type") or "")
        type_label = _ASSET_TYPE_LABELS.get(asset_type, asset_type) if asset_type else ""
        meta = f"{item.get('asset_id', '-')}"
        if type_label:
            meta = f"{meta}，{type_label}"
        return f"{item.get('model', '设备')}（{meta}，{status_label}{extras(item)}）"

    shown = "、".join(describe(item) for item in assets[:3])
    total = result.get("total") if isinstance(result, dict) else None
    if scope is None:
        if isinstance(total, int) and total > len(assets):
            return f"你名下共有 {total} 台资产，先列 {len(assets)} 台（按资产号），例如：{shown}。"
        if len(assets) <= 3:
            return f"已确认你名下 {len(assets)} 台资产：{shown}。"
        return f"已确认你名下 {len(assets)} 台资产，例如：{shown}。"
    subject = f"你名下{scope}资产"
    if isinstance(total, int) and total > len(assets):
        return f"{subject}共有 {total} 台，先列 {len(assets)} 台（按资产号），例如：{shown}。"
    if len(assets) <= 3:
        return f"已确认{subject} {len(assets)} 台：{shown}。"
    return f"已确认{subject} {len(assets)} 台，例如：{shown}。"


def _ticket_prefix(state: AgentState) -> str | None:
    call = _first_tool(state, "create_ticket")
    ticket = call.get("result") if call is not None else None
    if isinstance(ticket, dict):
        return (
            f"已为你创建工单 {ticket.get('id', '-')}"
            f"（{ticket.get('priority', 'P2')}）：{ticket.get('title', '报修')}。"
        )
    if call is not None:
        return "工单没有创建成功，请手动提交或联系 IT 服务台。"
    return None


def _asset_scope(
    status_label: str | None,
    type_label: str | None,
    warranty_label: str | None = None,
    location_label: str | None = None,
    ip_label: str | None = None,
    model_label: str | None = None,
) -> str | None:
    labels = [label for label in (status_label, type_label) if label]
    if not labels and not warranty_label:
        scope = None
    elif not labels:
        scope = f"「{warranty_label}」"
    else:
        scope = f"「{labels[0]}」" if len(labels) == 1 else f"「{labels[0]}」的「{labels[1]}」"
        if warranty_label:
            scope = f"{scope}（{warranty_label}）"
    if location_label:
        scope = f"位于「{location_label}」的{scope}" if scope else f"位于「{location_label}」的"
    if ip_label:
        scope = f"IP {ip_label} 的{scope}" if scope else f"IP {ip_label} 的"
    if model_label:
        scope = f"型号「{model_label}」的{scope}" if scope else f"型号「{model_label}」的"
    return scope


_ASSET_TYPE_LABELS = {
    "laptop": "笔记本",
    "desktop": "台式机",
    "monitor": "显示器",
    "printer": "打印机",
    "server": "服务器",
}

_ASSET_STATUS_LABELS = {
    "online": "在线",
    "offline": "离线",
    "repairing": "维修中",
}

_ASSET_WARRANTY_LABELS = {
    "expired": "已过保",
    "active": "在保",
}

_TICKET_STATUS_LABELS = {
    "open": "待处理",
    "in_progress": "处理中",
    "resolved": "已解决",
    "closed": "已关闭",
}

_TICKET_PRIORITY_LABELS = {
    "P0": "最高优先级",
    "P1": "高优先级",
    "P2": "普通优先级",
    "P3": "低优先级",
}

_TICKET_CATEGORY_LABELS = {
    "hardware": "硬件",
    "network": "网络",
    "software": "软件",
    "account": "账号",
}


def _planned_ticket_id(state: AgentState) -> str | None:
    """从计划里取本次查询的单号；tool_result 的 payload 不带 args。"""
    plan = state.get("plan")
    if not isinstance(plan, list):
        return None
    for call in plan:
        if not isinstance(call, dict) or call.get("tool") != "query_tickets":
            continue
        args = call.get("args")
        if isinstance(args, dict) and isinstance(args.get("ticket_id"), str):
            return str(args["ticket_id"])
    return None


def _ticket_detail_answer(ticket: Any, ticket_id: str | None) -> str:
    """用单张工单的详情直接回答；查不到时不透露这张单是否存在。"""
    if not isinstance(ticket, dict):
        shown = ticket_id or "这张工单"
        return f"你名下没有查到工单 {shown}。单号可能不对，或这张单不属于当前账号。"
    ticket_no = str(ticket.get("id") or ticket_id or "-")
    status = str(ticket.get("status") or "")
    status_label = _TICKET_STATUS_LABELS.get(status, status or "未知")
    priority = str(ticket.get("priority") or "P2")
    category = str(ticket.get("category") or "")
    category_label = _TICKET_CATEGORY_LABELS.get(category, category or "未分类")
    title = str(ticket.get("title") or "未命名")
    priority_label = _TICKET_PRIORITY_LABELS.get(priority, priority)
    lines = [
        f"你名下工单 {ticket_no}（{status_label} / {priority_label} / {category_label}）：{title}"
    ]
    description = ticket.get("description")
    if isinstance(description, str) and description.strip():
        lines.append(f"问题：{description.strip()[:200]}")
    asset_id = str(ticket.get("asset_id") or "").strip()
    if asset_id:
        lines.append(f"资产：{asset_id}")
    assignee = ticket.get("assignee")
    lines.append(f"处理人：{assignee if isinstance(assignee, str) and assignee else '未分配'}")
    created = str(ticket.get("created_at") or "")[:10]
    if created:
        lines.append(f"创建：{created}")
    resolved = str(ticket.get("resolved_at") or "")[:10]
    if resolved:
        lines.append(f"解决：{resolved}")
    return "\n".join(lines) + "\n"


def _ticket_date_label(result: dict[str, Any]) -> str | None:
    """把工具返回的 UTC 日期闭区间转成回答里的时间范围标签。"""
    raw_from = result.get("created_from")
    raw_to = result.get("created_to")
    if not isinstance(raw_from, str) or not isinstance(raw_to, str):
        return None
    try:
        start = datetime.fromisoformat(raw_from).date()
        end = datetime.fromisoformat(raw_to).date()
    except ValueError:
        return None
    today = datetime.now(UTC).date()
    if start == end == today:
        return "今天的"
    if start == end == today - timedelta(days=1):
        return "昨天的"
    if start == end == today - timedelta(days=2):
        return "前天的"
    last_week_end = today - timedelta(days=today.weekday() + 1)
    last_week_start = last_week_end - timedelta(days=6)
    if start == last_week_start and end == last_week_end:
        return "上周的"
    last_month_end = today.replace(day=1) - timedelta(days=1)
    if start == last_month_end.replace(day=1) and end == last_month_end:
        return "上个月的"
    current_quarter = today.replace(month=3 * ((today.month - 1) // 3) + 1, day=1)
    if start == current_quarter and end == today:
        return "本季度的"
    last_quarter_end = current_quarter - timedelta(days=1)
    if (
        start == last_quarter_end.replace(month=3 * ((last_quarter_end.month - 1) // 3) + 1, day=1)
        and end == last_quarter_end
    ):
        return "上季度的"
    if start == today.replace(month=1, day=1) and end == today:
        return "今年的"
    last_year_end = today.replace(month=1, day=1) - timedelta(days=1)
    if start == last_year_end.replace(month=1, day=1) and end == last_year_end:
        return "去年的"
    if start == today - timedelta(days=today.weekday()) and end == today:
        return "本周的"
    if start == today.replace(day=1) and end == today:
        return "本月的"
    if end == today and start < today:
        return f"最近 {(today - start).days + 1} 天的"
    if start == end:
        return f"「{start.isoformat()}」的"
    return f"{start.isoformat()} 至 {end.isoformat()} 的"


def _tickets_answer(state: AgentState) -> str | None:
    """用 query_tickets 的结果直接回答「我的工单到哪了」。

    自述数据以账本/工单表为准，不再拼知识库步骤：用户问的是自己那张单的
    状态，检索到的「如何报修」流程反而是噪声。
    """
    call = _first_tool(state, "query_tickets")
    if call is None:
        return None
    result = call.get("result")
    if isinstance(result, dict) and "ticket" in result:
        args = call.get("args")
        raw_id = args.get("ticket_id") if isinstance(args, dict) else None
        if not isinstance(raw_id, str):
            raw_id = _planned_ticket_id(state)
        return _ticket_detail_answer(result.get("ticket"), raw_id)
    tickets = result.get("tickets") if isinstance(result, dict) else None
    if not isinstance(tickets, list):
        return "工单信息暂时没查到，请稍后重试或联系 IT 服务台。"
    applied_status = result.get("status") if isinstance(result, dict) else None
    date_label = _ticket_date_label(result) if isinstance(result, dict) else None
    status_label = (
        _TICKET_STATUS_LABELS.get(applied_status, applied_status)
        if isinstance(applied_status, str) and applied_status
        else None
    )
    applied_priority = result.get("priority") if isinstance(result, dict) else None
    priority_label = (
        _TICKET_PRIORITY_LABELS.get(applied_priority, applied_priority)
        if isinstance(applied_priority, str) and applied_priority
        else None
    )
    applied_category = result.get("category") if isinstance(result, dict) else None
    category_label = (
        _TICKET_CATEGORY_LABELS.get(applied_category, applied_category)
        if isinstance(applied_category, str) and applied_category
        else None
    )
    applied_asset = result.get("asset_id") if isinstance(result, dict) else None
    applied_keyword = result.get("keyword") if isinstance(result, dict) else None
    scope = "的".join(
        label
        for label in (
            status_label and f"「{status_label}」",
            priority_label and f"「{priority_label}」",
            category_label and f"「{category_label}」",
        )
        if label
    )
    if isinstance(applied_keyword, str) and applied_keyword:
        raw_field = result.get("keyword_field") if isinstance(result, dict) else None
        field = raw_field if isinstance(raw_field, str) else ""
        field_label = {"title": "标题", "description": "描述"}.get(field, "")
        scope = f"{field_label}关于「{applied_keyword}」的{scope}"
    if isinstance(applied_asset, str) and applied_asset:
        scope = f"资产 {applied_asset} 的{scope}"
    if date_label:
        scope = f"{date_label}{('的' + scope) if scope else ''}"
    if not tickets:
        if scope:
            return f"你名下没有查到{scope}工单。"
        return "你名下暂时没有查到工单。"
    # 工具允许 limit 到 20，回答只列最近 5 张；头部按实际展示数量说，别声称列了 20 张。
    shown = [ticket for ticket in tickets[:5] if isinstance(ticket, dict)]
    if not shown:
        return "工单信息暂时没查到，请稍后重试或联系 IT 服务台。"
    total = result.get("total") if isinstance(result, dict) else None
    subject = f"你名下{scope}工单" if scope else "你名下"
    if isinstance(total, int) and total >= len(shown):
        if total > len(shown):
            header = f"{subject}共有 {total} 张工单，先列最近 {len(shown)} 张："
        else:
            header = f"{subject}共有 {total} 张工单："
    elif len(shown) < len(tickets):
        header = f"{subject}最近有 {len(tickets)} 张工单，先列最近 {len(shown)} 张："
    else:
        header = f"{subject}最近有 {len(tickets)} 张工单："
    lines = [header]
    for ticket in shown:
        status = str(ticket.get("status") or "")
        status_label = _TICKET_STATUS_LABELS.get(status, status or "未知")
        created = str(ticket.get("created_at") or "")[:10]
        suffix = f"（{created}）" if created else ""
        title = " ".join(str(ticket.get("title") or "未命名").split())
        category = str(ticket.get("category") or "")
        category_label = _TICKET_CATEGORY_LABELS.get(category, category or "未分类")
        priority_code = str(ticket.get("priority") or "P2")
        priority_label = _TICKET_PRIORITY_LABELS.get(priority_code, priority_code)
        line = (
            f"- {ticket.get('id', '-')}（{status_label} / "
            f"{priority_label} / {category_label}）：{title[:60]}{suffix}"
        )
        resolved = str(ticket.get("resolved_at") or "")[:10]
        if resolved:
            line += f"；完成：{resolved}"
        # 规则计划会同时写 title=query[:100]、description=query[:500]；
        # 只比完整 title 会在 query>100 时让前 60 字重复一遍。
        description = " ".join(str(ticket.get("description") or "").split())
        if description and description != title:
            snippet = description[:60]
            if snippet and not title.startswith(snippet):
                line += f"；问题：{snippet}"
        assignee = " ".join(str(ticket.get("assignee") or "").split())
        if assignee:
            line += f"；处理人：{assignee}"
        asset_id = str(ticket.get("asset_id") or "").strip()
        if asset_id:
            line += f"；资产：{asset_id}"
        lines.append(line)
    return "\n".join(lines) + "\n"


def _select_hits(retrieved: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """选出最多 3 条引用：先保每篇文档的最佳切片，再用高分切片补满。

    只看分数取 Top-3 会出现两个问题：
    - 多跳问题（打印机过保）的保修文档排第 4，被同文档的 3 个切片挤掉
    - 噪声文档碰巧词面重合，被当作第 3 条引用
    """
    if not retrieved:
        return []
    # 归档文档只用于召回对照，不能进引用，也不能参与阈值计算：
    # 旧版本文档常因词面重合拿到最高分，一旦用它算 threshold，
    # 在用的文档会被整体压掉（W6 审阅发现的边界）。
    usable = [hit for hit in retrieved if "归档" not in str(hit.get("title", ""))]
    if not usable:
        return []
    top_score = max(float(hit.get("score", 0.0)) for hit in usable)
    threshold = top_score * 0.8
    best_by_document: dict[str, dict[str, Any]] = {}
    for hit in usable:
        document_id = str(hit.get("document_id", ""))
        if document_id not in best_by_document:
            best_by_document[document_id] = hit
    selected = [
        hit for hit in best_by_document.values() if float(hit.get("score", 0.0)) >= threshold
    ]
    selected.sort(key=lambda hit: -float(hit.get("score", 0.0)))
    selected = selected[:MAX_CITATIONS]

    chosen = {int(hit.get("chunk_id", 0)) for hit in selected}
    primary_doc = str(selected[0].get("document_id", "")) if selected else ""
    for hit in usable:
        if len(selected) >= MAX_CITATIONS:
            break
        chunk_id = int(hit.get("chunk_id", 0))
        if chunk_id in chosen:
            continue
        score = float(hit.get("score", 0.0))
        # 补位不能为了凑满 3 条引入低分噪声（W6 D26 实测 cite_acc 只有 89%）。
        # 同一篇文档的后续步骤放宽到 0.6：排查类答案需要覆盖不同步骤；
        # 跨文档仍需过 0.8 阈值，否则多跳问题会把无关文档当第二证据。
        floor = top_score * 0.6 if str(hit.get("document_id", "")) == primary_doc else threshold
        if score < floor:
            continue
        selected.append(hit)
        chosen.add(chunk_id)
    # 不按分数重排：跨文档的最佳切片要保留在引用里（多跳问题的另一半证据），
    # 同文档的高分切片只用于补满剩余位置。
    return selected[:MAX_CITATIONS]


def compose_answer(state: AgentState) -> tuple[str, list[dict[str, Any]]]:
    parts: list[str] = []
    prefix = _asset_prefix(state)
    if prefix:
        parts.append(prefix)
    ticket_prefix = _ticket_prefix(state)
    if ticket_prefix:
        parts.append(ticket_prefix)
    tickets_answer = _tickets_answer(state)
    if tickets_answer is not None:
        parts.append(tickets_answer)
        # 查自己工单：以工具结果为准，不再用知识库步骤凑答案，也不产生引用
        return "".join(parts), []

    retrieved = state.get("retrieved", [])
    citation_by_chunk = {
        int(citation["chunk_id"]): citation
        for citation in state.get("citations", [])
        if isinstance(citation, dict) and "chunk_id" in citation
    }
    # 追问的上下文查询（上一轮问题 + 本轮）用来挑句子：只说"那怎么办"时，
    # 单靠本轮 token 选出来的句子和问题毫无关系（ADR-0020）
    query_tokens = set(tokenize(state.get("context_query") or state.get("query", "")))

    if not retrieved:
        parts.append(REFUSAL)
        return "".join(parts), []

    selected = _select_hits(retrieved)
    used: list[dict[str, Any]] = []
    parts.append("根据内部知识库，建议按以下步骤处理：\n")
    for index, hit in enumerate(selected, start=1):
        content = str(hit.get("content", "")).strip()
        if not content:
            continue
        sentence = _best_sentence(content, query_tokens)
        parts.append(f"{index}. {sentence} [{index}]\n")
        citation = citation_by_chunk.get(int(hit.get("chunk_id", 0)))
        if citation is not None:
            used.append(citation)

    if not used:
        # 检索有结果但引用对不上：宁可拒答，也不输出不可溯源的内容
        return REFUSAL, []

    parts.append(_TAIL)
    return "".join(parts), used


def finalize_node(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """返回 state 增量：追加一条 assistant 消息 + 本次引用。"""
    del deps
    answer, citations = compose_answer(state)
    messages = [*state.get("messages", []), {"role": "assistant", "content": answer}]
    return {"messages": messages, "citations": citations}
