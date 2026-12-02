"""Postgres 工单仓储集成测试（默认跳过）。"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models import Asset, Base, Ticket
from app.tools.tickets import PostgresTicketRepository


@pytest_asyncio.fixture
async def pg_tickets() -> AsyncIterator[PostgresTicketRepository]:
    url = os.environ.get("ONCALL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("需要 ONCALL_TEST_DATABASE_URL 指向一个可清空的测试库")

    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield PostgresTicketRepository(sessionmaker)
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)


async def test_pg_lists_only_requesters_tickets_in_created_order(
    pg_tickets: PostgresTicketRepository,
) -> None:
    first = await pg_tickets.create(
        title="打印机离线", category="hardware", priority="P2", requester="u_102"
    )
    async with pg_tickets._sessionmaker() as session, session.begin():
        session.add(Asset(id="PC-20481", owner_id="u_102", type="laptop"))
    second = await pg_tickets.create(
        title="VPN 连不上",
        description="VPN 连不上，远程办公受影响",
        category="network",
        priority="P1",
        requester="u_102",
        asset_id="PC-20481",
    )
    await pg_tickets.create(
        title="别人的工单", category="hardware", priority="P3", requester="u_205"
    )

    rows = await pg_tickets.list_for_requester("u_102", limit=5)
    assert {row["id"] for row in rows} == {first["id"], second["id"]}
    # 按 created_at DESC, id DESC：后创建的第二张排在前面
    assert next(row["id"] for row in rows) == second["id"]
    assert all(row["requester"] == "u_102" for row in rows)
    assert all(row["created_at"] is not None for row in rows)

    limited = await pg_tickets.list_for_requester("u_102", limit=1)
    assert len(limited) == 1
    assert limited[0]["id"] == second["id"]

    detail = await pg_tickets.get_for_requester("u_102", second["id"])
    assert detail is not None
    assert detail["id"] == second["id"]
    # 详情要带出创建时收集的描述，以及后续由 IT 写入的处理人
    async with pg_tickets._sessionmaker() as session, session.begin():
        row = await session.get(Ticket, second["id"])
        assert row is not None
        row.assignee = "u_902"
    detail = await pg_tickets.get_for_requester("u_102", second["id"])
    assert detail is not None
    assert detail["description"] == "VPN 连不上，远程办公受影响"
    assert detail["assignee"] == "u_902"
    assert await pg_tickets.get_for_requester("u_205", second["id"]) is None
    assert await pg_tickets.get_for_requester("u_102", "TCK-DEADBEEF") is None
    assert await pg_tickets.list_for_requester("u_102", status="resolved") == []
    assert [row["id"] for row in await pg_tickets.list_for_requester("u_102", keyword="VPN")] == [
        second["id"]
    ]
    assert [
        row["id"] for row in await pg_tickets.list_for_requester("u_102", keyword="远程办公")
    ] == [second["id"]]
    assert await pg_tickets.list_for_requester("u_102", keyword="显示器") == []
    assert await pg_tickets.list_for_requester("u_102", keyword="%") == []
    assert (
        await pg_tickets.list_for_requester("u_102", keyword="远程办公", keyword_field="title")
        == []
    )
    assert [
        row["id"]
        for row in await pg_tickets.list_for_requester(
            "u_102", keyword="远程办公", keyword_field="description"
        )
    ] == [second["id"]]
    assert await pg_tickets.count_for_requester("u_102", keyword="打印机") == 1
    assert [
        row["id"]
        for row in await pg_tickets.list_for_requester(
            "u_102", keyword="VPN", keyword_field="title", status="open"
        )
    ] == [second["id"]]
    assert await pg_tickets.count_for_requester("u_102") == 2
    assert await pg_tickets.count_for_requester("u_102", status="open") == 2
    assert await pg_tickets.count_for_requester("u_102", status="resolved") == 0
    assert [row["id"] for row in await pg_tickets.list_for_requester("u_102", priority="P1")] == [
        second["id"]
    ]
    assert await pg_tickets.count_for_requester("u_102", priority="P1") == 1
    assert await pg_tickets.count_for_requester("u_102", priority="P0") == 0
    assert [
        row["id"] for row in await pg_tickets.list_for_requester("u_102", category="network")
    ] == [second["id"]]
    assert await pg_tickets.count_for_requester("u_102", category="network") == 1
    assert await pg_tickets.count_for_requester("u_102", category="account") == 0
    assert [
        row["id"] for row in await pg_tickets.list_for_requester("u_102", asset_id="PC-20481")
    ] == [second["id"]]
    assert await pg_tickets.count_for_requester("u_102", asset_id="PC-20481") == 1
    assert await pg_tickets.count_for_requester("u_102", asset_id="PC-40404") == 0
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    assert await pg_tickets.list_for_requester("u_102", created_from=tomorrow) == []
    assert await pg_tickets.count_for_requester("u_102", created_from=tomorrow) == 0
