"""会话管理请求/响应体（ADR-0040 / ADR-0043）。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SessionId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class SessionRenameRequest(BaseModel):
    """改会话显示标题；`null` 表示恢复默认（首条非空问题）。"""

    model_config = ConfigDict(extra="forbid")

    # 先放到 200，真正「裁掉首尾空白后 1–60」的检查在路由里做，错误信息更具体
    title: str | None = Field(default=None, max_length=200)


class HiddenSessionOut(BaseModel):
    """从列表移除的会话（ADR-0043）。"""

    session_id: str
    title: str | None
    run_count: int
    hidden_at: datetime
    #: 移除时是否置顶；恢复时按容量尽力恢复（ADR-0108）
    was_pinned: bool = False


class HiddenSessionListResponse(BaseModel):
    items: list[HiddenSessionOut]
    #: 首屏同过滤总数（ADR-0134）；后续页为 null
    total: int | None = None
    #: keyset 游标（ADR-0047）；只在当前页取满时返回，下一页为空时为 null
    next_cursor: str | None = None


class HiddenSessionBatchRequest(BaseModel):
    """批量移除或恢复会话（ADR-0049/0072）；一次最多 50 个。"""

    model_config = ConfigDict(extra="forbid")

    session_ids: list[SessionId] = Field(min_length=1, max_length=50)


class HiddenSessionHideItem(BaseModel):
    """批量移除的逐条结果（ADR-0072）；顺序与去重后的请求一致。"""

    session_id: str
    hidden: bool


class HiddenSessionHideResponse(BaseModel):
    """批量移除结果：保留计数，同时逐条说明哪些 id 真正处于已移除状态。"""

    hidden: int
    requested: int
    items: list[HiddenSessionHideItem]


class HiddenSessionRestoreRequest(HiddenSessionBatchRequest):
    """批量恢复已移除的会话（ADR-0049）；一次最多 50 个。"""


class HiddenSessionRestoreItem(BaseModel):
    """批量恢复的逐条结果（ADR-0055）；顺序与去重后的请求一致。"""

    session_id: str
    restored: bool


class HiddenSessionRestoreResponse(BaseModel):
    """批量恢复结果：保留计数，同时逐条说明哪些 id 真正恢复了（ADR-0055）。"""

    restored: int
    requested: int
    items: list[HiddenSessionRestoreItem]


class SessionRestoreAuditOut(BaseModel):
    """一次恢复操作的审计（ADR-0059）。"""

    id: str
    user_id: str
    session_ids: list[str]
    requested_count: int
    restored_count: int
    repinned_count: int = 0
    restored_at: datetime


class SessionRestoreAuditListResponse(BaseModel):
    items: list[SessionRestoreAuditOut]
    next_cursor: str | None = None
    """取满 `limit` 时给下一页游标（ADR-0060）；否则为 None。"""
    total: int | None = None
    """第一页（无 cursor）返回同过滤条件下的总数（ADR-0064）；后续页为 None。"""


class SessionPinAuditOut(BaseModel):
    """一次显式置顶/取消置顶的审计（ADR-0081）。"""

    id: str
    user_id: str
    session_id: str
    action: str
    created_at: datetime


class SessionPinAuditListResponse(BaseModel):
    items: list[SessionPinAuditOut]
    next_cursor: str | None = None
    """取满 `limit` 时给下一页游标（ADR-0082）；否则为 None。"""
    total: int | None = None
    """第一页（无 cursor）返回同过滤条件下的总数（ADR-0088）；后续页为 None。"""


class SessionPinAuditDayOut(BaseModel):
    """UTC 自然日内的显式置顶活动（ADR-0087）。"""

    day: date
    pins: int
    unpins: int


class SessionPinAuditHourOut(BaseModel):
    """UTC 小时（0–23）内的显式置顶活动（ADR-0092）。"""

    hour: int
    pins: int
    unpins: int


class SessionPinAuditStatsOut(BaseModel):
    """窗口内的置顶审计汇总（ADR-0087）；`daily`/`hourly` 稀疏、不补零。"""

    days: int
    since: datetime
    until: datetime
    pins: int
    unpins: int
    users: int
    sessions: int
    daily: list[SessionPinAuditDayOut]
    hourly: list[SessionPinAuditHourOut]


class SessionRestoreAuditDayOut(BaseModel):
    """UTC 自然日内的恢复活动（ADR-0065）。"""

    day: date
    restores: int
    sessions: int
    repinned: int = 0
    unrestored: int = 0


class SessionRestoreAuditStatsOut(BaseModel):
    """窗口内的恢复审计汇总（ADR-0065）；`daily` 稀疏、不补零。"""

    days: int
    since: datetime
    until: datetime
    restores: int
    users: int
    sessions: int
    repinned: int = 0
    unrestored: int = 0
    daily: list[SessionRestoreAuditDayOut] = Field(default_factory=list)
