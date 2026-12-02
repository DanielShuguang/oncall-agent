"""classify 节点：意图识别（规则优先 + 小模型兜底，W4 D16）。

规则覆盖三类可执行意图；只有「规则完全没命中」的模糊输入才走小模型
（`ONCALL_MOCK_MODE=false` 时）。模型只允许把模糊输入判成
`knowledge` / `asset_check`，**不允许**凭模糊文本升级成 `ticket_create`：
开单是写操作，必须由用户明确表达（R10）。
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.agent.deps import AgentDeps
from app.agent.nodes.json_utils import extract_json_object
from app.agent.prompts import load_prompt
from app.agent.state import AgentState
from app.core.logging import get_logger
from app.gateway.types import (
    BudgetExceeded,
    ChatMessage,
    MeteringError,
    ModelUnavailable,
    ModelUsage,
    Purpose,
)

log = get_logger(__name__)

INTENT_TICKET = "ticket_create"
INTENT_ASSET = "asset_check"
INTENT_KNOWLEDGE = "knowledge"

INTENTS = {INTENT_TICKET, INTENT_ASSET, INTENT_KNOWLEDGE}
INCIDENT_TYPES = {"hardware", "network", "software", "account", "other"}

#: 写操作意图：命中即计划 create_ticket，由治理层挂起等审批（R10）。
#: 只收「明确要开单」的说法；“申请/审批”单独出现时多是政策咨询，交给 RAG。
WRITE_KEYWORDS = ("开单", "报修", "帮我申请", "提交申请", "申请开通")

#: 「我的工单到哪一步了」这类查自己工单的问法。含「报修」但不含明确开单动作时，
#: 不能被 WRITE_KEYWORDS 误判成新的写操作（否则用户只是问进度却又开一张单）。
TICKET_STATUS_KEYWORDS = (
    "我的工单",
    "我提交的工单",
    "我报修的",
    "工单进度",
    "报修进度",
    "报修单进度",
    "申请进度",
    "处理到哪",
    "修好了吗",
    "修好没",
)

#: 工单列表的显式状态词。只收明确状态，避免把「处理到哪」误判成 in_progress。
TICKET_STATUS_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("closed", ("已关闭", "关闭了", "关单了")),
    ("resolved", ("已解决", "解决了", "已完成", "处理完了")),
    ("in_progress", ("处理中", "正在处理", "进行中", "已受理")),
    ("open", ("待处理", "未处理", "还没处理", "排队中")),
)

#: 状态词必须和工单语境同时出现，避免「如何处理中文字符」被当成查工单。
TICKET_STATUS_CONTEXT = ("工单", "报修", "单号")

#: 优先级词只认「工单/单号」；「紧急报修」更像开单，不能当列表查询。
TICKET_PRIORITY_CONTEXT = ("工单", "单号")
TICKET_LIMIT_PATTERN = re.compile(
    r"(?:最近|最新|前|查看|查)\s*的?\s*(\d{1,2})\s*(?:张|条|个)?\s*工单"
)
TICKET_LIMIT_ALL_PATTERN = re.compile(r"(?:全部|所有)\s*(?:的)?\s*工单")


def ticket_limit_from_query(query: str, *, default: int = 5) -> int:
    """从「最近 3 张工单」这类问句里取列表条数，夹到 1–20。"""
    if TICKET_LIMIT_ALL_PATTERN.search(query) is not None:
        return 20
    match = TICKET_LIMIT_PATTERN.search(query)
    if match is None:
        return default
    return min(20, max(1, int(match.group(1))))


#: 工单列表的 UTC 自然日范围词。只收相对日期，避免把「今天」理解成知识问题。
TICKET_DATE_DAYS_PATTERN = re.compile(r"(?:最近|近)\s*(\d{1,3})\s*天")
TICKET_DATE_ISO_PATTERN = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:\s*(?:至|到|~)\s*(\d{4}-\d{2}-\d{2}))?"
)


def ticket_created_range_from_query(
    query: str, *, today: date | None = None
) -> tuple[date, date] | None:
    """从「今天/昨天/上周/上个月/最近 N 天」的工单推导 UTC 自然日闭区间。"""
    if "工单" not in query:
        return None
    current = today or datetime.now(UTC).date()
    if "今天" in query:
        return current, current
    if "前天" in query:
        before_yesterday = current - timedelta(days=2)
        return before_yesterday, before_yesterday
    if "昨天" in query:
        yesterday = current - timedelta(days=1)
        return yesterday, yesterday
    if "今年" in query:
        return current.replace(month=1, day=1), current
    if "去年" in query:
        last_year_end = current.replace(month=1, day=1) - timedelta(days=1)
        return last_year_end.replace(month=1, day=1), last_year_end
    if "本季度" in query or "这个季度" in query:
        return date(current.year, 3 * ((current.month - 1) // 3) + 1, 1), current
    if "上季度" in query or "上个季度" in query:
        current_quarter = date(current.year, 3 * ((current.month - 1) // 3) + 1, 1)
        last_quarter_end = current_quarter - timedelta(days=1)
        return date(
            last_quarter_end.year, 3 * ((last_quarter_end.month - 1) // 3) + 1, 1
        ), last_quarter_end
    iso_match = TICKET_DATE_ISO_PATTERN.search(query)
    if iso_match is not None:
        try:
            start = date.fromisoformat(iso_match.group(1))
            end = date.fromisoformat(iso_match.group(2) or iso_match.group(1))
        except ValueError:
            return None
        if start <= end:
            return start, end
        return None
    if any(word in query for word in ("近一周", "最近一周", "过去一周")):
        return current - timedelta(days=6), current
    if any(word in query for word in ("近一个月", "最近一个月", "过去一个月")):
        return current - timedelta(days=29), current
    if any(word in query for word in ("近三个月", "最近三个月", "过去三个月")):
        return current - timedelta(days=89), current
    if any(word in query for word in ("近半年", "最近半年", "过去半年")):
        return current - timedelta(days=179), current
    match = TICKET_DATE_DAYS_PATTERN.search(query)
    if match is not None:
        days = int(match.group(1))
        if 1 <= days <= 365:
            return current - timedelta(days=days - 1), current
    if "上周" in query:
        last_week_end = current - timedelta(days=current.weekday() + 1)
        return last_week_end - timedelta(days=6), last_week_end
    if "本周" in query or "这周" in query:
        return current - timedelta(days=current.weekday()), current
    if "上个月" in query or "上月" in query:
        last_month_end = current.replace(day=1) - timedelta(days=1)
        return last_month_end.replace(day=1), last_month_end
    if "本月" in query or "这个月" in query:
        return current.replace(day=1), current
    return None


def ticket_status_from_query(query: str) -> str | None:
    """从「已解决/处理中/待处理」等明确状态词推导 query_tickets 的 status。"""
    for status, keywords in TICKET_STATUS_FILTERS:
        if any(keyword in query for keyword in keywords):
            return status
    return None


#: 工单列表的显式优先级词；P0–P3 也接受小写。
TICKET_PRIORITY_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("P0", ("最高优先级", "非常紧急", "特别紧急")),
    ("P1", ("高优先级", "高优", "紧急")),
    ("P2", ("普通优先级", "中优先级", "普通")),
    ("P3", ("低优先级", "低优")),
)


def ticket_priority_from_query(query: str) -> str | None:
    """从「高优先级/紧急/P1」等词推导 query_tickets 的 priority。"""
    # 不能直接用 \b：中文在 Python 正则里也是 \w，「P0工单」的 0/工 之间没有边界。
    # 只排除 ASCII 字母数字相邻，避免把 IP0 / P10 里的 P1 当成优先级。
    match = re.search(r"(?<![A-Z0-9])P[0-3](?![0-9])", query.upper())
    if match is not None:
        return match.group(0)
    for priority, keywords in TICKET_PRIORITY_FILTERS:
        if any(keyword in query for keyword in keywords):
            return priority
    return None


#: 工单分类词；只在「工单」语境下使用，避免把「打印坏了」当成查单。
TICKET_CATEGORY_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("network", ("网络", "断网", "WiFi", "wifi", "VPN", "vpn", "连不上网")),
    ("hardware", ("硬件", "打印机", "电脑", "显示器", "蓝屏", "电池")),
    ("software", ("软件", "应用", "邮箱", "邮件")),
    ("account", ("账号", "账户", "密码", "登录", "权限")),
)

TICKET_CATEGORY_CONTEXT = ("工单",)


def ticket_category_from_query(query: str) -> str | None:
    """从「网络工单/打印机工单/密码工单」推导 query_tickets 的 category。"""
    for category, keywords in TICKET_CATEGORY_FILTERS:
        if any(keyword in query for keyword in keywords):
            return category
    return None


TICKET_KEYWORD_PATTERN = re.compile(
    r"(?P<field>标题|描述|问题)(?:里|中)?(?:包含|含有|提到)\s*"
    r"[「“\"']?(?P<keyword>[^」”\"'，。,\s]{2,40})"
)


def ticket_keyword_from_query(query: str) -> str | None:
    """从「标题里包含打印机的工单」提取关键词；必须带「工单」且是显式说法。"""
    if "工单" not in query:
        return None
    match = TICKET_KEYWORD_PATTERN.search(query)
    if match is None:
        return None
    keyword = re.sub(r"(?:的)?工单$", "", match.group("keyword")).strip()
    return keyword if len(keyword) >= 2 else None


def ticket_keyword_field_from_query(query: str) -> str | None:
    """显式「标题/描述/问题」前缀决定匹配字段；「问题」映射到描述。"""
    if "工单" not in query:
        return None
    match = TICKET_KEYWORD_PATTERN.search(query)
    if match is None:
        return None
    return "title" if match.group("field") == "标题" else "description"


#: 资产状态的显式词；只在已判定为资产查询时使用，避免「电脑坏了」被误当成资产查询。
ASSET_STATUS_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("repairing", ("维修中", "维修", "报修中", "故障", "坏了", "损坏")),
    ("offline", ("离线", "不在线", "掉线", "断网")),
    ("online", ("在线", "正常", "可用")),
)


def _mentions_unnegated(query: str, keyword: str) -> bool:
    """判断 query 是否出现未被「不/没/无/未/无法/不能」否定的关键词。

    「笔记本不正常」「电脑不可用」里的「正常」「可用」是肯定词被否定，
    不能据此推导 online，否则会把故障设备过滤成在线设备。只对 online
    这组肯定词做消歧；离线/维修状态本身已经是否定/故障词。
    """
    start = 0
    while True:
        index = query.find(keyword, start)
        if index < 0:
            return False
        prefix = query[max(0, index - 3) : index]
        if not any(
            prefix.endswith(negation)
            for negation in ("不", "没", "无", "未", "无法", "不能", "不太")
        ):
            return True
        start = index + 1


ASSET_TYPE_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("printer", ("打印机",)),
    ("monitor", ("显示器",)),
    ("laptop", ("笔记本",)),
    ("desktop", ("台式机", "台式电脑")),
    ("server", ("服务器",)),
)


def asset_type_from_query(query: str) -> str | None:
    """从「我的打印机/笔记本」等明确类型词推导 query_cmdb 的 asset_type。

    只映射明确设备名，「电脑」不映射（可能是笔记本或台式机）。类型词还必须
    出现在「我的/我名下」之后，或句子里同时有状态词：否则「我电脑连不上打印机」
    里的「打印机」只是连接对象，不是要查的设备类型（ADR-0159）。
    """
    status = asset_status_from_query(query)
    for asset_type, keywords in ASSET_TYPE_FILTERS:
        for keyword in keywords:
            index = query.find(keyword)
            if index < 0:
                continue
            # 往前看 6 个字，覆盖「我名下的一台打印机」这类短语；
            # 但不能长到把「我电脑连不上打印机」里的「我」也算进来。
            prefix = query[max(0, index - 6) : index]
            if status is not None or "我的" in prefix or "我名下" in prefix:
                return asset_type
    return None


def asset_status_from_query(query: str) -> str | None:
    """从「离线的资产/维修中的设备」等明确状态词推导 query_cmdb 的 status。"""
    for status, keywords in ASSET_STATUS_FILTERS:
        if status == "online":
            if any(_mentions_unnegated(query, keyword) for keyword in keywords):
                return status
            continue
        if any(keyword in query for keyword in keywords):
            return status
    return None


#: 位置段：楼层（3F）或「楼层-区域」（3F-东区）；单独区域词也接受。
ASSET_LOCATION_PATTERN = re.compile(r"(?<![0-9A-Za-z])\d{1,3}[Ff](?:-[\u4e00-\u9fffA-Za-z]{1,20})?")
ASSET_AREA_PATTERN = re.compile(r"(东区|西区|南区|北区)")


def asset_location_from_query(query: str) -> str | None:
    """从「3F 的资产 / 3F-东区 的电脑 / 东区的设备」推导 query_cmdb 的 location。

    只接受楼层或区域 token，避免把「我的位置」这类元信息当成资产位置。
    """
    match = ASSET_LOCATION_PATTERN.search(query)
    if match is not None:
        return match.group(0)
    area = ASSET_AREA_PATTERN.search(query)
    return area.group(1) if area is not None else None


#: IP 地址；必须带资产语境才当过滤，避免把故障描述里的地址当查询。
ASSET_IP_PATTERN = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
ASSET_IP_CONTEXT = ("资产", "设备", "电脑", "笔记本", "台式机", "显示器", "打印机", "服务器")


ASSET_LIMIT_PATTERN = re.compile(
    r"(?:最近|前|查看|查)\s*的?\s*(\d{1,2})\s*(?:台|个)\s*(?:资产|设备|电脑|打印机|显示器|笔记本|服务器)"
)
ASSET_LIMIT_ALL_PATTERN = re.compile(
    r"(?:全部|所有)\s*(?:的)?\s*(?:资产|设备|电脑|打印机|显示器|笔记本|服务器)"
)


def asset_limit_from_query(query: str, *, default: int = 20) -> int:
    """从「查看 3 台资产」这类问句里取列表条数，夹到 1–50。"""
    if ASSET_LIMIT_ALL_PATTERN.search(query) is not None:
        return 50
    match = ASSET_LIMIT_PATTERN.search(query)
    if match is None:
        return default
    return min(50, max(1, int(match.group(1))))


def asset_ip_from_query(query: str) -> str | None:
    """从「IP 10.20.31.44 的资产」推导 query_cmdb 的 ip 精确过滤。"""
    if not any(word in query for word in ASSET_IP_CONTEXT):
        return None
    match = ASSET_IP_PATTERN.search(query)
    return match.group(0) if match is not None else None


ASSET_MODEL_PATTERN = re.compile(
    r"(?:型号|机型)\s*(?:是|为|：|:)?\s*([A-Za-z0-9][A-Za-z0-9 ._+/-]{0,40})"
)


def asset_model_from_query(query: str) -> str | None:
    """从「型号是 ThinkPad 的资产」提取型号片段；只认显式「型号/机型」说法。"""
    if not any(
        word in query for word in ("资产", "设备", "电脑", "笔记本", "打印机", "显示器", "服务器")
    ):
        return None
    match = ASSET_MODEL_PATTERN.search(query)
    if match is None:
        return None
    model = match.group(1).strip().rstrip("的")
    return model if len(model) >= 1 else None


#: 资产保修状态词；「未过保」必须先于「过保」匹配。
ASSET_WARRANTY_FILTERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("active", ("未过保", "在保", "保修中")),
    ("expired", ("已过保", "过保", "保修过期", "保修到期")),
)


def asset_warranty_from_query(query: str) -> str | None:
    """从「过保/在保」等词推导 query_cmdb 的 warranty 过滤。"""
    for warranty, keywords in ASSET_WARRANTY_FILTERS:
        if any(keyword in query for keyword in keywords):
            return warranty
    return None


#: 即使句子里有状态问法，这些明确动作仍按开单处理（R10：写操作必须明确表达）。
EXPLICIT_CREATE_MARKERS = (
    "开单",
    "帮我申请",
    "提交申请",
    "申请开通",
    "帮我报修",
    "要报修",
    "需要报修",
    "想报修",
)

#: 「开一张报修工单」「开个工单」这类没有「开单」二字的明确动作。
#: 不写成 `开` + 任意字 + `工单`，避免把「我开的工单」当成新写操作。
CREATE_TICKET_PATTERN = re.compile(
    r"(?:开|创建|新建|提|提交)(?:一张|一个|个)?(?:报修|故障|IT|网络|硬件|软件|账号)?工单"
)

#: 过去时的「开单」是在问已经开好的单，不是新的写操作。
PAST_TENSE_CREATE_MARKERS = ("开单了", "开过单", "开单后", "已经开单", "刚开单")

#: 过去时 + 这些词 = 查处理进度，而不是又要开一张单。
STATUS_QUESTION_HINTS = ("进度", "状态", "到哪", "怎么查", "了吗")

#: 需要先查资产的关键词。`连不上` 这类泛化词不在此列：
#: VPN/网络问题查资产没有意义，由 RAG 回答。
ASSET_KEYWORDS = (
    "打印机",
    "电脑",
    "笔记本",
    "台式机",
    "显示器",
    "键盘",
    "鼠标",
    "平板",
    "设备",
    "资产",
    "蓝屏",
    "离线",
)

#: 政策/流程类问法：句子里出现设备名也可能是在问知识（"公司电脑保修几年"），
#: 不能路由到资产查询。写操作关键词优先级更高，先判断。
POLICY_MARKERS = (
    "政策",
    "流程",
    "规定",
    "新员工",
    "需要审批",
    "怎么申请",
    "怎么开通",
    "在哪",
)

#: 「保修」本身既可能是政策问题，也可能是查我这台设备的保修状态；
#: 出现个人指代或故障症状时按资产处理（多跳用例需要 query_cmdb）。
PERSONAL_OR_PROBLEM_MARKERS = (
    "我的",
    "我这",
    "本人",
    "坏",
    "不耐用",
    "闪",
    "卡",
    "蓝屏",
    "进水",
    "开不了机",
    "没声音",
    "失灵",
    "鼓包",
    "脱机",
    "没墨",
    "漏粉",
    "装不上",
    "连不上",
    "断",
)

#: 分类规则，命中顺序即优先级（docs/04 §3 classify 的规则部分）。
#: software 放在 account 前：「软件安装权限」主领域是软件，不是账号。
INCIDENT_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "hardware",
        ("打印机", "电脑", "笔记本", "台式机", "显示器", "键盘", "鼠标", "蓝屏", "开机"),
    ),
    (
        "network",
        ("vpn", "VPN", "断网", "网络", "wifi", "WiFi", "无线", "dns", "代理", "上网"),
    ),
    ("software", ("软件", "安装", "office", "Office", "驱动", "崩溃", "闪退")),
    ("account", ("密码", "账号", "登录", "权限", "认证")),
)

#: 模糊输入至少这么长才值得花一次模型调用；"你好" 之类直接按规则走
MODEL_FALLBACK_MIN_CHARS = 6


def classify_incident(query: str) -> str:
    lowered = query.lower()
    for incident, keywords in INCIDENT_RULES:
        if any(keyword.lower() in lowered for keyword in keywords):
            return incident
    return "other"


def wants_write(query: str) -> bool:
    return any(keyword in query for keyword in WRITE_KEYWORDS)


def wants_asset(query: str, incident: str) -> bool:
    return incident == "hardware" or any(keyword in query for keyword in ASSET_KEYWORDS)


#: 工单号：create_ticket 生成 `TCK-` + 8 位十六进制。用户追问具体一张单时，
#: 句子里未必有「我的工单」之类的词，靠单号本身也足以判成查单（ADR-0038）。
TICKET_ID_PATTERN = re.compile(r"\b[Tt][Cc][Kk]-[0-9A-Fa-f]{8}\b")


def ticket_id_from_query(query: str) -> str | None:
    match = TICKET_ID_PATTERN.search(query)
    return match.group(0).upper() if match is not None else None


#: 资产号形如 PC-20481；只取字母前缀 + 纯数字，避免把工单号 TCK-1A2B3C4D 当成资产。
ASSET_ID_PATTERN = re.compile(r"\b(?![Tt][Cc][Kk]-)[A-Za-z]{2,4}-\d{3,}\b")


def ticket_asset_id_from_query(query: str) -> str | None:
    match = ASSET_ID_PATTERN.search(query)
    return match.group(0).upper() if match is not None else None


def wants_ticket_status(query: str) -> bool:
    """问的是「我已有的工单处理到哪了」，不是要新开单。"""
    if any(keyword in query for keyword in TICKET_STATUS_KEYWORDS):
        return True
    # 「已解决的工单」「处理中的工单」：状态词 + 工单语境才是查单意图。
    # 单个「处理中」可能出现在「如何处理中文字符」这类知识问题里，不能直接命中。
    if ticket_status_from_query(query) is not None and any(
        marker in query for marker in TICKET_STATUS_CONTEXT
    ):
        return True
    # 「我的高优先级工单」：优先级词 + 工单/单号语境才算查单；
    # 「紧急报修」没有「工单」字样，更像开单，不能在这里命中。
    if ticket_priority_from_query(query) is not None and any(
        marker in query for marker in TICKET_PRIORITY_CONTEXT
    ):
        return True
    # 「我的网络工单」「打印机工单」：分类词必须带「工单」，避免「打印机坏了」被当成查单。
    if ticket_category_from_query(query) is not None and any(
        marker in query for marker in TICKET_CATEGORY_CONTEXT
    ):
        return True
    # 「最近 3 张工单」：数量词 + 工单，也是查单。
    if ticket_keyword_from_query(query) is not None:
        return True
    if TICKET_LIMIT_PATTERN.search(query) is not None:
        return True
    if TICKET_LIMIT_ALL_PATTERN.search(query) is not None:
        return True
    # 「今天的工单」「最近 3 天的工单」：日期范围本身也要带「工单」。
    if ticket_created_range_from_query(query) is not None:
        return True
    # 「PC-20481 的工单」：资产号 + 工单语境，按资产查本人历史工单。
    if ticket_asset_id_from_query(query) is not None and any(
        marker in query for marker in TICKET_STATUS_CONTEXT
    ):
        return True
    # 带具体单号：即使没有「进度」词，也是在追问这张单（ADR-0038）。
    if ticket_id_from_query(query) is not None:
        return True
    # 「我开单了，进度怎么查」「开单了吗」：过去的动作 + 进度词，仍是查单。
    return any(marker in query for marker in PAST_TENSE_CREATE_MARKERS) and any(
        hint in query for hint in STATUS_QUESTION_HINTS
    )


def wants_explicit_create(query: str) -> bool:
    """句子里是否有「现在就要开单」的明确动作（过去时不算）。"""
    if any(past in query for past in PAST_TENSE_CREATE_MARKERS):
        return False
    if CREATE_TICKET_PATTERN.search(query) is not None:
        return True
    for marker in EXPLICIT_CREATE_MARKERS:
        if marker == "开单" and any(past in query for past in PAST_TENSE_CREATE_MARKERS):
            continue
        if marker in query:
            return True
    return False


def asks_policy(query: str) -> bool:
    """问政策/流程，而不是报修或查我这台设备的保修状态。"""
    if any(marker in query for marker in POLICY_MARKERS):
        return True
    # 只问「保修多久」但没有任何个人指代/故障症状 → 政策问题
    return "保修" in query and not any(marker in query for marker in PERSONAL_OR_PROBLEM_MARKERS)


def classify_intent(query: str, incident: str) -> str:
    # 查自己工单的问法常带「报修」二字（"我报修的打印机修好了吗"），
    # 不先排除就会被当成新的写操作。只有明确开单动作才保留写意图。
    if wants_ticket_status(query) and not wants_explicit_create(query):
        return INTENT_KNOWLEDGE
    if wants_write(query):
        return INTENT_TICKET
    # 先排除政策问法：「公司电脑保修几年」虽含设备名，但应走 RAG
    if asks_policy(query):
        return INTENT_KNOWLEDGE
    if wants_asset(query, incident):
        return INTENT_ASSET
    return INTENT_KNOWLEDGE


def needs_model(query: str) -> bool:
    """规则无法判断时才调模型：没有任何关键词命中，且输入足够长。"""
    return (
        len(query.strip()) >= MODEL_FALLBACK_MIN_CHARS
        and not wants_write(query)
        and not wants_ticket_status(query)
        and classify_incident(query) == "other"
        and not any(keyword in query for keyword in ASSET_KEYWORDS)
    )


def parse_classification(text: str) -> tuple[str, str] | None:
    """解析模型 JSON；非法输入返回 None，由调用方保留规则结果。"""
    payload = extract_json_object(text)
    if payload is None:
        return None
    intent = payload.get("intent")
    incident = payload.get("incident_type")
    if not isinstance(intent, str) or intent not in INTENTS:
        return None
    if not isinstance(incident, str) or incident not in INCIDENT_TYPES:
        return None
    # 模糊输入不允许升级为写操作（R10）
    if intent == INTENT_TICKET:
        intent = INTENT_KNOWLEDGE
    return intent, incident


async def classify_node(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    """返回 state 增量：intent / incident_type / classified_by / usage。"""
    query = state.get("query", "")
    incident = classify_incident(query)
    intent = classify_intent(query, incident)
    usage = ModelUsage()
    source = "rule"

    if deps.gateway is not None and needs_model(query):
        user = state.get("user", {})
        try:
            completion = await deps.gateway.chat(
                [
                    ChatMessage(role="system", content=load_prompt("classify")),
                    ChatMessage(role="user", content=query),
                ],
                purpose=Purpose.CLASSIFY,
                run_id=str(state.get("run_id", "")),
                step="classify",
                user_id=str(user.get("id", "")),
                spent_cents=ModelUsage.from_dict(state.get("usage")).cost_cents,
                max_tokens=120,
                json_mode=True,
                requested_model=deps.requested_model,
            )
        except BudgetExceeded:
            raise
        except (ModelUnavailable, MeteringError) as exc:
            log.warning("classify_model_fallback", run_id=state.get("run_id"), error=str(exc))
        else:
            usage = usage.add(completion)
            parsed = parse_classification(completion.text)
            if parsed is not None:
                intent, incident = parsed
                source = "llm"

    return {
        "intent": intent,
        "incident_type": incident,
        "classified_by": source,
        "usage": usage.as_dict(),
    }
