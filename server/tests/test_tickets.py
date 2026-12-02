"""工单仓储：按 requester 只读查询（ADR-0029）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from app.tools.tickets import InMemoryTicketRepository


async def test_create_persists_description() -> None:
    repo = InMemoryTicketRepository()
    created = await repo.create(
        title="打印机离线",
        description="三楼打印机无法连接网络，重启无效",
        category="hardware",
        priority="P2",
        requester="u_102",
    )

    assert created["description"] == "三楼打印机无法连接网络，重启无效"
    found = await repo.get_for_requester("u_102", created["id"])
    assert found is not None
    assert found["description"] == "三楼打印机无法连接网络，重启无效"


async def test_list_for_requester_only_returns_own_tickets() -> None:
    repo = InMemoryTicketRepository()
    own = await repo.create(
        title="打印机离线", category="hardware", priority="P2", requester="u_102"
    )
    await repo.create(title="VPN 连不上", category="network", priority="P1", requester="u_205")

    rows = await repo.list_for_requester("u_102")
    assert [row["id"] for row in rows] == [own["id"]]
    assert rows[0]["created_at"] is not None


async def test_list_for_requester_is_newest_first_and_limited() -> None:
    repo = InMemoryTicketRepository()
    first = await repo.create(title="第一张", category="hardware", priority="P2", requester="u_102")
    await asyncio.sleep(0.002)
    second = await repo.create(
        title="第二张", category="software", priority="P3", requester="u_102"
    )
    await asyncio.sleep(0.002)
    third = await repo.create(title="第三张", category="network", priority="P1", requester="u_102")

    rows = await repo.list_for_requester("u_102", limit=2)
    assert [row["id"] for row in rows] == [third["id"], second["id"]]
    assert first["id"] not in {row["id"] for row in rows}


async def test_list_for_requester_filters_status() -> None:
    repo = InMemoryTicketRepository()
    open_ticket = await repo.create(
        title="还在处理", category="hardware", priority="P2", requester="u_102"
    )
    resolved = await repo.create(
        title="已经修好", category="hardware", priority="P2", requester="u_102"
    )
    repo._tickets[resolved["id"]]["status"] = "resolved"

    opened = await repo.list_for_requester("u_102", status="open")
    assert [row["id"] for row in opened] == [open_ticket["id"]]
    assert await repo.list_for_requester("u_102", status="closed") == []
    assert await repo.count_for_requester("u_102") == 2
    assert await repo.count_for_requester("u_102", status="open") == 1
    assert await repo.count_for_requester("u_102", status="closed") == 0


async def test_list_for_requester_filters_priority() -> None:
    repo = InMemoryTicketRepository()
    urgent = await repo.create(
        title="VPN 连不上", category="network", priority="P1", requester="u_102"
    )
    await repo.create(title="打印机离线", category="hardware", priority="P2", requester="u_102")

    urgent_rows = await repo.list_for_requester("u_102", priority="P1")
    assert [row["id"] for row in urgent_rows] == [urgent["id"]]
    assert await repo.list_for_requester("u_102", priority="P0") == []
    assert await repo.count_for_requester("u_102", priority="P1") == 1
    assert await repo.count_for_requester("u_102", priority="P0") == 0


async def test_list_for_requester_filters_asset() -> None:
    repo = InMemoryTicketRepository()
    first = await repo.create(
        title="打印机离线",
        category="hardware",
        priority="P2",
        requester="u_102",
        asset_id="PC-20481",
    )
    await repo.create(
        title="显示器闪烁",
        category="hardware",
        priority="P2",
        requester="u_102",
        asset_id="PC-20499",
    )
    await repo.create(title="无关联资产", category="account", priority="P3", requester="u_102")

    rows = await repo.list_for_requester("u_102", asset_id="PC-20481")
    assert [row["id"] for row in rows] == [first["id"]]
    assert await repo.count_for_requester("u_102", asset_id="PC-20481") == 1
    assert await repo.count_for_requester("u_102", asset_id="PC-40404") == 0


async def test_list_for_requester_filters_category() -> None:
    repo = InMemoryTicketRepository()
    network = await repo.create(
        title="VPN 连不上", category="network", priority="P1", requester="u_102"
    )
    await repo.create(title="打印机离线", category="hardware", priority="P2", requester="u_102")

    assert [row["id"] for row in await repo.list_for_requester("u_102", category="network")] == [
        network["id"]
    ]
    assert await repo.list_for_requester("u_102", category="account") == []
    assert await repo.count_for_requester("u_102", category="network") == 1
    assert await repo.count_for_requester("u_102", category="account") == 0


async def test_list_for_requester_filters_keyword() -> None:
    repo = InMemoryTicketRepository()
    printer = await repo.create(
        title="打印机离线",
        description="三楼打印机无法连接网络",
        category="hardware",
        priority="P2",
        requester="u_102",
    )
    vpn = await repo.create(
        title="VPN 连不上",
        description="远程办公受影响",
        category="network",
        priority="P1",
        requester="u_102",
    )

    assert [row["id"] for row in await repo.list_for_requester("u_102", keyword="打印机")] == [
        printer["id"]
    ]
    assert [row["id"] for row in await repo.list_for_requester("u_102", keyword="连接网络")] == [
        printer["id"]
    ]
    assert await repo.list_for_requester("u_102", keyword="显示器") == []
    assert await repo.count_for_requester("u_102", keyword="打印机") == 1
    assert [
        row["id"]
        for row in await repo.list_for_requester(
            "u_102", keyword="VPN", keyword_field="title", status="open"
        )
    ] == [vpn["id"]]
    assert [
        row["id"]
        for row in await repo.list_for_requester("u_102", keyword="离线", keyword_field="title")
    ] == [printer["id"]]
    assert await repo.list_for_requester("u_102", keyword="离线", keyword_field="description") == []
    # 通配符按字面量处理，不能匹配所有行
    assert await repo.list_for_requester("u_102", keyword="%") == []
    assert await repo.count_for_requester("u_102", keyword="显示器") == 0


async def test_get_for_requester_is_scoped_and_missing_returns_none() -> None:
    repo = InMemoryTicketRepository()
    mine = await repo.create(
        title="打印机离线", category="hardware", priority="P2", requester="u_102"
    )
    other = await repo.create(
        title="VPN 连不上", category="network", priority="P1", requester="u_205"
    )
    # 详情字段来自表里已有的数据；内存仓储创建时显式留空，形状与 PG 一致
    assert mine["description"] is None
    assert mine["assignee"] is None
    repo._tickets[mine["id"]]["description"] = "打印机每次重启后离线"
    repo._tickets[mine["id"]]["assignee"] = "u_902"

    found = await repo.get_for_requester("u_102", mine["id"])
    assert found is not None
    assert found["id"] == mine["id"]
    assert found["description"] == "打印机每次重启后离线"
    assert found["assignee"] == "u_902"
    # 不是本人的单与不存在的单都返回 None，调用方无法区分
    assert await repo.get_for_requester("u_102", other["id"]) is None
    assert await repo.get_for_requester("u_102", "TCK-DEADBEEF") is None


async def test_list_for_requester_filters_created_range() -> None:
    repo = InMemoryTicketRepository()
    january = await repo.create(
        title="一月工单", category="hardware", priority="P2", requester="u_102"
    )
    february = await repo.create(
        title="二月工单", category="network", priority="P2", requester="u_102"
    )
    repo._tickets[january["id"]]["created_at"] = "2026-01-01T00:00:00+00:00"
    repo._tickets[february["id"]]["created_at"] = "2026-02-01T00:00:00+00:00"

    rows = await repo.list_for_requester(
        "u_102",
        created_from=datetime(2026, 1, 31, tzinfo=UTC),
        created_to=datetime(2026, 2, 2, tzinfo=UTC),
    )
    count = await repo.count_for_requester(
        "u_102",
        created_from=datetime(2026, 1, 31, tzinfo=UTC),
        created_to=datetime(2026, 2, 2, tzinfo=UTC),
    )
    assert [row["id"] for row in rows] == [february["id"]]
    assert count == 1
