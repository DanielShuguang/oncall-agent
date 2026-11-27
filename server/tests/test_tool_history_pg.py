"""Postgres 工具配置变更历史（ADR-0037，默认跳过）。"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models import Base
from app.tools.policy import (
    PostgresToolSettingStore,
    ToolOverride,
    ToolSettingChange,
)


@pytest_asyncio.fixture
async def pg_tool_history() -> AsyncIterator[PostgresToolSettingStore]:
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
        yield PostgresToolSettingStore(sessionmaker)
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


async def test_upsert_and_replace_persist_history(
    pg_tool_history: PostgresToolSettingStore,
) -> None:
    store = pg_tool_history
    await store.upsert(
        "query_cmdb",
        ToolOverride(enabled=False),
        updated_by="admin_1",
        change=ToolSettingChange(
            tool_name="query_cmdb",
            changed_by="admin_1",
            source="tool",
            before=None,
            after={"enabled": False, "roles": None},
        ),
    )
    rows = await store.history("query_cmdb")
    assert len(rows) == 1
    assert rows[0].changed_by == "admin_1"
    assert rows[0].source == "tool"
    assert rows[0].before is None
    assert rows[0].after == {"enabled": False, "roles": None}
    fetched = await store.get_history("query_cmdb", rows[0].id)
    assert fetched is not None and fetched.changed_by == "admin_1"
    assert await store.get_history("query_cmdb", 9999) is None

    await store.replace(
        {
            "query_cmdb": ToolOverride(roles=("admin",)),
            "create_ticket": ToolOverride(enabled=False),
        },
        updated_by="admin_2",
        changes=[
            ToolSettingChange(
                tool_name="query_cmdb",
                changed_by="admin_2",
                source="matrix",
                before={"enabled": False, "roles": None},
                after={"enabled": None, "roles": ["admin"]},
            ),
            ToolSettingChange(
                tool_name="create_ticket",
                changed_by="admin_2",
                source="matrix",
                before=None,
                after={"enabled": False, "roles": None},
            ),
        ],
    )
    rows = await store.history("query_cmdb")
    assert [row.changed_by for row in rows] == ["admin_2", "admin_1"]
    assert len(await store.history("query_cmdb", limit=1)) == 1
    assert [row.changed_by for row in await store.history("query_cmdb", source="matrix")] == [
        "admin_2"
    ]
    assert await store.count_history("query_cmdb", changed_by="admin_1") == 1
    assert await store.count_history("query_cmdb", changed_by="admin_") == 2
    assert await store.count_history("query_cmdb", changed_by="%") == 0
    assert await store.count_history("query_cmdb", changed_by="admin_1", source="matrix") == 0
    # 同一事务的 now() 让同一次矩阵提交共享时间戳
    assert (await store.history("create_ticket"))[0].changed_at == rows[0].changed_at


async def test_history_counts_and_pages_by_changed_at(
    pg_tool_history: PostgresToolSettingStore,
) -> None:
    store = pg_tool_history
    await store.upsert(
        "query_cmdb",
        ToolOverride(enabled=False),
        updated_by="admin_1",
        change=ToolSettingChange(
            tool_name="query_cmdb",
            changed_by="admin_1",
            source="tool",
            before=None,
            after={"enabled": False, "roles": None},
        ),
    )
    await store.upsert(
        "query_cmdb",
        ToolOverride(enabled=True, roles=("admin",)),
        updated_by="admin_2",
        change=ToolSettingChange(
            tool_name="query_cmdb",
            changed_by="admin_2",
            source="tool",
            before={"enabled": False, "roles": None},
            after={"enabled": True, "roles": ["admin"]},
        ),
    )

    assert await store.count_history("query_cmdb") == 2
    assert await store.count_history("ghost") == 0

    first = await store.history("query_cmdb", limit=1)
    assert first[0].changed_by == "admin_2"
    older = await store.history("query_cmdb", limit=1, before=(first[0].changed_at, first[0].id))
    assert older[0].changed_by == "admin_1"

    earliest = await store.history("query_cmdb", limit=1, order="asc")
    assert earliest[0].changed_by == "admin_1"
    newer = await store.history(
        "query_cmdb",
        limit=1,
        after=(earliest[0].changed_at, earliest[0].id),
        order="asc",
    )
    assert newer[0].changed_by == "admin_2"


async def test_history_is_scoped_per_tool(pg_tool_history: PostgresToolSettingStore) -> None:
    store = pg_tool_history
    await store.upsert(
        "query_cmdb",
        ToolOverride(enabled=False),
        updated_by="admin_1",
        change=ToolSettingChange(
            tool_name="query_cmdb",
            changed_by="admin_1",
            source="tool",
            before=None,
            after={"enabled": False, "roles": None},
        ),
    )
    await store.upsert(
        "create_ticket",
        ToolOverride(enabled=False),
        updated_by="admin_1",
        change=ToolSettingChange(
            tool_name="create_ticket",
            changed_by="admin_1",
            source="tool",
            before=None,
            after={"enabled": False, "roles": None},
        ),
    )
    assert len(await store.history("query_cmdb")) == 1
    assert len(await store.history("create_ticket")) == 1
    assert await store.history("ghost") == []


async def test_history_filters_by_utc_window(
    pg_tool_history: PostgresToolSettingStore,
) -> None:
    store = pg_tool_history
    await store.upsert(
        "query_cmdb",
        ToolOverride(enabled=False),
        updated_by="admin_1",
        change=ToolSettingChange(
            tool_name="query_cmdb",
            changed_by="admin_1",
            source="tool",
            before=None,
            after={"enabled": False, "roles": None},
        ),
    )

    now = datetime.now(UTC)
    assert len(await store.history("query_cmdb", since=now - timedelta(hours=1))) == 1
    assert len(await store.history("query_cmdb", until=now + timedelta(hours=1))) == 1
    assert await store.history("query_cmdb", since=now + timedelta(hours=1)) == []
    assert await store.history("query_cmdb", until=now - timedelta(hours=1)) == []


async def test_prunes_history_before_cutoff(
    pg_tool_history: PostgresToolSettingStore,
) -> None:
    store = pg_tool_history
    for admin in ("admin_1", "admin_2"):
        await store.upsert(
            "query_cmdb",
            ToolOverride(enabled=False),
            updated_by=admin,
            change=ToolSettingChange(
                tool_name="query_cmdb",
                changed_by=admin,
                source="tool",
                before=None,
                after={"enabled": False, "roles": None},
            ),
        )
    assert len(await store.history("query_cmdb")) == 2
    cutoff = datetime.now(UTC) + timedelta(days=1)
    assert await store.prune_history(changed_before=cutoff, dry_run=True) == 2
    assert len(await store.history("query_cmdb")) == 2
    assert await store.prune_history(changed_before=cutoff) == 2
    assert await store.history("query_cmdb") == []
    assert await store.prune_history(changed_before=cutoff) == 0
