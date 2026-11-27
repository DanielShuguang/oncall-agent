"""运行态存储。

默认实现是 PostgreSQL：事件先落库、再推送（R2），`runs` 的汇总字段由事件
投影得到（docs/02 §3）。内存实现只用于测试与显式 `ONCALL_STORE_BACKEND=memory`，
**不做静默降级** —— 库挂了要让人看见，不能悄悄写内存然后重启丢数据。

`seq` 用「锁 run 行 + MAX(seq)+1」在同一事务内生成：单 run 的写入是串行的，
比时间戳排序可靠（R7）；并发量级（一个 run 一条流）不值得为每 run 建序列。
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import and_, delete, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.core.logging import get_logger
from app.models.export_audit import ExportAudit as ExportAuditRow
from app.models.run import Run
from app.models.run import RunEvent as RunEventRow
from app.models.session_hidden import HiddenSession as HiddenSessionRow
from app.models.session_pin import PinnedSession as PinnedSessionRow
from app.models.session_pin_audit import SessionPinAudit as SessionPinAuditRow
from app.models.session_restore_audit import SessionRestoreAudit as SessionRestoreAuditRow
from app.models.session_title import SessionTitle as SessionTitleRow
from app.schemas.event import EventType, RunEvent, RunStatus
from app.schemas.failure import FailureCategory, categorize

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.core.config import Settings

log = get_logger(__name__)


class RunNotFoundError(LookupError):
    """run_id 不存在。API 层翻译成 404，不要吞掉。"""


#: 单个用户最多置顶的会话数的默认值（ADR-0073/0093）。置顶是列表偏好，数量无
#: 上限时会把侧栏第一页压成一条长列表；实际值由 `ONCALL_SESSION_PIN_LIMIT` 传给
#: store，并发置顶可能短暂超过 1。
MAX_PINNED_SESSIONS = 50


class PinLimitExceeded(RuntimeError):
    """当前用户的置顶数量已达上限（ADR-0073）。API 层翻译成 409。"""

    def __init__(self, limit: int) -> None:
        super().__init__(f"pinned session limit reached: {limit}")
        self.limit = limit


@dataclass
class RunRecord:
    run_id: str
    user_id: str
    session_id: str
    input: str
    status: str = RunStatus.RUNNING.value
    intent: str | None = None
    model: str | None = None
    output: str | None = None
    step_count: int = 0
    max_steps: int = 12
    token_in: int = 0
    token_out: int = 0
    cost_cents: int = 0
    error_code: str | None = None
    failure_category: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    #: 事件已被保留策略清理的时间（ADR-0021）；有值表示回放不可用，但 run 摘要仍在
    events_pruned_at: datetime | None = None
    #: 正文（`input`/`output`）已被保留策略清空的时间（ADR-0023）；有值表示只剩摘要
    content_pruned_at: datetime | None = None
    #: 回答引用过的知识库文档 id（ADR-0022）；读回放时按当前可见性重新校验
    cited_document_ids: list[str] = field(default_factory=list)
    #: 回答引用快照（ADR-0031）；正文被保留策略清空时一并清空（ADR-0023）
    citations: list[dict[str, Any]] = field(default_factory=list)
    event_count: int = 0


@dataclass(frozen=True)
class PrunedEvents:
    """一次事件清理的结果（ADR-0021）。

    `run_ids` 是**真正**被清理的 run（dry-run 时是候选）；`deleted` 是删除的事件行数，
    dry-run 不数行数（0），避免为了预览再扫一遍事件表。
    """

    run_ids: list[str]
    deleted: int = 0


@dataclass(frozen=True)
class PrunedContents:
    """一次 run 正文清理的结果（ADR-0023）。

    `run_ids` 是**真正**被清空正文的 run（dry-run 时是候选）；清理不改事件，
    所以没有「删了多少行」的计数，运维看的是场次。
    """

    run_ids: list[str]


@dataclass(frozen=True)
class SessionRestoreAuditRecord:
    """一次已移除会话恢复的审计快照（ADR-0059）。

    `session_ids` 只含真正恢复的 id，按请求顺序；`requested_count` 是去重后的
    请求数。没有恢复任何会话的操作不落审计行。
    """

    audit_id: str
    user_id: str
    session_ids: tuple[str, ...]
    requested_count: int
    restored_count: int
    restored_at: datetime
    repinned_count: int = 0


@dataclass(frozen=True)
class SessionPinAuditRecord:
    """一次显式置顶/取消置顶的审计（ADR-0081）。

    只有状态真正变化才落一行：重复置顶/取消、隐藏导致的置顶清理都不写。
    """

    audit_id: str
    user_id: str
    session_id: str
    action: str
    created_at: datetime


@dataclass(frozen=True)
class ExportAuditRecord:
    """一次成功返回的 CSV 导出（ADR-0094）。

    `filters` 只含标量过滤条件，不含导出行内容；`row_count` 是实际写入的行数，
    `truncated` 表示列表导出命中了 5000 行上限。
    """

    audit_id: str
    user_id: str
    resource: str
    filters: dict[str, str]
    row_count: int
    truncated: bool
    content_sha256: str | None
    created_at: datetime


@dataclass(frozen=True)
class SessionPinAuditDayStats:
    """一天内的显式置顶活动（ADR-0087）；`day` 是 UTC 自然日。"""

    day: date
    pins: int
    unpins: int


@dataclass(frozen=True)
class SessionPinAuditHourStats:
    """一个 UTC 小时（0–23）内的显式置顶活动（ADR-0092）。"""

    hour: int
    pins: int
    unpins: int


@dataclass(frozen=True)
class SessionPinAuditStats:
    """窗口内的置顶/取消置顶审计汇总（ADR-0087/0092）。

    `pins`/`unpins` 是显式状态变化次数；`users`/`sessions` 是去重后的操作者与
    会话数；`daily` 只含有活动的 UTC 自然日，`hourly` 只含有活动的 UTC 小时，
    都不补零。
    """

    since: datetime
    until: datetime
    pins: int
    unpins: int
    users: int
    sessions: int
    daily: tuple[SessionPinAuditDayStats, ...]
    hourly: tuple[SessionPinAuditHourStats, ...]


@dataclass(frozen=True)
class SessionRestoreAuditDayStats:
    """一天内的恢复活动（ADR-0065）；`day` 是 UTC 自然日。"""

    day: date
    restores: int
    sessions: int
    repinned: int = 0
    unrestored: int = 0


@dataclass(frozen=True)
class SessionRestoreAuditStats:
    """窗口内的恢复审计汇总（ADR-0065/0066/0067）。

    `restores` 是操作次数（审计行数），`sessions` 是真正恢复的会话数之和；
    `users` 是去重后的操作者数，`repinned` 是恢复时实际恢复的置顶数之和，
    `unrestored` 是恢复但未置顶的会话数之和；`daily` 只含有操作的 UTC 自然日，
    不补零。
    """

    since: datetime
    until: datetime
    restores: int
    users: int
    sessions: int
    repinned: int = 0
    unrestored: int = 0
    daily: tuple[SessionRestoreAuditDayStats, ...] = ()


@dataclass(frozen=True)
class RunContentState:
    """回放读路径要的两个事实（ADR-0022 / ADR-0023），一次查询取回。

    分开查会让每秒轮询的事件补拉多一次往返；而这两件事必须**同时**看到，
    否则过期清理与权限回收会给出互相矛盾的标记。
    """

    cited_document_ids: list[str]
    content_pruned_at: datetime | None = None


@dataclass(frozen=True)
class StaleRun:
    """超过阈值没有任何事件的 running run（ADR-0017）。

    只给运维回收用；正常读写路径不依赖它。`last_event_at` 在没有事件时回退到
    `started_at`，覆盖「建完 run 还没写 run.started 就崩了」的情况。
    """

    run_id: str
    user_id: str
    started_at: datetime
    last_event_at: datetime


@dataclass(frozen=True)
class RunTurn:
    """已结束的一轮问答（ADR-0020 多轮上下文用）。

    只取用户输入与最终回答这两段投影，不读事件流：多轮上下文是「上一轮说了什么」，
    不是「上一轮调了哪些工具」。工具结果、审批载荷不进上下文，避免跨轮的旧证据混进答案。
    """

    query: str
    answer: str
    #: 这一轮回答引用过的文档（ADR-0022）；历史里要先按当前可见性过滤再喂给模型
    cited_document_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionSummary:
    """一个会话的聚合摘要（ADR-0030）。

    会话不是独立实体：它由 `runs.session_id` 投影出来，排序用最近一次 run 的
    `started_at`。标题优先取用户自定义标题（ADR-0040），否则取**最早一条非空
    input**——正文被保留策略清空后为 None，前端显示「无标题」而不是让整个会话消失。
    """

    session_id: str
    title: str | None
    run_count: int
    started_at: datetime
    updated_at: datetime
    #: 当前用户是否置顶；旧游标/旧后端缺省 False（ADR-0069）
    pinned: bool = False


@dataclass(frozen=True)
class HiddenSessionSummary:
    """从列表移除的会话（ADR-0041 / ADR-0043）。

    只给「已移除」视图用：标题口径与 `SessionSummary` 一致（自定义标题优先，
    否则最早一条非空 input），时间取移除时间而不是最近活动时间。
    """

    session_id: str
    title: str | None
    run_count: int
    hidden_at: datetime
    #: 移除时是否置顶（ADR-0108）；列表用它提示「恢复后会按容量尽力置顶」
    was_pinned: bool = False


def _matches_session_query(needle: str, *candidates: str | None) -> bool:
    """会话搜索：任一候选标题包含 `needle`（调用方已 lower）。"""
    return any(candidate is not None and needle in candidate.lower() for candidate in candidates)


@dataclass(frozen=True)
class RunPatch:
    """事件对 runs 汇总字段的投影。None 表示该字段不更新。"""

    status: str | None = None
    finished_at: datetime | None = None
    output: str | None = None
    error_code: str | None = None
    failure_category: str | None = None
    model: str | None = None
    max_steps: int | None = None
    step_count: int | None = None
    token_in: int | None = None
    token_out: int | None = None
    cost_cents: int | None = None
    #: `message.completed` 的引用快照（ADR-0022）；空列表表示「这轮没有引用」，
    #: None 表示「这次事件不改这个字段」
    cited_document_ids: list[str] | None = None
    #: 给历史会话还原角标用的完整快照（ADR-0031）；与 id 列表同一次事件写入
    citations: list[dict[str, Any]] | None = None


_TERMINAL_STATUSES = {
    RunStatus.COMPLETED.value,
    RunStatus.FAILED.value,
    RunStatus.INTERRUPTED.value,
}


def build_run_patch(event_type: EventType, payload: dict[str, Any], at: datetime) -> RunPatch:
    """把事件翻译成 runs 的字段补丁。

    只做「事件 → 当前态」的机械投影，不判断业务对错；审批超时等语义由
    发事件的 runtime 决定（W3）。
    """
    if event_type is EventType.RUN_STARTED:
        model = payload.get("model")
        return RunPatch(
            status=RunStatus.RUNNING.value,
            model=model if isinstance(model, str) else None,
            max_steps=_int_or_none(payload.get("max_steps")),
        )

    if event_type is EventType.APPROVAL_REQUIRED:
        return RunPatch(status=RunStatus.AWAITING_APPROVAL.value)

    if event_type is EventType.APPROVAL_RESOLVED:
        decision = payload.get("status")
        if decision == "approved":
            return RunPatch(status=RunStatus.RUNNING.value)
        if decision == "expired":
            return RunPatch(
                status=RunStatus.FAILED.value,
                finished_at=at,
                error_code="APPROVAL_TIMEOUT",
                failure_category=FailureCategory.APPROVAL.value,
            )
        return RunPatch(
            status=RunStatus.FAILED.value,
            finished_at=at,
            error_code="APPROVAL_REJECTED",
            failure_category=FailureCategory.APPROVAL.value,
        )

    if event_type is EventType.MESSAGE_COMPLETED:
        text = payload.get("text")
        return RunPatch(
            output=text if isinstance(text, str) else None,
            cited_document_ids=_cited_document_ids(payload.get("citations")),
            citations=_citation_snapshot(payload.get("citations")),
        )

    if event_type is EventType.RUN_COMPLETED:
        return RunPatch(
            status=RunStatus.COMPLETED.value,
            finished_at=at,
            step_count=_int_or_none(payload.get("steps")),
            token_in=_int_or_none(payload.get("token_in")),
            token_out=_int_or_none(payload.get("token_out")),
            cost_cents=_int_or_none(payload.get("cost_cents")),
        )

    if event_type is EventType.RUN_FAILED:
        code = payload.get("error_code")
        error_code = code if isinstance(code, str) else "UNKNOWN"
        category = payload.get("category")
        if not isinstance(category, str):
            category = categorize(error_code).value
        else:
            try:
                category = FailureCategory(category).value
            except ValueError:
                category = categorize(error_code).value
        return RunPatch(
            status=RunStatus.FAILED.value,
            finished_at=at,
            error_code=error_code,
            failure_category=category,
        )

    return RunPatch()


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


#: 引用快照上限：一次回答的引用本来就来自 top_k；这里只防脏 payload 把 JSONB 撑大
MAX_CITED_DOCUMENTS = 50
#: 快照里的文本字段上限：title/heading 只用于角标与预览标题，snippet 只用于兜底展示；
#: 事件表里的 JSON 不能假设一定来自 runtime，超长字符串同样要截断
MAX_CITATION_TITLE = 200
MAX_CITATION_SNIPPET = 500


def _cited_document_ids(raw: Any) -> list[str] | None:
    """从 `message.completed.citations` 里抽文档 id（ADR-0022）。

    不是数组就返回 None（这次事件不改字段）；空数组返回 `[]`（这轮明确没有引用）。
    id 只认非空字符串，去重保序并截断到上限：payload 是事件表里的 JSON，
    不能假设它一定来自 runtime。
    """
    if not isinstance(raw, list):
        return None
    ids: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        document_id = item.get("document_id")
        if not isinstance(document_id, str) or not document_id or document_id in ids:
            continue
        ids.append(document_id)
        if len(ids) >= MAX_CITED_DOCUMENTS:
            break
    return ids


def _citation_snapshot(raw: Any) -> list[dict[str, Any]] | None:
    """从 `message.completed.citations` 抽可回放的快照（ADR-0031）。

    与 `_cited_document_ids` 不同：这里要保住角标与预览所需的字段。类型不对的
    字段退回默认值而不是整条丢弃；没有 `document_id` 的条目无法预览，直接跳过；
    文本字段超长截断，防止脏 payload 把 JSONB 撑大。非数组返回 None（这次事件
    不改字段），空数组返回 `[]`（这轮明确没有引用）。
    """
    if not isinstance(raw, list):
        return None
    items: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        document_id = item.get("document_id")
        if not isinstance(document_id, str) or not document_id:
            continue
        title = item.get("title")
        heading = item.get("heading")
        snippet = item.get("snippet")
        page = item.get("page")
        citation: dict[str, Any] = {
            "chunk_id": _as_int(item.get("chunk_id")),
            "document_id": document_id,
            "ord": _as_int(item.get("ord")),
            "title": _clip_text(title, MAX_CITATION_TITLE),
            "snippet": _clip_text(snippet, MAX_CITATION_SNIPPET),
        }
        if isinstance(heading, str):
            citation["heading"] = _clip_text(heading, MAX_CITATION_TITLE)
        if isinstance(page, int) and not isinstance(page, bool):
            citation["page"] = page
        items.append(citation)
        if len(items) >= MAX_CITED_DOCUMENTS:
            break
    return items


def _clip_text(value: Any, limit: int) -> str:
    """非字符串退空串，超长按上限截断；保的是「不会把脏 payload 写进库」。"""
    return value[:limit] if isinstance(value, str) else ""


def _as_int(value: Any) -> int:
    """JSON 里的 bool 也是 int 子类；引用字段只认真正的整数。"""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _apply_patch(record: RunRecord, patch: RunPatch) -> None:
    for name in patch.__dataclass_fields__:
        value = getattr(patch, name)
        if value is not None:
            setattr(record, name, value)


class RunStore(Protocol):
    async def create(
        self,
        *,
        run_id: str,
        user_id: str,
        session_id: str,
        message: str,
        client_msg_id: str | None = None,
        model: str | None = None,
        max_steps: int = 12,
    ) -> tuple[RunRecord, bool]:
        """创建 run；`client_msg_id` 命中时返回已存在的 run 且 created=False。"""
        ...

    async def get(self, run_id: str) -> RunRecord | None: ...

    async def find_by_client_msg_id(self, user_id: str, client_msg_id: str) -> RunRecord | None:
        """幂等命中查询；限流拒绝前用它判断是否只是重放已有 run。"""
        ...

    async def status(self, run_id: str) -> str | None: ...

    async def owner(self, run_id: str) -> str | None:
        """run 的 user_id；不存在返回 None。路由层做归属校验用，不要为此跑 COUNT。"""
        ...

    async def content_state(self, run_id: str) -> RunContentState | None:
        """回放要用的内容状态（引用快照 + 是否已过保留期）；run 不存在返回 None。

        回放与详情在读取时要用引用快照按**当前**可见性重新校验（ADR-0022），
        并区分正文是否已被保留策略清空（ADR-0023）。不复用 `get()`：那个会
        顺便 COUNT 事件，而被每秒轮询的事件补拉不该付这个代价。
        """
        ...

    async def append(
        self, run_id: str, event_type: EventType, payload: dict[str, Any] | None = None
    ) -> RunEvent:
        """追加事件并更新 runs 汇总字段，同一事务内完成。"""
        ...

    async def events_after(
        self, run_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[RunEvent]: ...

    async def events_for_runs(
        self, run_ids: Sequence[str], *, limit_per_run: int = 500
    ) -> dict[str, list[RunEvent]]:
        """一次取多个 run 的前 N 条事件（ADR-0036 会话历史批量回放）。

        返回按 `run_id` 分组、组内按 `seq` 升序；只包含入参里存在的 run。
        没有这个方法时，打开 20 轮会话要发 20 次事件查询。
        """
        ...

    async def set_status(
        self, run_id: str, status: str, *, error_code: str | None = None
    ) -> None: ...

    async def list_stale_runs(self, *, older_than: datetime, limit: int = 100) -> list[StaleRun]:
        """`running` 且最后一条事件（没有事件时用 `started_at`）早于 `older_than`。"""
        ...

    async def fail_stale_run(
        self, run_id: str, *, older_than: datetime, payload: dict[str, Any]
    ) -> bool:
        """原子地把「仍然 running 且确实过期」的 run 追加 `run.failed`。

        返回是否真的写入。状态检查、过期检查与事件写入在同一事务里完成，
        多副本同时回收也只会有一次成功；刚有新事件或已进入终态的 run 不会被误杀。
        """
        ...

    async def list_runs(
        self,
        *,
        user_id: str,
        limit: int = 20,
        before_started_at: datetime | None = None,
        before_run_id: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
    ) -> list[RunRecord]:
        """按 started_at 倒序；`(before_started_at, before_run_id)` 是上一页游标。"""
        ...

    async def list_sessions(
        self,
        *,
        user_id: str,
        limit: int = 20,
        before_updated_at: datetime | None = None,
        before_session_id: str | None = None,
        before_pinned: bool | None = None,
        query: str | None = None,
    ) -> list[SessionSummary]:
        """按 `session_id` 聚合该用户最近的会话，置顶优先、组内按最近 run 倒序。

        会话没有独立表：标题取最早一条非空 `input`，计数与时间来自 runs 投影。
        没有 run 的会话不存在，因此不需要清理任务。`(before_pinned,
        before_updated_at, before_session_id)` 是上一页游标（ADR-0069）；置顶
        会话排在前面，置顶组内仍按最近活动倒序。旧游标没有 pinned 位时按
        False（升级前只可能是非置顶段）。新 run 会把会话移到更前，翻页途中
        可能重复或跳过一页，刷新列表即重置。

        `query` 只按投影标题做大小写不敏感的子串匹配（ADR-0039）：不搜回答正文、
        不搜被保留策略清空的历史；标题来自首条非空问题，不是最后一轮。
        自定义标题（ADR-0040）覆盖展示标题，搜索同时匹配自定义标题与首条问题。
        """
        ...

    async def rename_session(self, *, user_id: str, session_id: str, title: str | None) -> bool:
        """设置或清除会话的自定义标题（ADR-0040）。

        `title=None` 表示恢复默认（首条非空问题）。返回 False 表示这个用户没有
        该会话（没有任何 run）——调用方翻成 404，不泄露别人的会话是否存在。
        """
        ...

    async def hide_session(self, *, user_id: str, session_id: str) -> bool:
        """把这个会话从该用户的会话列表中移除（ADR-0041，软移除）。

        只写一行 `hidden_sessions`；`runs`、事件、审批与标题行都保留，保留清理
        仍按时间执行。返回 False 表示这个用户没有该会话（没有任何 run），
        调用方翻成 404。重复移除是幂等的，仍返回 True。隐藏时同事务删除
        该用户的置顶行（ADR-0069），并记录当时是否置顶；恢复时按容量尽力
        恢复（ADR-0108），容量不足则恢复为未置顶。
        """
        ...

    async def hide_sessions(self, *, user_id: str, session_ids: Sequence[str]) -> set[str]:
        """批量把会话从该用户的列表移除（ADR-0072）。

        部分成功：不存在或属于别人的 id 不返回；已移除的 id 仍返回（幂等，
        不改变第一次的 hidden_at）。返回的是该用户名下、当前确实处于「已移除」
        状态的 session_id。隐藏时同事务删除该用户的置顶行（ADR-0069）。
        `session_ids` 由 API 去重并限制长度。
        """
        ...

    @property
    def pin_limit(self) -> int:
        """当前 store 的单用户置顶上限（ADR-0093），列表接口原样返回。"""
        ...

    async def pin_session(self, *, user_id: str, session_id: str) -> bool:
        """把会话置顶（ADR-0069/0073）。重复置顶幂等。

        返回 False 表示这个用户没有该会话或它已被隐藏——调用方翻成 404，
        不泄露存在性。置顶不影响其他用户。达到 ``pin_limit`` 时抛
        ``PinLimitExceeded``，由调用方翻成 409。
        """
        ...

    async def unpin_session(self, *, user_id: str, session_id: str) -> bool:
        """取消会话置顶（ADR-0069）。重复取消幂等。

        返回 False 表示这个用户没有该会话或它已被隐藏。
        """
        ...

    async def count_pinned_sessions(self, *, user_id: str) -> int:
        """返回当前用户置顶会话数（ADR-0074），用于前端提前禁用置顶按钮。"""
        ...

    async def list_session_pin_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[SessionPinAuditRecord]:
        """按 `(created_at, id)` 倒序列出显式置顶/取消置顶审计（ADR-0081/0082/0086）。

        `action` 只接受 `pin`/`unpin`。`created_after`/`created_before` 是半开时间窗
        `[created_after, created_before)`（ADR-0086）；`before` 是 keyset 游标
        `(created_at, audit_id)`，只返回严格更小的记录；保留清理见 ADR-0083。
        """
        ...

    async def count_session_pin_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> int:
        """返回与列表同过滤条件的置顶审计总数（ADR-0088）。

        不含 keyset 游标；用于列表第一页的 `total`。
        """
        ...

    async def record_export_audit(
        self,
        *,
        user_id: str,
        resource: str,
        filters: dict[str, str],
        row_count: int,
        truncated: bool = False,
        content_sha256: str | None = None,
    ) -> None:
        """记录一次成功返回的 CSV 导出（ADR-0094）。

        调用方在 CSV 已生成、准备返回时写入；写入失败要向上抛，由 API 翻成
        503，避免出现没有留痕的下载。
        """
        ...

    async def list_export_audits(
        self,
        *,
        user_id: str | None = None,
        resource: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[ExportAuditRecord]:
        """按 `(created_at, id)` 倒序列出导出审计（ADR-0094）。

        `created_after`/`created_before` 是半开窗口 `[after, before)`；`before`
        是 keyset 游标，只返回严格更小的记录。
        """
        ...

    async def count_export_audits(
        self,
        *,
        user_id: str | None = None,
        resource: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> int:
        """返回与列表同过滤条件的导出审计总数（ADR-0094）。"""
        ...

    async def prune_export_audits(
        self, *, created_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        """删除早于阈值的导出审计（ADR-0095）。

        按 `(created_at, id)` 取一批；dry-run 只返回候选数，不写库。返回实际
        删除（或预览）的条数。
        """
        ...

    async def session_pin_audit_stats(
        self,
        *,
        since: datetime,
        until: datetime,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
    ) -> SessionPinAuditStats:
        """统计 `[since, until]` 内的显式置顶/取消置顶（ADR-0087/0089/0092）。

        `since`/`until` 是闭区间；返回稀疏 `daily` 与稀疏 `hourly`，都不补零。
        可选用户/会话/动作过滤与列表同口径（ADR-0089）。
        """

    async def prune_session_pin_audits(
        self, *, created_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        """删除 `created_at` 早于阈值的置顶审计（ADR-0083），返回条数。

        与恢复审计一样，审计按自己的 365 天保留期清理；dry-run 只数候选。
        """
        ...

    async def list_hidden_sessions(
        self,
        *,
        user_id: str,
        limit: int = 50,
        before_hidden_at: datetime | None = None,
        before_session_id: str | None = None,
        query: str | None = None,
        was_pinned: bool | None = None,
    ) -> list[HiddenSessionSummary]:
        """列出该用户从列表移除的会话，按移除时间倒序（ADR-0043）。

        标题与计数仍从 runs 投影；没有 run 的残留行不返回。只用于「已移除」
        视图，普通列表与搜索始终排除这些会话（ADR-0041）。

        `(before_hidden_at, before_session_id)` 是上一页 keyset 游标（ADR-0047）。
        `query` 与主列表同口径：大小写不敏感、同时匹配自定义标题与首条问题，
        不搜回答正文。移除时间相同的会话按 `session_id` 倒序保证稳定。
        """
        ...

    async def count_hidden_sessions(
        self, *, user_id: str, query: str | None = None, was_pinned: bool | None = None
    ) -> int:
        """统计该用户当前从列表移除的会话数（ADR-0134）。

        与 `list_hidden_sessions` 同口径：没有 run 的残留行不计；`query` 仍是
        标题/首条问题的子串匹配。首屏 total 与列表不是同一快照，路由在
        `total < len(items)` 时降级为 None（与审批/审计列表一致）。
        """
        ...

    async def unhide_session(self, *, user_id: str, session_id: str) -> bool:
        """把会话恢复到该用户的列表（ADR-0043）。

        删除 `hidden_sessions` 行；返回 False 表示这个用户没有该会话或它本来
        就没有被移除——调用方翻成 404，不泄露别人的会话是否存在。
        """
        ...

    async def unhide_sessions(self, *, user_id: str, session_ids: Sequence[str]) -> set[str]:
        """批量恢复已移除的会话（ADR-0049/0055）。

        一次删除该用户名下多个 `hidden_sessions` 行，返回真正删掉的 session_id。
        不存在、属于别人、或本来就没移除的 id 不会出现在结果里：批量操作是
        部分成功语义，不因一个 id 失效让整批失败。`session_ids` 由 API 去重并
        限制长度；返回集合用于逐条结果，不保证顺序。

        有会话真正恢复时，同一事务内写一条 `session_restore_audits`（ADR-0059）：
        审计与删除必须原子，不能恢复成功而审计丢失。移除时置顶的会话按请求
        顺序恢复置顶，直到当前容量上限（ADR-0108）；容量不足的会话仍恢复，
        只是不带置顶。恢复触发的置顶不写显式置顶审计。
        """
        ...

    async def list_session_restore_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        restored_from: datetime | None = None,
        restored_to: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[SessionRestoreAuditRecord]:
        """按 `(restored_at, id)` 倒序列出审计（ADR-0059/0060/0061/0067）。

        `user_id`/`session_id` 都是可选过滤：前者按操作者，后者按「这个会话
        是否在本次批量恢复里被真正恢复」；`session_id` 命中 `session_ids` 数组
        的任一元素即可。`restored_from`/`restored_to` 是闭区间时间过滤，由 API
        把 UTC 日期范围换算后传入。`before=(restored_at, audit_id)` 是 keyset
        游标，只返回严格更早的记录。表只追加，默认保留 365 天由
        `RetentionSweeper` 清理。
        """
        ...

    async def count_session_restore_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        restored_from: datetime | None = None,
        restored_to: datetime | None = None,
    ) -> int:
        """按与列表相同的过滤条件统计恢复审计总数（ADR-0064/0067）。

        只服务管理端首屏 total；与 `list_session_restore_audits` 是两次查询，
        不是同一快照。`user_id` 走 `(user_id, restored_at)` 索引，`session_id`
        走迁移 0020 的 JSONB GIN；都不带时是全表 COUNT。
        """
        ...

    async def session_restore_audit_stats(
        self,
        *,
        since: datetime,
        until: datetime,
        user_id: str | None = None,
        session_id: str | None = None,
    ) -> SessionRestoreAuditStats:
        """窗口 `[since, until]` 内的恢复审计汇总（ADR-0065/0066/0067）。

        只统计 `restored_at` 落在窗口内的审计行；`sessions` 用
        `restored_count` 求和，而不是 JSONB 数组长度。`daily` 按 UTC 自然日
        稀疏聚合，空日不补零。窗口由调用方计算，store 不做时区转换。
        `user_id`/`session_id` 与列表同一过滤口径；都不带时是全局统计。
        """
        ...

    async def prune_session_restore_audits(
        self, *, restored_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        """删除 `restored_at` 早于阈值的恢复审计（ADR-0059），返回条数。

        dry-run 只数候选、不删除；审计行删除后不可恢复，但会话恢复本身已经完成。
        """
        ...

    async def list_runs_without_citations(self, *, limit: int = 100) -> list[RunRecord]:
        """列出仍没有引用快照、且事件与正文都还保留着的 run（ADR-0042 回填用）。

        只选 `citations == []`、`content_pruned_at is None`、`events_pruned_at is None`
        且 `output is not None` 的 run；按 `started_at, run_id` 升序，重复执行时
        优先处理更早的数据。回填是 opt-in 的运维动作，不在请求路径上。
        """
        ...

    async def set_citations(self, run_id: str, citations: list[dict[str, Any]]) -> bool:
        """仅当 run 的引用快照仍为空时写入（ADR-0042）。

        返回 False 表示 run 不存在、已经有快照（已回填/并发写入），或正文/事件
        刚被保留清理（ADR-0023）——后一种情况写回会把快照写得比正文久。
        同时把 `cited_document_ids` 合并进 run，保证 ADR-0022 的可见性回收对
        回填出来的旧数据同样生效。调用方不应把 False 当异常。
        """
        ...

    async def recent_turns(
        self,
        *,
        user_id: str,
        session_id: str,
        limit: int = 3,
        exclude_run_id: str | None = None,
    ) -> list[RunTurn]:
        """同一用户同一会话里**已经有回答**的最近 `limit` 轮，按时间正序返回。

        只认 `runs.output` 非空：拒答也是回答（"知识库里没有"本身要进上下文），
        但还没走完的 run（挂起审批 / 正在跑 / 中断）没有 output，不能当成历史，
        否则用户会看到模型"记得"一句它从未说过的话。
        """
        ...

    async def prune_events(
        self,
        *,
        finished_before: datetime,
        limit: int = 200,
        dry_run: bool = False,
    ) -> PrunedEvents:
        """清理已结束（completed/failed/interrupted）且 `finished_at` 早于阈值的 run 事件。

        以 **run 为单位整场删除**，而不是按事件时间逐条删：只删一半会让回放从中间
        开始，前端归约器会得到一个没有 run.started 的时间线。删除事件与写
        `runs.events_pruned_at` 标记在同一事务内完成，多副本同时清理也只会有一次效果。
        非终态 run 永远不清理（等待审批的 run 可能长时间没有新事件）。
        """
        ...

    async def prune_contents(
        self,
        *,
        finished_before: datetime,
        limit: int = 200,
        dry_run: bool = False,
    ) -> PrunedContents:
        """清空已结束（completed/failed/interrupted）且早于阈值的 run 的正文（ADR-0023）。

        只清 `input`（置空串）与 `output`（置 NULL），并写 `content_pruned_at`；
        状态、计量、失败归因与引用快照都保留——运行列表、成本口径和失败率靠它们。
        事件不动：保留天数要求正文不短于事件（`ONCALL_RUN_CONTENT_RETENTION_DAYS
        >= ONCALL_EVENT_RETENTION_DAYS`），所以走到这里时回放早已不可用。
        非终态 run 永远不清（等待审批的 run 可能长时间没有新事件）。
        """
        ...


class InMemoryRunStore:
    """测试与 demo 用。事件只在进程内，重启即丢。"""

    def __init__(self, *, pin_limit: int = MAX_PINNED_SESSIONS) -> None:
        self.pin_limit = pin_limit
        self._runs: dict[str, RunRecord] = {}
        self._events: dict[str, list[RunEvent]] = {}
        self._client_index: dict[tuple[str, str], str] = {}
        #: 用户改过的显示标题；没有行时回落到首条非空 input（ADR-0040）
        self._session_titles: dict[tuple[str, str], str] = {}
        #: 用户从列表移除的会话（ADR-0041）；run/事件仍保留
        #: 从列表移除的会话 → 移除时间（ADR-0041/0043）；行仍在 runs 里
        self._hidden_sessions: dict[tuple[str, str], datetime] = {}
        #: 隐藏时曾置顶的会话（ADR-0108）；恢复时尽力恢复
        self._hidden_session_pins: set[tuple[str, str]] = set()
        #: 用户置顶的会话（ADR-0069）；隐藏会话时同步删除
        self._pinned_sessions: set[tuple[str, str]] = set()
        #: 恢复审计，按发生顺序追加（ADR-0059）；列表时反向读出
        self._session_restore_audits: list[SessionRestoreAuditRecord] = []
        #: 置顶/取消置顶审计（ADR-0081）；只记显式状态变化
        self._session_pin_audits: list[SessionPinAuditRecord] = []
        #: CSV 导出审计（ADR-0094）；成功生成响应时追加
        self._export_audits: list[ExportAuditRecord] = []
        self._lock = asyncio.Lock()
        self._started_at: datetime | None = None

    def _next_started_at(self) -> datetime:
        """单调递增的创建时间。

        Windows 的 `datetime.now()` 分辨率约 1ms：连续创建的两个 run 会拿到相同时间，
        而排序/分页的次序化依赖 `started_at`（R7 的时间口径）。内存实现里补一个微秒，
        让「先创建的排在前面」成为确定行为，而不是靠 uuid 随机序当第二排序键。
        """
        now = datetime.now(UTC)
        if self._started_at is not None and now <= self._started_at:
            now = self._started_at + timedelta(microseconds=1)
        self._started_at = now
        return now

    async def create(
        self,
        *,
        run_id: str,
        user_id: str,
        session_id: str,
        message: str,
        client_msg_id: str | None = None,
        model: str | None = None,
        max_steps: int = 12,
    ) -> tuple[RunRecord, bool]:
        rid = str(uuid.UUID(run_id))
        client_msg_id = client_msg_id or None
        key = (user_id, client_msg_id) if client_msg_id else None
        async with self._lock:
            if key is not None and key in self._client_index:
                existing = self._client_index[key]
                return self._runs[existing], False
            record = RunRecord(
                run_id=rid,
                user_id=user_id,
                session_id=session_id,
                input=message,
                model=model,
                max_steps=max_steps,
                started_at=self._next_started_at(),
            )
            self._runs[rid] = record
            self._events[rid] = []
            if key is not None:
                self._client_index[key] = rid
            return record, True

    async def get(self, run_id: str) -> RunRecord | None:
        try:
            rid = str(uuid.UUID(run_id))
        except ValueError:
            return None
        record = self._runs.get(rid)
        if record is not None:
            record.event_count = len(self._events[rid])
        return record

    async def find_by_client_msg_id(self, user_id: str, client_msg_id: str) -> RunRecord | None:
        rid = self._client_index.get((user_id, client_msg_id))
        if rid is None:
            return None
        record = self._runs.get(rid)
        if record is not None:
            record.event_count = len(self._events[rid])
        return record

    async def status(self, run_id: str) -> str | None:
        try:
            rid = str(uuid.UUID(run_id))
        except ValueError:
            return None
        record = self._runs.get(rid)
        return record.status if record is not None else None

    async def owner(self, run_id: str) -> str | None:
        try:
            rid = str(uuid.UUID(run_id))
        except ValueError:
            return None
        record = self._runs.get(rid)
        return record.user_id if record is not None else None

    async def content_state(self, run_id: str) -> RunContentState | None:
        try:
            rid = str(uuid.UUID(run_id))
        except ValueError:
            return None
        record = self._runs.get(rid)
        if record is None:
            return None
        return RunContentState(
            cited_document_ids=list(record.cited_document_ids),
            content_pruned_at=record.content_pruned_at,
        )

    async def append(
        self, run_id: str, event_type: EventType, payload: dict[str, Any] | None = None
    ) -> RunEvent:
        rid = str(uuid.UUID(run_id))
        async with self._lock:
            return self._append_locked(rid, event_type, payload)

    def _append_locked(
        self, rid: str, event_type: EventType, payload: dict[str, Any] | None = None
    ) -> RunEvent:
        record = self._runs.get(rid)
        if record is None:
            raise RunNotFoundError(rid)
        now = datetime.now(UTC)
        event = RunEvent(
            seq=len(self._events[rid]) + 1,
            run_id=rid,
            type=event_type,
            ts=now,
            payload=payload or {},
        )
        self._events[rid].append(event)
        record.event_count = len(self._events[rid])
        _apply_patch(record, build_run_patch(event_type, event.payload, now))
        if event_type is EventType.STEP_COMPLETED:
            # 失败 run 也需要“跑了几步”的口径；run.completed 会覆盖为准确值
            record.step_count += 1
        return event

    def _last_activity_locked(self, rid: str) -> datetime:
        events = self._events.get(rid) or []
        return events[-1].ts if events else self._runs[rid].started_at

    async def events_after(
        self, run_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[RunEvent]:
        try:
            rid = str(uuid.UUID(run_id))
        except ValueError:
            return []
        return [e for e in self._events.get(rid, []) if e.seq > after_seq][:limit]

    async def events_for_runs(
        self, run_ids: Sequence[str], *, limit_per_run: int = 500
    ) -> dict[str, list[RunEvent]]:
        grouped: dict[str, list[RunEvent]] = {}
        for run_id in run_ids:
            try:
                rid = str(uuid.UUID(run_id))
            except ValueError:
                continue
            events = self._events.get(rid)
            if events:
                grouped[run_id] = events[:limit_per_run]
        return grouped

    async def set_status(self, run_id: str, status: str, *, error_code: str | None = None) -> None:
        rid = str(uuid.UUID(run_id))
        async with self._lock:
            record = self._runs.get(rid)
            if record is None:
                raise RunNotFoundError(run_id)
            # 终态是事件流的结果，不能被断连收尾覆盖（run.completed 后断开很常见）
            if record.status in _TERMINAL_STATUSES:
                return
            record.status = status
            if error_code is not None:
                record.error_code = error_code
                record.failure_category = categorize(error_code).value
            if status in _TERMINAL_STATUSES:
                record.finished_at = datetime.now(UTC)

    async def list_stale_runs(self, *, older_than: datetime, limit: int = 100) -> list[StaleRun]:
        async with self._lock:
            items: list[StaleRun] = []
            for rid, record in self._runs.items():
                if record.status != RunStatus.RUNNING.value:
                    continue
                last = self._last_activity_locked(rid)
                if last >= older_than:
                    continue
                items.append(
                    StaleRun(
                        run_id=rid,
                        user_id=record.user_id,
                        started_at=record.started_at,
                        last_event_at=last,
                    )
                )
        items.sort(key=lambda item: item.started_at)
        return items[:limit]

    async def fail_stale_run(
        self, run_id: str, *, older_than: datetime, payload: dict[str, Any]
    ) -> bool:
        try:
            rid = str(uuid.UUID(run_id))
        except ValueError:
            return False
        async with self._lock:
            record = self._runs.get(rid)
            if record is None or record.status != RunStatus.RUNNING.value:
                return False
            if self._last_activity_locked(rid) >= older_than:
                return False
            self._append_locked(rid, EventType.RUN_FAILED, payload)
            return True

    async def list_runs(
        self,
        *,
        user_id: str,
        limit: int = 20,
        before_started_at: datetime | None = None,
        before_run_id: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
    ) -> list[RunRecord]:
        rows = [record for record in self._runs.values() if record.user_id == user_id]
        if status:
            rows = [record for record in rows if record.status == status]
        if session_id is not None:
            rows = [record for record in rows if record.session_id == session_id]
        rows.sort(key=lambda record: (record.started_at, record.run_id), reverse=True)
        if before_started_at is not None and before_run_id is not None:
            rows = [
                record
                for record in rows
                if (record.started_at, record.run_id) < (before_started_at, before_run_id)
            ]
        return rows[:limit]

    async def list_sessions(
        self,
        *,
        user_id: str,
        limit: int = 20,
        before_updated_at: datetime | None = None,
        before_session_id: str | None = None,
        before_pinned: bool | None = None,
        query: str | None = None,
    ) -> list[SessionSummary]:
        grouped: dict[str, list[RunRecord]] = {}
        for record in self._runs.values():
            if (
                record.user_id == user_id
                and (user_id, record.session_id) not in self._hidden_sessions
            ):
                grouped.setdefault(record.session_id, []).append(record)

        summaries: list[SessionSummary] = []
        #: 首条非空 input 的原文；搜索同时匹配它和自定义标题（ADR-0040）
        generated: dict[str, str | None] = {}
        for session_id, records in grouped.items():
            records.sort(key=lambda record: (record.started_at, record.run_id))
            first_input = next((record.input for record in records if record.input.strip()), None)
            generated[session_id] = first_input
            custom = self._session_titles.get((user_id, session_id))
            summaries.append(
                SessionSummary(
                    session_id=session_id,
                    title=custom if custom is not None else first_input,
                    run_count=len(records),
                    started_at=records[0].started_at,
                    updated_at=records[-1].started_at,
                    pinned=(user_id, session_id) in self._pinned_sessions,
                )
            )
        if query:
            needle = query.lower()
            summaries = [
                item
                for item in summaries
                if _matches_session_query(needle, item.title, generated.get(item.session_id))
            ]
        summaries.sort(
            key=lambda item: (item.pinned, item.updated_at, item.session_id),
            reverse=True,
        )
        if before_updated_at is not None and before_session_id is not None:
            # 旧游标没有 p 位：升级前只可能是非置顶段（ADR-0069）
            cursor_pinned = bool(before_pinned)
            summaries = [
                item
                for item in summaries
                if (item.pinned, item.updated_at, item.session_id)
                < (cursor_pinned, before_updated_at, before_session_id)
            ]
        return summaries[:limit]

    async def rename_session(self, *, user_id: str, session_id: str, title: str | None) -> bool:
        async with self._lock:
            # 只有「这个用户确实有这个会话」才允许改；别人的会话与不存在的会话
            # 在调用方统一表现为 False → 404，不泄露存在性。
            if not any(
                record.user_id == user_id and record.session_id == session_id
                for record in self._runs.values()
            ):
                return False
            if title is None:
                self._session_titles.pop((user_id, session_id), None)
            else:
                self._session_titles[(user_id, session_id)] = title
            return True

    async def hide_session(self, *, user_id: str, session_id: str) -> bool:
        return bool(await self.hide_sessions(user_id=user_id, session_ids=[session_id]))

    async def hide_sessions(self, *, user_id: str, session_ids: Sequence[str]) -> set[str]:
        unique_ids = list(dict.fromkeys(session_ids))
        if not unique_ids:
            return set()
        async with self._lock:
            owned = {
                session_id
                for session_id in unique_ids
                if any(
                    record.user_id == user_id and record.session_id == session_id
                    for record in self._runs.values()
                )
            }
            # 重复移除保留第一次的 hidden_at，与 PG 的 on_conflict_do_nothing 一致
            hidden_at = datetime.now(UTC)
            for session_id in owned:
                self._hidden_sessions.setdefault((user_id, session_id), hidden_at)
                if (user_id, session_id) in self._pinned_sessions:
                    self._hidden_session_pins.add((user_id, session_id))
                # 隐藏会话不保留置顶（ADR-0069），但记住恢复时要恢复
                self._pinned_sessions.discard((user_id, session_id))
            return owned

    async def pin_session(self, *, user_id: str, session_id: str) -> bool:
        async with self._lock:
            if not any(
                record.user_id == user_id and record.session_id == session_id
                for record in self._runs.values()
            ):
                return False
            if (user_id, session_id) in self._hidden_sessions:
                return False
            if (user_id, session_id) in self._pinned_sessions:
                return True
            pinned = sum(1 for current_user, _ in self._pinned_sessions if current_user == user_id)
            if pinned >= self.pin_limit:
                raise PinLimitExceeded(self.pin_limit)
            self._pinned_sessions.add((user_id, session_id))
            self._session_pin_audits.append(
                SessionPinAuditRecord(
                    audit_id=str(uuid.uuid4()),
                    user_id=user_id,
                    session_id=session_id,
                    action="pin",
                    created_at=datetime.now(UTC),
                )
            )
            return True

    async def unpin_session(self, *, user_id: str, session_id: str) -> bool:
        async with self._lock:
            if not any(
                record.user_id == user_id and record.session_id == session_id
                for record in self._runs.values()
            ):
                return False
            if (user_id, session_id) in self._hidden_sessions:
                return False
            if (user_id, session_id) in self._pinned_sessions:
                self._pinned_sessions.discard((user_id, session_id))
                self._session_pin_audits.append(
                    SessionPinAuditRecord(
                        audit_id=str(uuid.uuid4()),
                        user_id=user_id,
                        session_id=session_id,
                        action="unpin",
                        created_at=datetime.now(UTC),
                    )
                )
            return True

    async def count_pinned_sessions(self, *, user_id: str) -> int:
        async with self._lock:
            return sum(1 for current_user, _ in self._pinned_sessions if current_user == user_id)

    async def list_session_pin_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[SessionPinAuditRecord]:
        async with self._lock:
            records = [
                record
                for record in self._session_pin_audits
                if (user_id is None or record.user_id == user_id)
                and (session_id is None or record.session_id == session_id)
                and (action is None or record.action == action)
                and (created_after is None or record.created_at >= created_after)
                and (created_before is None or record.created_at < created_before)
                and (before is None or (record.created_at, record.audit_id) < before)
            ]
            records.sort(key=lambda record: (record.created_at, record.audit_id), reverse=True)
            return records[:limit]

    async def count_session_pin_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> int:
        async with self._lock:
            return sum(
                1
                for record in self._session_pin_audits
                if (user_id is None or record.user_id == user_id)
                and (session_id is None or record.session_id == session_id)
                and (action is None or record.action == action)
                and (created_after is None or record.created_at >= created_after)
                and (created_before is None or record.created_at < created_before)
            )

    async def record_export_audit(
        self,
        *,
        user_id: str,
        resource: str,
        filters: dict[str, str],
        row_count: int,
        truncated: bool = False,
        content_sha256: str | None = None,
    ) -> None:
        async with self._lock:
            self._export_audits.append(
                ExportAuditRecord(
                    audit_id=str(uuid.uuid4()),
                    user_id=user_id,
                    resource=resource,
                    filters=dict(filters),
                    row_count=row_count,
                    truncated=truncated,
                    content_sha256=content_sha256,
                    created_at=datetime.now(UTC),
                )
            )

    async def list_export_audits(
        self,
        *,
        user_id: str | None = None,
        resource: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[ExportAuditRecord]:
        async with self._lock:
            records = [
                record
                for record in self._export_audits
                if (user_id is None or record.user_id == user_id)
                and (resource is None or record.resource == resource)
                and (created_after is None or record.created_at >= created_after)
                and (created_before is None or record.created_at < created_before)
                and (before is None or (record.created_at, record.audit_id) < before)
            ]
            records.sort(key=lambda record: (record.created_at, record.audit_id), reverse=True)
            return records[:limit]

    async def count_export_audits(
        self,
        *,
        user_id: str | None = None,
        resource: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> int:
        async with self._lock:
            return sum(
                1
                for record in self._export_audits
                if (user_id is None or record.user_id == user_id)
                and (resource is None or record.resource == resource)
                and (created_after is None or record.created_at >= created_after)
                and (created_before is None or record.created_at < created_before)
            )

    async def prune_export_audits(
        self, *, created_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        async with self._lock:
            candidates = sorted(
                (record for record in self._export_audits if record.created_at < created_before),
                key=lambda record: (record.created_at, record.audit_id),
            )[:limit]
            if dry_run or not candidates:
                return len(candidates)
            expired = {record.audit_id for record in candidates}
            self._export_audits = [
                record for record in self._export_audits if record.audit_id not in expired
            ]
            return len(candidates)

    async def session_pin_audit_stats(
        self,
        *,
        since: datetime,
        until: datetime,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
    ) -> SessionPinAuditStats:
        async with self._lock:
            records = [
                record
                for record in self._session_pin_audits
                if since <= record.created_at <= until
                and (user_id is None or record.user_id == user_id)
                and (session_id is None or record.session_id == session_id)
                and (action is None or record.action == action)
            ]
        per_day: dict[date, list[int]] = {}
        per_hour: dict[int, list[int]] = {}
        for record in records:
            created_at = record.created_at.astimezone(UTC)
            counts = per_day.setdefault(created_at.date(), [0, 0])
            hour_counts = per_hour.setdefault(created_at.hour, [0, 0])
            index = 0 if record.action == "pin" else 1
            counts[index] += 1
            hour_counts[index] += 1
        daily = tuple(
            SessionPinAuditDayStats(day=day, pins=counts[0], unpins=counts[1])
            for day, counts in sorted(per_day.items())
        )
        hourly = tuple(
            SessionPinAuditHourStats(hour=hour, pins=counts[0], unpins=counts[1])
            for hour, counts in sorted(per_hour.items())
        )
        return SessionPinAuditStats(
            since=since,
            until=until,
            pins=sum(day.pins for day in daily),
            unpins=sum(day.unpins for day in daily),
            users=len({record.user_id for record in records}),
            sessions=len({record.session_id for record in records}),
            daily=daily,
            hourly=hourly,
        )

    async def prune_session_pin_audits(
        self, *, created_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        async with self._lock:
            candidates = sorted(
                (
                    record
                    for record in self._session_pin_audits
                    if record.created_at < created_before
                ),
                key=lambda record: (record.created_at, record.audit_id),
            )[:limit]
            if dry_run or not candidates:
                return len(candidates)
            expired = {record.audit_id for record in candidates}
            self._session_pin_audits = [
                record for record in self._session_pin_audits if record.audit_id not in expired
            ]
            return len(candidates)

    def _hidden_session_items(
        self, user_id: str, query: str | None, was_pinned: bool | None = None
    ) -> list[HiddenSessionSummary]:
        by_session: dict[str, list[RunRecord]] = {}
        for record in self._runs.values():
            if record.user_id == user_id:
                by_session.setdefault(record.session_id, []).append(record)
        items: list[HiddenSessionSummary] = []
        #: 首条非空 input 的原文；搜索同时匹配它和自定义标题（ADR-0040/0047）
        generated: dict[str, str | None] = {}
        for (hidden_user, session_id), hidden_at in self._hidden_sessions.items():
            if hidden_user != user_id:
                continue
            records = by_session.get(session_id)
            if not records:
                continue
            records.sort(key=lambda record: (record.started_at, record.run_id))
            first_input = next((record.input for record in records if record.input.strip()), None)
            generated[session_id] = first_input
            custom = self._session_titles.get((user_id, session_id))
            items.append(
                HiddenSessionSummary(
                    session_id=session_id,
                    title=custom if custom is not None else first_input,
                    run_count=len(records),
                    hidden_at=hidden_at,
                    was_pinned=(user_id, session_id) in self._hidden_session_pins,
                )
            )
        if was_pinned is not None:
            items = [item for item in items if item.was_pinned is was_pinned]
        if query:
            needle = query.lower()
            items = [
                item
                for item in items
                if _matches_session_query(needle, item.title, generated.get(item.session_id))
            ]
        items.sort(key=lambda item: (item.hidden_at, item.session_id), reverse=True)
        return items

    async def list_hidden_sessions(
        self,
        *,
        user_id: str,
        limit: int = 50,
        before_hidden_at: datetime | None = None,
        before_session_id: str | None = None,
        query: str | None = None,
        was_pinned: bool | None = None,
    ) -> list[HiddenSessionSummary]:
        async with self._lock:
            items = self._hidden_session_items(user_id, query, was_pinned)
            if before_hidden_at is not None and before_session_id is not None:
                items = [
                    item
                    for item in items
                    if (item.hidden_at, item.session_id) < (before_hidden_at, before_session_id)
                ]
            return items[:limit]

    async def count_hidden_sessions(
        self, *, user_id: str, query: str | None = None, was_pinned: bool | None = None
    ) -> int:
        async with self._lock:
            return len(self._hidden_session_items(user_id, query, was_pinned))

    async def unhide_session(self, *, user_id: str, session_id: str) -> bool:
        return bool(await self.unhide_sessions(user_id=user_id, session_ids=[session_id]))

    async def unhide_sessions(self, *, user_id: str, session_ids: Sequence[str]) -> set[str]:
        unique_ids = list(dict.fromkeys(session_ids))
        if not unique_ids:
            return set()
        async with self._lock:
            restored: set[str] = set()
            was_pinned: set[str] = set()
            for session_id in unique_ids:
                if self._hidden_sessions.pop((user_id, session_id), None) is not None:
                    restored.add(session_id)
                    if (user_id, session_id) in self._hidden_session_pins:
                        was_pinned.add(session_id)
                        self._hidden_session_pins.discard((user_id, session_id))
            # 并发隐藏/置顶可能留下已隐藏会话的置顶行；恢复时先清掉。
            self._pinned_sessions.difference_update(
                (user_id, session_id) for session_id in restored
            )
            # 按请求顺序恢复置顶；容量不足时恢复为未置顶（ADR-0108）。
            available = self.pin_limit - sum(
                1 for current_user, _ in self._pinned_sessions if current_user == user_id
            )
            repinned_count = 0
            for session_id in unique_ids:
                if session_id in restored and session_id in was_pinned and available > 0:
                    self._pinned_sessions.add((user_id, session_id))
                    available -= 1
                    repinned_count += 1
            if restored:
                # 按请求顺序记录真正恢复的 id，和 API 逐条结果口径一致
                ordered = [session_id for session_id in unique_ids if session_id in restored]
                self._session_restore_audits.append(
                    SessionRestoreAuditRecord(
                        audit_id=str(uuid.uuid4()),
                        user_id=user_id,
                        session_ids=tuple(ordered),
                        requested_count=len(unique_ids),
                        restored_count=len(ordered),
                        repinned_count=repinned_count,
                        restored_at=datetime.now(UTC),
                    )
                )
            return restored

    async def list_session_restore_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        restored_from: datetime | None = None,
        restored_to: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[SessionRestoreAuditRecord]:
        async with self._lock:
            records = [
                record
                for record in self._session_restore_audits
                if (user_id is None or record.user_id == user_id)
                and (session_id is None or session_id in record.session_ids)
                and (restored_from is None or record.restored_at >= restored_from)
                and (restored_to is None or record.restored_at <= restored_to)
            ]
            records.sort(key=lambda record: (record.restored_at, record.audit_id), reverse=True)
            if before is not None:
                records = [
                    record for record in records if (record.restored_at, record.audit_id) < before
                ]
            return records[:limit]

    async def count_session_restore_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        restored_from: datetime | None = None,
        restored_to: datetime | None = None,
    ) -> int:
        async with self._lock:
            return sum(
                1
                for record in self._session_restore_audits
                if (user_id is None or record.user_id == user_id)
                and (session_id is None or session_id in record.session_ids)
                and (restored_from is None or record.restored_at >= restored_from)
                and (restored_to is None or record.restored_at <= restored_to)
            )

    async def session_restore_audit_stats(
        self,
        *,
        since: datetime,
        until: datetime,
        user_id: str | None = None,
        session_id: str | None = None,
    ) -> SessionRestoreAuditStats:
        async with self._lock:
            records = [
                record
                for record in self._session_restore_audits
                if since <= record.restored_at <= until
                and (user_id is None or record.user_id == user_id)
                and (session_id is None or session_id in record.session_ids)
            ]
        per_day: dict[date, list[int]] = {}
        users: set[str] = set()
        sessions = 0
        repinned = 0
        unrestored = 0
        for record in records:
            users.add(record.user_id)
            sessions += record.restored_count
            repinned += record.repinned_count
            unrestored += record.restored_count - record.repinned_count
            day = record.restored_at.astimezone(UTC).date()
            bucket = per_day.setdefault(day, [0, 0, 0, 0])
            bucket[0] += 1
            bucket[1] += record.restored_count
            bucket[2] += record.repinned_count
            bucket[3] += record.restored_count - record.repinned_count
        return SessionRestoreAuditStats(
            since=since,
            until=until,
            restores=len(records),
            users=len(users),
            sessions=sessions,
            repinned=repinned,
            unrestored=unrestored,
            daily=tuple(
                SessionRestoreAuditDayStats(
                    day=day,
                    restores=values[0],
                    sessions=values[1],
                    repinned=values[2],
                    unrestored=values[3],
                )
                for day, values in sorted(per_day.items())
            ),
        )

    async def prune_session_restore_audits(
        self, *, restored_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        async with self._lock:
            candidates = sorted(
                (
                    record
                    for record in self._session_restore_audits
                    if record.restored_at < restored_before
                ),
                key=lambda record: record.restored_at,
            )[:limit]
            if dry_run or not candidates:
                return len(candidates)
            expired = {record.audit_id for record in candidates}
            self._session_restore_audits = [
                record for record in self._session_restore_audits if record.audit_id not in expired
            ]
            return len(candidates)

    async def list_runs_without_citations(self, *, limit: int = 100) -> list[RunRecord]:
        async with self._lock:
            candidates = [
                record
                for record in self._runs.values()
                if not record.citations
                and record.content_pruned_at is None
                and record.events_pruned_at is None
                and record.output is not None
            ]
            candidates.sort(key=lambda record: (record.started_at, record.run_id))
            return candidates[:limit]

    async def set_citations(self, run_id: str, citations: list[dict[str, Any]]) -> bool:
        async with self._lock:
            record = self._runs.get(run_id)
            if (
                record is None
                or record.citations
                or record.content_pruned_at is not None
                or record.events_pruned_at is not None
                or record.output is None
            ):
                return False
            # 与 PG 条件写同口径：事件投影/保留清理刚改过的行不能覆盖
            record.citations = [dict(item) for item in citations]
            # 旧 run 可能没有 cited_document_ids；补上才能走 ADR-0022 的可见性回收
            new_ids = _cited_document_ids(citations) or []
            record.cited_document_ids = list(dict.fromkeys([*record.cited_document_ids, *new_ids]))
            return True

    async def recent_turns(
        self,
        *,
        user_id: str,
        session_id: str,
        limit: int = 3,
        exclude_run_id: str | None = None,
    ) -> list[RunTurn]:
        rows = [
            record
            for record in self._runs.values()
            if record.user_id == user_id
            and record.session_id == session_id
            and record.run_id != exclude_run_id
            and (record.output or "").strip()
        ]
        rows.sort(key=lambda record: (record.started_at, record.run_id), reverse=True)
        newest = rows[:limit]
        newest.reverse()
        return [
            RunTurn(
                query=record.input,
                answer=record.output or "",
                cited_document_ids=tuple(record.cited_document_ids),
            )
            for record in newest
        ]

    async def prune_events(
        self,
        *,
        finished_before: datetime,
        limit: int = 200,
        dry_run: bool = False,
    ) -> PrunedEvents:
        async with self._lock:
            candidates = [
                (record.finished_at, record.run_id)
                for record in self._runs.values()
                if record.status in _TERMINAL_STATUSES
                and record.events_pruned_at is None
                and record.finished_at is not None
                and record.finished_at < finished_before
            ]
            candidates.sort()
            run_ids = [run_id for _, run_id in candidates[:limit]]
            if dry_run:
                return PrunedEvents(run_ids=run_ids)

            pruned_at = datetime.now(UTC)
            deleted = 0
            for run_id in run_ids:
                deleted += len(self._events.get(run_id) or [])
                self._events[run_id] = []
                record = self._runs[run_id]
                record.events_pruned_at = pruned_at
                record.event_count = 0
            return PrunedEvents(run_ids=run_ids, deleted=deleted)

    async def prune_contents(
        self,
        *,
        finished_before: datetime,
        limit: int = 200,
        dry_run: bool = False,
    ) -> PrunedContents:
        async with self._lock:
            candidates = [
                (record.finished_at, record.run_id)
                for record in self._runs.values()
                if record.status in _TERMINAL_STATUSES
                and record.content_pruned_at is None
                and record.finished_at is not None
                and record.finished_at < finished_before
                # 已经空了的 run 不再算候选（与 Postgres 实现同口径）：
                # 否则 dry-run 会一直把它们列成「待清理」
                and (record.input or record.output is not None)
            ]
            candidates.sort()
            run_ids = [run_id for _, run_id in candidates[:limit]]
            if dry_run:
                return PrunedContents(run_ids=run_ids)

            pruned_at = datetime.now(UTC)
            for run_id in run_ids:
                record = self._runs[run_id]
                record.input = ""
                record.output = None
                # 引用片段属于回答内容：正文清空时一并清掉（ADR-0031）；
                # 文档 id 留着给权限回收判定（ADR-0022）
                record.citations = []
                record.content_pruned_at = pruned_at
            return PrunedContents(run_ids=run_ids)


async def append_event_in_session(
    session: AsyncSession,
    run_id: str,
    event_type: EventType,
    payload: dict[str, Any] | None = None,
) -> RunEvent:
    """在调用方的事务里追加一条事件。

    审批决议要把 `approvals.status`、`approval.resolved` 和拒绝/超时的
    `run.failed` 写成一次提交（ADR-0016），所以事件写入必须能挂到外层事务上，
    不能像 `PostgresRunStore.append` 那样自己开事务。
    """
    rid = uuid.UUID(run_id)
    data = payload or {}
    # 行锁保证同一 run 的 seq 分配串行，避免 MAX(seq)+1 并发撞主键
    row = await session.scalar(select(Run).where(Run.id == rid).with_for_update())
    if row is None:
        raise RunNotFoundError(run_id)

    last_seq = await session.scalar(
        select(func.max(RunEventRow.seq)).where(RunEventRow.run_id == rid)
    )
    seq = int(last_seq or 0) + 1
    now = datetime.now(UTC)
    session.add(
        RunEventRow(
            run_id=rid,
            seq=seq,
            type=event_type.value,
            payload=data,
            created_at=now,
        )
    )

    patch = build_run_patch(event_type, data, now)
    for name in patch.__dataclass_fields__:
        value = getattr(patch, name)
        if value is not None:
            setattr(row, name, value)
    if event_type is EventType.STEP_COMPLETED:
        # 失败 run 也需要“跑了几步”的口径；run.completed 会覆盖为准确值
        row.step_count += 1

    await session.flush()
    return RunEvent(seq=seq, run_id=str(rid), type=event_type, ts=now, payload=data)


class PostgresRunStore:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        pin_limit: int = MAX_PINNED_SESSIONS,
    ) -> None:
        self._sessionmaker = sessionmaker
        self.pin_limit = pin_limit

    async def create(
        self,
        *,
        run_id: str,
        user_id: str,
        session_id: str,
        message: str,
        client_msg_id: str | None = None,
        model: str | None = None,
        max_steps: int = 12,
    ) -> tuple[RunRecord, bool]:
        rid = uuid.UUID(run_id)
        client_msg_id = client_msg_id or None
        if client_msg_id:
            existing = await self.find_by_client_msg_id(user_id, client_msg_id)
            if existing is not None:
                return existing, False

        row = Run(
            id=rid,
            client_msg_id=client_msg_id,
            user_id=user_id,
            session_id=session_id,
            status=RunStatus.RUNNING.value,
            input=message,
            model=model,
            max_steps=max_steps,
            started_at=datetime.now(UTC),
        )
        async with self._sessionmaker() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                # 并发重复提交：唯一约束兜底，回读先落库的那条
                await session.rollback()
                if client_msg_id:
                    existing = await self.find_by_client_msg_id(user_id, client_msg_id)
                    if existing is not None:
                        return existing, False
                raise
        return _record_from_row(row, event_count=0), True

    async def get(self, run_id: str) -> RunRecord | None:
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            return None
        async with self._sessionmaker() as session:
            row = await session.get(Run, rid)
            if row is None:
                return None
            count = await session.scalar(
                select(func.count()).select_from(RunEventRow).where(RunEventRow.run_id == rid)
            )
        return _record_from_row(row, event_count=int(count or 0))

    async def status(self, run_id: str) -> str | None:
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            return None
        async with self._sessionmaker() as session:
            return await session.scalar(select(Run.status).where(Run.id == rid))

    async def owner(self, run_id: str) -> str | None:
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            return None
        async with self._sessionmaker() as session:
            return await session.scalar(select(Run.user_id).where(Run.id == rid))

    async def content_state(self, run_id: str) -> RunContentState | None:
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            return None
        async with self._sessionmaker() as session:
            row = (
                await session.execute(
                    select(Run.cited_document_ids, Run.content_pruned_at).where(Run.id == rid)
                )
            ).first()
        if row is None:
            return None
        cited, pruned_at = row
        return RunContentState(
            cited_document_ids=list(cited or []),
            content_pruned_at=pruned_at,
        )

    async def append(
        self, run_id: str, event_type: EventType, payload: dict[str, Any] | None = None
    ) -> RunEvent:
        async with self._sessionmaker() as session, session.begin():
            return await append_event_in_session(session, run_id, event_type, payload)

    async def events_after(
        self, run_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[RunEvent]:
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            return []
        async with self._sessionmaker() as session:
            rows = (
                await session.scalars(
                    select(RunEventRow)
                    .where(RunEventRow.run_id == rid, RunEventRow.seq > after_seq)
                    .order_by(RunEventRow.seq)
                    .limit(limit)
                )
            ).all()
        events = [_event_from_row(row) for row in rows]
        return [event for event in events if event is not None]

    async def events_for_runs(
        self, run_ids: Sequence[str], *, limit_per_run: int = 500
    ) -> dict[str, list[RunEvent]]:
        uids: list[uuid.UUID] = []
        for run_id in run_ids:
            try:
                uids.append(uuid.UUID(run_id))
            except ValueError:
                continue
        if not uids:
            return {}
        # 每个 run 只取前 N 条：用窗口函数而不是对每个 run 单独 LIMIT，
        # 否则 20 轮历史又要退化成 20 次查询（ADR-0036）。
        ranked = (
            select(
                RunEventRow.run_id,
                RunEventRow.seq,
                func.row_number()
                .over(partition_by=RunEventRow.run_id, order_by=RunEventRow.seq)
                .label("rn"),
            )
            .where(RunEventRow.run_id.in_(uids))
            .subquery()
        )
        first_n = select(ranked.c.run_id, ranked.c.seq).where(ranked.c.rn <= limit_per_run)
        async with self._sessionmaker() as session:
            rows = (
                await session.scalars(
                    select(RunEventRow)
                    .where(tuple_(RunEventRow.run_id, RunEventRow.seq).in_(first_n))
                    .order_by(RunEventRow.run_id, RunEventRow.seq)
                )
            ).all()
        grouped: dict[str, list[RunEvent]] = {}
        for row in rows:
            event = _event_from_row(row)
            if event is None:
                continue
            grouped.setdefault(str(row.run_id), []).append(event)
        return grouped

    async def set_status(self, run_id: str, status: str, *, error_code: str | None = None) -> None:
        rid = uuid.UUID(run_id)
        async with self._sessionmaker() as session, session.begin():
            row = await session.get(Run, rid, with_for_update=True)
            if row is None:
                raise RunNotFoundError(run_id)
            # 不要用断连收尾覆盖已经落库的终态
            if row.status in _TERMINAL_STATUSES:
                return
            row.status = status
            if error_code is not None:
                row.error_code = error_code
                row.failure_category = categorize(error_code).value
            if status in _TERMINAL_STATUSES:
                row.finished_at = datetime.now(UTC)

    async def list_stale_runs(self, *, older_than: datetime, limit: int = 100) -> list[StaleRun]:
        last_event = (
            select(func.max(RunEventRow.created_at))
            .where(RunEventRow.run_id == Run.id)
            .scalar_subquery()
        )
        stmt = (
            select(Run, last_event)
            .where(Run.status == RunStatus.RUNNING.value)
            .where(func.coalesce(last_event, Run.started_at) < older_than)
            .order_by(Run.started_at)
            .limit(limit)
        )
        async with self._sessionmaker() as session:
            rows = (await session.execute(stmt)).all()
        return [
            StaleRun(
                run_id=str(row.id),
                user_id=row.user_id,
                started_at=row.started_at,
                last_event_at=last or row.started_at,
            )
            for row, last in rows
        ]

    async def fail_stale_run(
        self, run_id: str, *, older_than: datetime, payload: dict[str, Any]
    ) -> bool:
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            return False
        async with self._sessionmaker() as session, session.begin():
            # 锁住 run 行后再检查：与 append 的 seq 分配同一把锁，
            # 多副本同时回收时只有第一方能迁移到 failed（ADR-0017）
            row = await session.scalar(select(Run).where(Run.id == rid).with_for_update())
            if row is None or row.status != RunStatus.RUNNING.value:
                return False
            last_event = await session.scalar(
                select(func.max(RunEventRow.created_at)).where(RunEventRow.run_id == rid)
            )
            if (last_event or row.started_at) >= older_than:
                return False
            await append_event_in_session(session, run_id, EventType.RUN_FAILED, payload)
            return True

    async def list_runs(
        self,
        *,
        user_id: str,
        limit: int = 20,
        before_started_at: datetime | None = None,
        before_run_id: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
    ) -> list[RunRecord]:
        # 列表也要带事件条数：内存实现一直有值，Postgres 之前恒为 0，
        # 两端不一致会让「清理后 event_count=0」失去参照。按 run 聚合一次即可（≤ limit 行）
        stmt = (
            select(Run, func.count(RunEventRow.seq))
            .outerjoin(RunEventRow, RunEventRow.run_id == Run.id)
            .where(Run.user_id == user_id)
        )
        if status:
            stmt = stmt.where(Run.status == status)
        if session_id is not None:
            stmt = stmt.where(Run.session_id == session_id)
        if before_started_at is not None and before_run_id:
            try:
                before_id = uuid.UUID(before_run_id)
            except ValueError:
                before_id = None
            if before_id is not None:
                stmt = stmt.where(
                    or_(
                        Run.started_at < before_started_at,
                        and_(Run.started_at == before_started_at, Run.id < before_id),
                    )
                )
        stmt = stmt.group_by(Run.id).order_by(Run.started_at.desc(), Run.id.desc()).limit(limit)
        async with self._sessionmaker() as session:
            rows = (await session.execute(stmt)).all()
        return [_record_from_row(row, event_count=int(count)) for row, count in rows]

    async def list_sessions(
        self,
        *,
        user_id: str,
        limit: int = 20,
        before_updated_at: datetime | None = None,
        before_session_id: str | None = None,
        before_pinned: bool | None = None,
        query: str | None = None,
    ) -> list[SessionSummary]:
        # 标题优先自定义标题（ADR-0040），否则取最早一条非空 input；用窗口函数
        # 按会话取第一行，避免 N+1。搜索同时匹配自定义标题与首条问题：改名后
        # 旧关键词仍然找得到，不会出现「自己刚改的名字搜不到、原来的问题也搜不到」。
        ranked = (
            select(
                Run.session_id,
                Run.input,
                func.row_number()
                .over(
                    partition_by=Run.session_id,
                    order_by=(Run.started_at.asc(), Run.id.asc()),
                )
                .label("rn"),
            )
            .where(
                Run.user_id == user_id,
                func.length(func.regexp_replace(Run.input, r"\s", "", "g")) > 0,
            )
            .subquery()
        )
        first_input = select(ranked.c.session_id, ranked.c.input).where(ranked.c.rn == 1).subquery()
        title = func.coalesce(SessionTitleRow.title, first_input.c.input).label("title")
        # 置顶是 per-user 的左连接；null 即未置顶（ADR-0069）
        pinned_expr = PinnedSessionRow.session_id.is_not(None).label("pinned")
        agg = (
            select(
                Run.session_id,
                func.min(Run.started_at).label("started_at"),
                func.max(Run.started_at).label("updated_at"),
                func.count().label("run_count"),
                title,
                pinned_expr,
            )
            .where(Run.user_id == user_id)
            .outerjoin(first_input, first_input.c.session_id == Run.session_id)
            .outerjoin(
                SessionTitleRow,
                and_(
                    SessionTitleRow.user_id == Run.user_id,
                    SessionTitleRow.session_id == Run.session_id,
                ),
            )
            .outerjoin(
                PinnedSessionRow,
                and_(
                    PinnedSessionRow.user_id == Run.user_id,
                    PinnedSessionRow.session_id == Run.session_id,
                ),
            )
            # 软移除（ADR-0041）：不算 run 数、不参与排序，也不出现在搜索结果里
            .where(
                ~select(HiddenSessionRow.session_id)
                .where(
                    HiddenSessionRow.user_id == user_id,
                    HiddenSessionRow.session_id == Run.session_id,
                )
                .exists()
            )
            .group_by(
                Run.session_id,
                SessionTitleRow.title,
                first_input.c.input,
                PinnedSessionRow.session_id,
            )
        )
        if query:
            # strpos 而不是 LIKE：用户输入里的 % 和 _ 不应变成通配符。
            needle = query.lower()
            agg = agg.where(
                or_(
                    func.strpos(func.lower(func.coalesce(SessionTitleRow.title, "")), needle) > 0,
                    func.strpos(func.lower(func.coalesce(first_input.c.input, "")), needle) > 0,
                )
            )
        if before_updated_at is not None and before_session_id is not None:
            # keyset 作用在聚合结果上：HAVING 比较 (pinned, max(started_at), session_id)。
            # 旧游标没有 p 位时按 False（升级前只可能是非置顶段）。
            cursor_pinned = bool(before_pinned)
            after = or_(
                func.max(Run.started_at) < before_updated_at,
                and_(
                    func.max(Run.started_at) == before_updated_at,
                    Run.session_id < before_session_id,
                ),
            )
            if cursor_pinned:
                agg = agg.having(
                    or_(
                        and_(PinnedSessionRow.session_id.is_not(None), after),
                        PinnedSessionRow.session_id.is_(None),
                    )
                )
            else:
                agg = agg.having(and_(PinnedSessionRow.session_id.is_(None), after))
        agg = agg.order_by(
            PinnedSessionRow.session_id.is_not(None).desc(),
            func.max(Run.started_at).desc(),
            Run.session_id.desc(),
        ).limit(limit)
        async with self._sessionmaker() as session:
            rows = (await session.execute(agg)).all()
        return [
            SessionSummary(
                session_id=row.session_id,
                title=row.title,
                run_count=int(row.run_count),
                started_at=row.started_at,
                updated_at=row.updated_at,
                pinned=bool(row.pinned),
            )
            for row in rows
        ]

    async def rename_session(self, *, user_id: str, session_id: str, title: str | None) -> bool:
        async with self._sessionmaker() as session:
            exists = await session.scalar(
                select(Run.id).where(Run.user_id == user_id, Run.session_id == session_id).limit(1)
            )
            if exists is None:
                return False
            if title is None:
                await session.execute(
                    delete(SessionTitleRow).where(
                        SessionTitleRow.user_id == user_id,
                        SessionTitleRow.session_id == session_id,
                    )
                )
            else:
                stmt = (
                    pg_insert(SessionTitleRow)
                    .values(
                        user_id=user_id,
                        session_id=session_id,
                        title=title,
                    )
                    .on_conflict_do_update(
                        index_elements=[SessionTitleRow.user_id, SessionTitleRow.session_id],
                        set_={"title": title, "updated_at": func.now()},
                    )
                )
                await session.execute(stmt)
            await session.commit()
        return True

    async def hide_session(self, *, user_id: str, session_id: str) -> bool:
        return bool(await self.hide_sessions(user_id=user_id, session_ids=[session_id]))

    async def hide_sessions(self, *, user_id: str, session_ids: Sequence[str]) -> set[str]:
        unique_ids = list(dict.fromkeys(session_ids))
        if not unique_ids:
            return set()
        async with self._sessionmaker() as session, session.begin():
            # ADR-0074：与 pin_session 共用同一把用户级锁，避免隐藏/置顶并发时
            # 把已隐藏会话重新插成置顶，永久占用容量且无法取消。
            await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(user_id))))
            owned_rows = await session.scalars(
                select(Run.session_id)
                .where(Run.user_id == user_id, Run.session_id.in_(unique_ids))
                .distinct()
            )
            owned = set(owned_rows.all())
            if not owned:
                return set()
            pinned = set(
                (
                    await session.scalars(
                        select(PinnedSessionRow.session_id).where(
                            PinnedSessionRow.user_id == user_id,
                            PinnedSessionRow.session_id.in_(owned),
                        )
                    )
                ).all()
            )
            await session.execute(
                pg_insert(HiddenSessionRow)
                .values(
                    [
                        {
                            "user_id": user_id,
                            "session_id": item,
                            "was_pinned": item in pinned,
                        }
                        for item in owned
                    ]
                )
                .on_conflict_do_nothing(
                    index_elements=[HiddenSessionRow.user_id, HiddenSessionRow.session_id]
                )
            )
            # 隐藏会话不保留置顶（ADR-0069），但 was_pinned 记住恢复时要恢复（ADR-0108）
            await session.execute(
                delete(PinnedSessionRow).where(
                    PinnedSessionRow.user_id == user_id,
                    PinnedSessionRow.session_id.in_(owned),
                )
            )
        return owned

    async def pin_session(self, *, user_id: str, session_id: str) -> bool:
        async with self._sessionmaker() as session:
            # ADR-0073：同一用户的置顶检查与插入必须串行，否则并发请求会同时
            # 看到 49 个置顶并都插入，突破上限。锁随事务结束自动释放；
            # 不同用户哈希碰撞只会短暂串行，不影响结果。
            await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(user_id))))
            if not await self._visible_session_exists(
                session, user_id=user_id, session_id=session_id
            ):
                return False
            existing = await session.scalar(
                select(PinnedSessionRow.session_id).where(
                    PinnedSessionRow.user_id == user_id,
                    PinnedSessionRow.session_id == session_id,
                )
            )
            if existing is not None:
                return True
            pinned = await session.scalar(
                select(func.count())
                .select_from(PinnedSessionRow)
                .where(PinnedSessionRow.user_id == user_id)
            )
            if (pinned or 0) >= self.pin_limit:
                raise PinLimitExceeded(self.pin_limit)
            await session.execute(
                pg_insert(PinnedSessionRow)
                .values(user_id=user_id, session_id=session_id)
                .on_conflict_do_nothing(
                    index_elements=[PinnedSessionRow.user_id, PinnedSessionRow.session_id]
                )
            )
            session.add(SessionPinAuditRow(user_id=user_id, session_id=session_id, action="pin"))
            await session.commit()
        return True

    async def unpin_session(self, *, user_id: str, session_id: str) -> bool:
        async with self._sessionmaker() as session:
            if not await self._visible_session_exists(
                session, user_id=user_id, session_id=session_id
            ):
                return False
            # ADR-0081：用 DELETE ... RETURNING 判断状态是否真的变化。先 SELECT
            # 再 DELETE 时两个并发取消都能看到同一行，会写出两条 unpin 审计。
            deleted = await session.scalar(
                delete(PinnedSessionRow)
                .where(
                    PinnedSessionRow.user_id == user_id,
                    PinnedSessionRow.session_id == session_id,
                )
                .returning(PinnedSessionRow.session_id)
            )
            if deleted is not None:
                session.add(
                    SessionPinAuditRow(user_id=user_id, session_id=session_id, action="unpin")
                )
            await session.commit()
        return True

    async def count_pinned_sessions(self, *, user_id: str) -> int:
        async with self._sessionmaker() as session:
            pinned = await session.scalar(
                select(func.count())
                .select_from(PinnedSessionRow)
                .where(PinnedSessionRow.user_id == user_id)
            )
        return int(pinned or 0)

    async def list_session_pin_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[SessionPinAuditRecord]:
        stmt = select(SessionPinAuditRow)
        if user_id is not None:
            stmt = stmt.where(SessionPinAuditRow.user_id == user_id)
        if session_id is not None:
            stmt = stmt.where(SessionPinAuditRow.session_id == session_id)
        if action is not None:
            stmt = stmt.where(SessionPinAuditRow.action == action)
        if created_after is not None:
            stmt = stmt.where(SessionPinAuditRow.created_at >= created_after)
        if created_before is not None:
            stmt = stmt.where(SessionPinAuditRow.created_at < created_before)
        if before is not None:
            before_at, before_id = before
            stmt = stmt.where(
                or_(
                    SessionPinAuditRow.created_at < before_at,
                    and_(
                        SessionPinAuditRow.created_at == before_at,
                        SessionPinAuditRow.id < uuid.UUID(before_id),
                    ),
                )
            )
        stmt = stmt.order_by(
            SessionPinAuditRow.created_at.desc(), SessionPinAuditRow.id.desc()
        ).limit(limit)
        async with self._sessionmaker() as session:
            rows = (await session.scalars(stmt)).all()
        return [
            SessionPinAuditRecord(
                audit_id=str(row.id),
                user_id=row.user_id,
                session_id=row.session_id,
                action=row.action,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def count_session_pin_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> int:
        stmt = select(func.count()).select_from(SessionPinAuditRow)
        if user_id is not None:
            stmt = stmt.where(SessionPinAuditRow.user_id == user_id)
        if session_id is not None:
            stmt = stmt.where(SessionPinAuditRow.session_id == session_id)
        if action is not None:
            stmt = stmt.where(SessionPinAuditRow.action == action)
        if created_after is not None:
            stmt = stmt.where(SessionPinAuditRow.created_at >= created_after)
        if created_before is not None:
            stmt = stmt.where(SessionPinAuditRow.created_at < created_before)
        async with self._sessionmaker() as session:
            total = await session.scalar(stmt)
        return int(total or 0)

    async def record_export_audit(
        self,
        *,
        user_id: str,
        resource: str,
        filters: dict[str, str],
        row_count: int,
        truncated: bool = False,
        content_sha256: str | None = None,
    ) -> None:
        async with self._sessionmaker() as session:
            session.add(
                ExportAuditRow(
                    user_id=user_id,
                    resource=resource,
                    filters=dict(filters),
                    row_count=row_count,
                    truncated=truncated,
                    content_sha256=content_sha256,
                )
            )
            await session.commit()

    async def list_export_audits(
        self,
        *,
        user_id: str | None = None,
        resource: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[ExportAuditRecord]:
        stmt = select(ExportAuditRow)
        if user_id is not None:
            stmt = stmt.where(ExportAuditRow.user_id == user_id)
        if resource is not None:
            stmt = stmt.where(ExportAuditRow.resource == resource)
        if created_after is not None:
            stmt = stmt.where(ExportAuditRow.created_at >= created_after)
        if created_before is not None:
            stmt = stmt.where(ExportAuditRow.created_at < created_before)
        if before is not None:
            before_at, before_id = before
            stmt = stmt.where(
                or_(
                    ExportAuditRow.created_at < before_at,
                    and_(
                        ExportAuditRow.created_at == before_at,
                        ExportAuditRow.id < uuid.UUID(before_id),
                    ),
                )
            )
        stmt = stmt.order_by(ExportAuditRow.created_at.desc(), ExportAuditRow.id.desc()).limit(
            limit
        )
        async with self._sessionmaker() as session:
            rows = (await session.scalars(stmt)).all()
        return [
            ExportAuditRecord(
                audit_id=str(row.id),
                user_id=row.user_id,
                resource=row.resource,
                filters=dict(row.filters),
                row_count=row.row_count,
                truncated=row.truncated,
                content_sha256=row.content_sha256,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def count_export_audits(
        self,
        *,
        user_id: str | None = None,
        resource: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
    ) -> int:
        stmt = select(func.count()).select_from(ExportAuditRow)
        if user_id is not None:
            stmt = stmt.where(ExportAuditRow.user_id == user_id)
        if resource is not None:
            stmt = stmt.where(ExportAuditRow.resource == resource)
        if created_after is not None:
            stmt = stmt.where(ExportAuditRow.created_at >= created_after)
        if created_before is not None:
            stmt = stmt.where(ExportAuditRow.created_at < created_before)
        async with self._sessionmaker() as session:
            total = await session.scalar(stmt)
        return int(total or 0)

    async def prune_export_audits(
        self, *, created_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        stmt = (
            select(ExportAuditRow.id)
            .where(ExportAuditRow.created_at < created_before)
            .order_by(ExportAuditRow.created_at, ExportAuditRow.id)
            .limit(limit)
        )
        async with self._sessionmaker() as session, session.begin():
            ids = (await session.scalars(stmt)).all()
            if dry_run or not ids:
                return len(ids)
            await session.execute(delete(ExportAuditRow).where(ExportAuditRow.id.in_(ids)))
        return len(ids)

    async def session_pin_audit_stats(
        self,
        *,
        since: datetime,
        until: datetime,
        user_id: str | None = None,
        session_id: str | None = None,
        action: str | None = None,
    ) -> SessionPinAuditStats:
        window = [
            SessionPinAuditRow.created_at >= since,
            SessionPinAuditRow.created_at <= until,
        ]
        if user_id is not None:
            window.append(SessionPinAuditRow.user_id == user_id)
        if session_id is not None:
            window.append(SessionPinAuditRow.session_id == session_id)
        if action is not None:
            window.append(SessionPinAuditRow.action == action)
        day_column = func.date(func.timezone("UTC", SessionPinAuditRow.created_at))
        hour_column = func.extract("hour", func.timezone("UTC", SessionPinAuditRow.created_at))
        async with self._sessionmaker() as session:
            # 三条聚合必须读同一快照：默认 READ COMMITTED 下，daily 与 hourly
            # 之间若并发写入，两个方向的和会对不上汇总。只读统计用 REPEATABLE READ
            # 换取一致性，代价只是一次额外事务快照。
            await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            # pins/unpins 从 daily 行求和，保证「日趋势之和等于汇总」始终成立；
            # users/sessions 是另一条聚合，只作为窗口内去重数展示。
            summary = await session.execute(
                select(
                    func.count(func.distinct(SessionPinAuditRow.user_id)),
                    func.count(func.distinct(SessionPinAuditRow.session_id)),
                )
                .select_from(SessionPinAuditRow)
                .where(*window)
            )
            users, sessions = summary.one()
            daily_rows = await session.execute(
                select(day_column, SessionPinAuditRow.action, func.count())
                .where(*window)
                .group_by(day_column, SessionPinAuditRow.action)
                .order_by(day_column)
            )
            hourly_rows = await session.execute(
                select(hour_column, SessionPinAuditRow.action, func.count())
                .where(*window)
                .group_by(hour_column, SessionPinAuditRow.action)
                .order_by(hour_column)
            )
        per_day: dict[date, list[int]] = {}
        for day, action, count in daily_rows:
            key = day if isinstance(day, date) else date.fromisoformat(str(day))
            counts = per_day.setdefault(key, [0, 0])
            if action == "pin":
                counts[0] += int(count)
            else:
                counts[1] += int(count)
        per_hour: dict[int, list[int]] = {}
        for hour, action, count in hourly_rows:
            hour_key = int(hour)
            counts = per_hour.setdefault(hour_key, [0, 0])
            if action == "pin":
                counts[0] += int(count)
            else:
                counts[1] += int(count)
        daily = tuple(
            SessionPinAuditDayStats(day=day, pins=counts[0], unpins=counts[1])
            for day, counts in sorted(per_day.items())
        )
        hourly = tuple(
            SessionPinAuditHourStats(hour=hour, pins=counts[0], unpins=counts[1])
            for hour, counts in sorted(per_hour.items())
        )
        return SessionPinAuditStats(
            since=since,
            until=until,
            pins=sum(day.pins for day in daily),
            unpins=sum(day.unpins for day in daily),
            users=int(users or 0),
            sessions=int(sessions or 0),
            daily=daily,
            hourly=hourly,
        )

    async def prune_session_pin_audits(
        self, *, created_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        stmt = (
            select(SessionPinAuditRow.id)
            .where(SessionPinAuditRow.created_at < created_before)
            .order_by(SessionPinAuditRow.created_at, SessionPinAuditRow.id)
            .limit(limit)
        )
        async with self._sessionmaker() as session, session.begin():
            ids = (await session.scalars(stmt)).all()
            if dry_run or not ids:
                return len(ids)
            await session.execute(delete(SessionPinAuditRow).where(SessionPinAuditRow.id.in_(ids)))
        return len(ids)

    async def _visible_session_exists(
        self,
        session: AsyncSession,
        *,
        user_id: str,
        session_id: str,
    ) -> bool:
        """用户有该会话且没有被隐藏（ADR-0069 的 404 口径）。"""
        has_run = await session.scalar(
            select(Run.id)
            .where(Run.user_id == user_id, Run.session_id == session_id)
            .where(
                ~select(HiddenSessionRow.session_id)
                .where(
                    HiddenSessionRow.user_id == user_id,
                    HiddenSessionRow.session_id == Run.session_id,
                )
                .exists()
            )
            .limit(1)
        )
        return has_run is not None

    async def list_hidden_sessions(
        self,
        *,
        user_id: str,
        limit: int = 50,
        before_hidden_at: datetime | None = None,
        before_session_id: str | None = None,
        query: str | None = None,
        was_pinned: bool | None = None,
    ) -> list[HiddenSessionSummary]:
        # 标题口径与 list_sessions 一致：自定义标题优先，否则最早一条非空 input。
        # 按 hidden_at 排序而不是最近活动时间——「已移除」视图是运维/找回场景。
        ranked = (
            select(
                Run.session_id,
                Run.input,
                func.row_number()
                .over(
                    partition_by=Run.session_id,
                    order_by=(Run.started_at.asc(), Run.id.asc()),
                )
                .label("rn"),
            )
            .where(
                Run.user_id == user_id,
                func.length(func.regexp_replace(Run.input, r"\s", "", "g")) > 0,
            )
            .subquery()
        )
        first_input = select(ranked.c.session_id, ranked.c.input).where(ranked.c.rn == 1).subquery()
        title = func.coalesce(SessionTitleRow.title, first_input.c.input).label("title")
        stmt = (
            select(
                HiddenSessionRow.session_id,
                HiddenSessionRow.hidden_at,
                HiddenSessionRow.was_pinned,
                title,
                func.count(Run.id).label("run_count"),
            )
            .join(
                Run,
                and_(
                    Run.user_id == HiddenSessionRow.user_id,
                    Run.session_id == HiddenSessionRow.session_id,
                ),
            )
            .outerjoin(first_input, first_input.c.session_id == HiddenSessionRow.session_id)
            .outerjoin(
                SessionTitleRow,
                and_(
                    SessionTitleRow.user_id == HiddenSessionRow.user_id,
                    SessionTitleRow.session_id == HiddenSessionRow.session_id,
                ),
            )
            .where(HiddenSessionRow.user_id == user_id)
        )
        if was_pinned is not None:
            stmt = stmt.where(HiddenSessionRow.was_pinned == was_pinned)
        if query:
            # 与主列表同口径：strpos 保证 `%`/`_` 是字面量，同时匹配标题与首条问题
            needle = query.lower()
            stmt = stmt.where(
                or_(
                    func.strpos(func.lower(func.coalesce(SessionTitleRow.title, "")), needle) > 0,
                    func.strpos(func.lower(func.coalesce(first_input.c.input, "")), needle) > 0,
                )
            )
        if before_hidden_at is not None and before_session_id is not None:
            stmt = stmt.where(
                or_(
                    HiddenSessionRow.hidden_at < before_hidden_at,
                    and_(
                        HiddenSessionRow.hidden_at == before_hidden_at,
                        HiddenSessionRow.session_id < before_session_id,
                    ),
                )
            )
        stmt = (
            stmt.group_by(
                HiddenSessionRow.session_id,
                HiddenSessionRow.hidden_at,
                HiddenSessionRow.was_pinned,
                SessionTitleRow.title,
                first_input.c.input,
            )
            .order_by(HiddenSessionRow.hidden_at.desc(), HiddenSessionRow.session_id.desc())
            .limit(limit)
        )
        async with self._sessionmaker() as session:
            rows = (await session.execute(stmt)).all()
        return [
            HiddenSessionSummary(
                session_id=row.session_id,
                title=row.title,
                run_count=int(row.run_count),
                hidden_at=row.hidden_at,
                was_pinned=bool(row.was_pinned),
            )
            for row in rows
        ]

    async def count_hidden_sessions(
        self, *, user_id: str, query: str | None = None, was_pinned: bool | None = None
    ) -> int:
        # 与 list_hidden_sessions 同口径，但不取 run_count/游标：按 session_id 去重计数。
        ranked = (
            select(
                Run.session_id,
                Run.input,
                func.row_number()
                .over(
                    partition_by=Run.session_id,
                    order_by=(Run.started_at.asc(), Run.id.asc()),
                )
                .label("rn"),
            )
            .where(
                Run.user_id == user_id,
                func.length(func.regexp_replace(Run.input, r"\s", "", "g")) > 0,
            )
            .subquery()
        )
        first_input = select(ranked.c.session_id, ranked.c.input).where(ranked.c.rn == 1).subquery()
        stmt = (
            select(func.count(func.distinct(HiddenSessionRow.session_id)))
            .select_from(HiddenSessionRow)
            .join(
                Run,
                and_(
                    Run.user_id == HiddenSessionRow.user_id,
                    Run.session_id == HiddenSessionRow.session_id,
                ),
            )
            .outerjoin(first_input, first_input.c.session_id == HiddenSessionRow.session_id)
            .outerjoin(
                SessionTitleRow,
                and_(
                    SessionTitleRow.user_id == HiddenSessionRow.user_id,
                    SessionTitleRow.session_id == HiddenSessionRow.session_id,
                ),
            )
            .where(HiddenSessionRow.user_id == user_id)
        )
        if was_pinned is not None:
            stmt = stmt.where(HiddenSessionRow.was_pinned == was_pinned)
        if query:
            needle = query.lower()
            stmt = stmt.where(
                or_(
                    func.strpos(func.lower(func.coalesce(SessionTitleRow.title, "")), needle) > 0,
                    func.strpos(func.lower(func.coalesce(first_input.c.input, "")), needle) > 0,
                )
            )
        async with self._sessionmaker() as session:
            return int((await session.execute(stmt)).scalar_one())

    async def unhide_session(self, *, user_id: str, session_id: str) -> bool:
        return bool(await self.unhide_sessions(user_id=user_id, session_ids=[session_id]))

    async def unhide_sessions(self, *, user_id: str, session_ids: Sequence[str]) -> set[str]:
        unique_ids = list(dict.fromkeys(session_ids))
        if not unique_ids:
            return set()
        async with self._sessionmaker() as session, session.begin():
            # ADR-0108：恢复置顶与置顶容量检查必须和 pin/hide 串行。
            await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(user_id))))
            result = await session.execute(
                delete(HiddenSessionRow)
                .where(
                    HiddenSessionRow.user_id == user_id,
                    HiddenSessionRow.session_id.in_(unique_ids),
                )
                .returning(HiddenSessionRow.session_id, HiddenSessionRow.was_pinned)
            )
            rows = result.all()
            restored = {row.session_id for row in rows}
            if not restored:
                return set()
            was_pinned = {row.session_id for row in rows if row.was_pinned}
            # 并发隐藏/置顶可能留下已隐藏会话的置顶行；恢复时同事务清掉。
            await session.execute(
                delete(PinnedSessionRow).where(
                    PinnedSessionRow.user_id == user_id,
                    PinnedSessionRow.session_id.in_(restored),
                )
            )
            ordered = [session_id for session_id in unique_ids if session_id in restored]
            # 按请求顺序恢复置顶；容量不足时恢复为未置顶（ADR-0108）。
            pinned_count = await session.scalar(
                select(func.count())
                .select_from(PinnedSessionRow)
                .where(PinnedSessionRow.user_id == user_id)
            )
            available = self.pin_limit - int(pinned_count or 0)
            repin = [session_id for session_id in ordered if session_id in was_pinned][
                : max(0, available)
            ]
            if repin:
                await session.execute(
                    pg_insert(PinnedSessionRow)
                    .values([{"user_id": user_id, "session_id": item} for item in repin])
                    .on_conflict_do_nothing(
                        index_elements=[PinnedSessionRow.user_id, PinnedSessionRow.session_id]
                    )
                )
            # 删除与审计同一事务：不能恢复成功而审计丢失；插入失败会回滚删除
            session.add(
                SessionRestoreAuditRow(
                    id=uuid.uuid4(),
                    user_id=user_id,
                    session_ids=ordered,
                    requested_count=len(unique_ids),
                    restored_count=len(ordered),
                    repinned_count=len(repin),
                    restored_at=datetime.now(UTC),
                )
            )
        return restored

    async def list_session_restore_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        restored_from: datetime | None = None,
        restored_to: datetime | None = None,
        before: tuple[datetime, str] | None = None,
        limit: int = 50,
    ) -> list[SessionRestoreAuditRecord]:
        stmt = select(SessionRestoreAuditRow)
        if user_id is not None:
            stmt = stmt.where(SessionRestoreAuditRow.user_id == user_id)
        if session_id is not None:
            # JSONB `@>`：数组包含该 session_id；迁移 0020 建了 jsonb_path_ops GIN
            stmt = stmt.where(SessionRestoreAuditRow.session_ids.contains([session_id]))
        if restored_from is not None:
            stmt = stmt.where(SessionRestoreAuditRow.restored_at >= restored_from)
        if restored_to is not None:
            stmt = stmt.where(SessionRestoreAuditRow.restored_at <= restored_to)
        if before is not None:
            before_at, before_id = before
            stmt = stmt.where(
                or_(
                    SessionRestoreAuditRow.restored_at < before_at,
                    and_(
                        SessionRestoreAuditRow.restored_at == before_at,
                        SessionRestoreAuditRow.id < uuid.UUID(before_id),
                    ),
                )
            )
        stmt = stmt.order_by(
            SessionRestoreAuditRow.restored_at.desc(), SessionRestoreAuditRow.id.desc()
        ).limit(limit)
        async with self._sessionmaker() as session:
            rows = (await session.scalars(stmt)).all()
        return [
            SessionRestoreAuditRecord(
                audit_id=str(row.id),
                user_id=row.user_id,
                session_ids=tuple(row.session_ids),
                requested_count=row.requested_count,
                restored_count=row.restored_count,
                repinned_count=row.repinned_count,
                restored_at=row.restored_at,
            )
            for row in rows
        ]

    async def count_session_restore_audits(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        restored_from: datetime | None = None,
        restored_to: datetime | None = None,
    ) -> int:
        stmt = select(func.count()).select_from(SessionRestoreAuditRow)
        if user_id is not None:
            stmt = stmt.where(SessionRestoreAuditRow.user_id == user_id)
        if session_id is not None:
            stmt = stmt.where(SessionRestoreAuditRow.session_ids.contains([session_id]))
        if restored_from is not None:
            stmt = stmt.where(SessionRestoreAuditRow.restored_at >= restored_from)
        if restored_to is not None:
            stmt = stmt.where(SessionRestoreAuditRow.restored_at <= restored_to)
        async with self._sessionmaker() as session:
            return int((await session.scalar(stmt)) or 0)

    async def session_restore_audit_stats(
        self,
        *,
        since: datetime,
        until: datetime,
        user_id: str | None = None,
        session_id: str | None = None,
    ) -> SessionRestoreAuditStats:
        conditions = [
            SessionRestoreAuditRow.restored_at >= since,
            SessionRestoreAuditRow.restored_at <= until,
        ]
        if user_id is not None:
            conditions.append(SessionRestoreAuditRow.user_id == user_id)
        if session_id is not None:
            conditions.append(SessionRestoreAuditRow.session_ids.contains([session_id]))
        summary = (
            select(
                func.count(),
                func.count(func.distinct(SessionRestoreAuditRow.user_id)),
                func.coalesce(func.sum(SessionRestoreAuditRow.restored_count), 0),
                func.coalesce(func.sum(SessionRestoreAuditRow.repinned_count), 0),
                func.coalesce(
                    func.sum(
                        SessionRestoreAuditRow.restored_count
                        - SessionRestoreAuditRow.repinned_count
                    ),
                    0,
                ),
            )
            .select_from(SessionRestoreAuditRow)
            .where(*conditions)
        )
        day_column = func.date(func.timezone("UTC", SessionRestoreAuditRow.restored_at))
        daily = (
            select(
                day_column,
                func.count(),
                func.coalesce(func.sum(SessionRestoreAuditRow.restored_count), 0),
                func.coalesce(func.sum(SessionRestoreAuditRow.repinned_count), 0),
                func.coalesce(
                    func.sum(
                        SessionRestoreAuditRow.restored_count
                        - SessionRestoreAuditRow.repinned_count
                    ),
                    0,
                ),
            )
            .where(*conditions)
            .group_by(day_column)
            .order_by(day_column)
        )
        async with self._sessionmaker() as session:
            # 汇总与日趋势必须读同一快照：默认 READ COMMITTED 下，两条查询之间
            # 若有恢复审计写入，daily 的 sums 会与汇总对不上；日行新增
            # unrestored 后还会破坏 sessions = repinned + unrestored。
            await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            restores, users, sessions, repinned, unrestored = (await session.execute(summary)).one()
            rows = (await session.execute(daily)).all()
        return SessionRestoreAuditStats(
            since=since,
            until=until,
            restores=int(restores),
            users=int(users),
            sessions=int(sessions),
            repinned=int(repinned),
            unrestored=int(unrestored),
            daily=tuple(
                SessionRestoreAuditDayStats(
                    day=row[0] if isinstance(row[0], date) else date.fromisoformat(str(row[0])),
                    restores=int(row[1]),
                    sessions=int(row[2]),
                    repinned=int(row[3]),
                    unrestored=int(row[4]),
                )
                for row in rows
            ),
        )

    async def prune_session_restore_audits(
        self, *, restored_before: datetime, limit: int = 200, dry_run: bool = False
    ) -> int:
        stmt = (
            select(SessionRestoreAuditRow.id)
            .where(SessionRestoreAuditRow.restored_at < restored_before)
            .order_by(SessionRestoreAuditRow.restored_at)
            .limit(limit)
        )
        async with self._sessionmaker() as session, session.begin():
            ids = (await session.scalars(stmt)).all()
            if dry_run or not ids:
                return len(ids)
            await session.execute(
                delete(SessionRestoreAuditRow).where(SessionRestoreAuditRow.id.in_(ids))
            )
        return len(ids)

    async def list_runs_without_citations(self, *, limit: int = 100) -> list[RunRecord]:
        stmt = (
            select(Run)
            .where(
                # 回填只处理「明确没有引用」的行；JSONB 默认就是 '[]'::jsonb
                func.jsonb_array_length(Run.citations) == 0,
                Run.content_pruned_at.is_(None),
                Run.events_pruned_at.is_(None),
                Run.output.is_not(None),
            )
            .order_by(Run.started_at, Run.id)
            .limit(limit)
        )
        async with self._sessionmaker() as session:
            rows = (await session.scalars(stmt)).all()
        return [_record_from_row(row, event_count=0) for row in rows]

    async def set_citations(self, run_id: str, citations: list[dict[str, Any]]) -> bool:
        rid = uuid.UUID(run_id)
        async with self._sessionmaker() as session, session.begin():
            # 锁行再合并 cited_document_ids：避免与保留清理并发时把快照写回去
            existing = await session.scalar(
                select(Run.cited_document_ids).where(Run.id == rid).with_for_update()
            )
            if existing is None:
                return False
            new_ids = _cited_document_ids(citations) or []
            merged = list(dict.fromkeys([*existing, *new_ids]))
            updated = await session.scalar(
                update(Run)
                .where(
                    Run.id == rid,
                    func.jsonb_array_length(Run.citations) == 0,
                    Run.content_pruned_at.is_(None),
                    Run.events_pruned_at.is_(None),
                    Run.output.is_not(None),
                )
                .values(citations=citations, cited_document_ids=merged)
                .returning(Run.id)
            )
        return updated is not None

    async def recent_turns(
        self,
        *,
        user_id: str,
        session_id: str,
        limit: int = 3,
        exclude_run_id: str | None = None,
    ) -> list[RunTurn]:
        stmt = (
            select(Run.input, Run.output, Run.cited_document_ids)
            .where(
                Run.user_id == user_id,
                Run.session_id == session_id,
                Run.output.is_not(None),
            )
            # 空串/纯空白等价于没有回答（历史数据里可能有 message.completed 的空文本）。
            # 注意 btrim(output) 默认只去空格，不去换行/制表符；这里用 regexp_replace
            # 去掉所有 \s 再判长度，才和内存实现的 .strip() 同口径
            .where(
                func.length(func.regexp_replace(func.coalesce(Run.output, ""), r"\s", "", "g")) > 0
            )
            .order_by(Run.started_at.desc(), Run.id.desc())
            .limit(limit)
        )
        if exclude_run_id:
            try:
                exclude_id: uuid.UUID | None = uuid.UUID(exclude_run_id)
            except ValueError:
                # 非法 id 不可能命中任何一行，忽略即可（不能让历史读取把本轮打挂）
                exclude_id = None
            if exclude_id is not None:
                stmt = stmt.where(Run.id != exclude_id)
        async with self._sessionmaker() as session:
            rows = (await session.execute(stmt)).all()
        return [
            RunTurn(
                query=query,
                answer=answer or "",
                cited_document_ids=tuple(cited or ()),
            )
            for query, answer, cited in reversed(rows)
        ]

    async def prune_events(
        self,
        *,
        finished_before: datetime,
        limit: int = 200,
        dry_run: bool = False,
    ) -> PrunedEvents:
        stmt = (
            select(Run.id)
            .where(
                Run.status.in_(tuple(_TERMINAL_STATUSES)),
                Run.events_pruned_at.is_(None),
                Run.finished_at.is_not(None),
                Run.finished_at < finished_before,
            )
            .order_by(Run.finished_at)
            .limit(limit)
        )
        if dry_run:
            async with self._sessionmaker() as session:
                ids = (await session.scalars(stmt)).all()
            return PrunedEvents(run_ids=[str(rid) for rid in ids])

        async with self._sessionmaker() as session, session.begin():
            # SKIP LOCKED：多副本同时清理时各拿各的 run，不会互相等待；
            # 标记写入后下一轮不会再选中同一场 run（删除与标记同事务）
            ids = (await session.scalars(stmt.with_for_update(skip_locked=True))).all()
            if not ids:
                return PrunedEvents(run_ids=[])
            deleted = await session.scalar(
                select(func.count()).select_from(RunEventRow).where(RunEventRow.run_id.in_(ids))
            )
            await session.execute(delete(RunEventRow).where(RunEventRow.run_id.in_(ids)))
            await session.execute(
                update(Run).where(Run.id.in_(ids)).values(events_pruned_at=datetime.now(UTC))
            )
        return PrunedEvents(run_ids=[str(rid) for rid in ids], deleted=int(deleted or 0))

    async def prune_contents(
        self,
        *,
        finished_before: datetime,
        limit: int = 200,
        dry_run: bool = False,
    ) -> PrunedContents:
        stmt = (
            select(Run.id)
            .where(
                Run.status.in_(tuple(_TERMINAL_STATUSES)),
                Run.content_pruned_at.is_(None),
                Run.finished_at.is_not(None),
                Run.finished_at < finished_before,
                # 只选还有正文的 run：手工清过（或迁移前就是空）的 run 不该
                # 每轮都被当成候选，dry-run 也不该把它们列出来
                or_(Run.input != "", Run.output.is_not(None)),
            )
            .order_by(Run.finished_at)
            .limit(limit)
        )
        if dry_run:
            async with self._sessionmaker() as session:
                ids = (await session.scalars(stmt)).all()
            return PrunedContents(run_ids=[str(rid) for rid in ids])

        async with self._sessionmaker() as session, session.begin():
            # SKIP LOCKED：多副本各清各的批次，不互相等待；标记写入后不会再被选中
            ids = (await session.scalars(stmt.with_for_update(skip_locked=True))).all()
            if not ids:
                return PrunedContents(run_ids=[])
            # input 是 NOT NULL 列：置空串而不是 NULL，避免为了删内容改列约束
            await session.execute(
                update(Run)
                .where(Run.id.in_(ids))
                .values(
                    input="",
                    output=None,
                    citations=[],
                    content_pruned_at=datetime.now(UTC),
                )
            )
        return PrunedContents(run_ids=[str(rid) for rid in ids])

    async def find_by_client_msg_id(self, user_id: str, client_msg_id: str) -> RunRecord | None:
        async with self._sessionmaker() as session:
            row = await session.scalar(
                select(Run).where(
                    Run.user_id == user_id,
                    Run.client_msg_id == client_msg_id,
                )
            )
            if row is None:
                return None
            count = await session.scalar(
                select(func.count()).select_from(RunEventRow).where(RunEventRow.run_id == row.id)
            )
        return _record_from_row(row, event_count=int(count or 0))


def _record_from_row(row: Run, *, event_count: int) -> RunRecord:
    return RunRecord(
        run_id=str(row.id),
        user_id=row.user_id,
        session_id=row.session_id,
        input=row.input,
        status=row.status,
        intent=row.intent,
        model=row.model,
        output=row.output,
        step_count=row.step_count,
        max_steps=row.max_steps,
        token_in=row.token_in,
        token_out=row.token_out,
        cost_cents=row.cost_cents,
        error_code=row.error_code,
        failure_category=row.failure_category,
        started_at=row.started_at,
        finished_at=row.finished_at,
        events_pruned_at=row.events_pruned_at,
        content_pruned_at=row.content_pruned_at,
        cited_document_ids=list(row.cited_document_ids or []),
        citations=list(row.citations or []),
        event_count=event_count,
    )


def _event_from_row(row: RunEventRow) -> RunEvent | None:
    try:
        event_type = EventType(row.type)
    except ValueError:
        # 事件类型只增不改（R1）：旧后端读到新事件时忽略而不是 500
        log.warning(
            "unknown_event_type",
            run_id=str(row.run_id),
            seq=row.seq,
            type=row.type,
        )
        return None
    return RunEvent(
        seq=row.seq,
        run_id=str(row.run_id),
        type=event_type,
        ts=row.created_at,
        payload=row.payload or {},
    )


_store: RunStore | None = None


def build_store(settings: Settings) -> RunStore:
    backend = settings.store_backend.strip().lower()
    if backend == "memory":
        return InMemoryRunStore(pin_limit=settings.session_pin_limit)
    if backend == "postgres":
        from app.core.db import get_sessionmaker

        return PostgresRunStore(get_sessionmaker(), pin_limit=settings.session_pin_limit)
    raise ValueError(f"unknown ONCALL_STORE_BACKEND: {settings.store_backend!r}")


def get_store() -> RunStore:
    """FastAPI 依赖。测试用 `app.dependency_overrides[get_store]` 替换。"""
    global _store
    if _store is None:
        from app.core.config import get_settings

        _store = build_store(get_settings())
    return _store


def set_store(value: RunStore | None) -> None:
    """测试钩子；生产启动时不要调用。"""
    global _store
    _store = value
