"""Postgres 资产仓储集成测试（默认跳过）。"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models import Base
from app.models.business import Asset
from app.tools.assets import PostgresAssetRepository


@pytest_asyncio.fixture
async def pg_assets() -> AsyncIterator[tuple[PostgresAssetRepository, async_sessionmaker]]:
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
        yield PostgresAssetRepository(sessionmaker), sessionmaker
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)


async def test_pg_query_cmdb_reads_assets_table_and_owner_is_scoped(
    pg_assets: tuple[PostgresAssetRepository, async_sessionmaker],
) -> None:
    repo, sessionmaker = pg_assets
    async with sessionmaker() as session:
        session.add_all(
            [
                Asset(
                    id="PC-20481",
                    owner_id="u_102",
                    type="laptop",
                    model="ThinkPad T14",
                    location="3F-东区",
                    ip="10.20.31.44",
                    warranty_to=date(2027, 3, 31),
                    status="online",
                ),
                Asset(
                    id="PC-20499",
                    owner_id="u_102",
                    type="monitor",
                    model="Dell U2723QE",
                    status="online",
                ),
                Asset(
                    id="PC-20517",
                    owner_id="u_205",
                    type="laptop",
                    model="MacBook Pro 14",
                    status="repairing",
                ),
            ]
        )
        await session.commit()

    rows = await repo.list_for_owner("u_102")
    assert [row["asset_id"] for row in rows] == ["PC-20481", "PC-20499"]
    assert all(row["owner_id"] == "u_102" for row in rows)
    assert rows[0]["warranty_until"] == "2027-03-31"
    assert rows[1]["warranty_until"] is None

    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", model="thinkpad")] == [
        "PC-20481"
    ]
    assert await repo.count_for_owner("u_102", model="THINKPAD") == 1
    assert await repo.count_for_owner("u_102", model="macbook") == 0
    assert await repo.count_for_owner("u_102", model="%") == 0
    assert await repo.count_for_owner("u_102", model="_") == 0

    limited = await repo.list_for_owner("u_102", asset_id="PC-20499")
    assert [row["asset_id"] for row in limited] == ["PC-20499"]
    assert await repo.list_for_owner("u_205", asset_id="PC-20481") == []

    assert await repo.count_for_owner("u_102") == 2
    assert await repo.count_for_owner("u_102", asset_id="PC-20499") == 1
    assert await repo.count_for_owner("u_205", asset_id="PC-20481") == 0
    assert [row["asset_id"] for row in await repo.list_for_owner("u_205", status="repairing")] == [
        "PC-20517"
    ]
    assert await repo.count_for_owner("u_205", status="repairing") == 1
    assert await repo.count_for_owner("u_205", status="offline") == 0
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", asset_type="laptop")] == [
        "PC-20481"
    ]
    assert await repo.count_for_owner("u_102", asset_type="monitor") == 1
    assert await repo.count_for_owner("u_102", asset_type="printer") == 0
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", location="3F")] == [
        "PC-20481"
    ]
    assert await repo.count_for_owner("u_102", location="东区") == 1
    assert await repo.count_for_owner("u_102", location="5F") == 0
    async with sessionmaker() as session:
        session.add(
            Asset(
                id="PC-90003",
                owner_id="u_102",
                type="laptop",
                model="ThinkPad X1",
                location="13F-东区",
                status="online",
            )
        )
        await session.commit()
    assert await repo.count_for_owner("u_102", location="3F") == 1
    assert await repo.count_for_owner("u_102", location="3f") == 1
    assert await repo.count_for_owner("u_102", location="13F") == 1


async def test_pg_filters_warranty_status(
    pg_assets: tuple[PostgresAssetRepository, async_sessionmaker],
) -> None:
    repo, sessionmaker = pg_assets
    async with sessionmaker() as session:
        session.add_all(
            [
                Asset(
                    id="PC-30001",
                    owner_id="u_102",
                    type="laptop",
                    model="Old",
                    warranty_to=date(2000, 1, 1),
                    status="online",
                ),
                Asset(
                    id="PC-30002",
                    owner_id="u_102",
                    type="laptop",
                    model="New",
                    warranty_to=date(2999, 12, 31),
                    status="online",
                ),
                Asset(
                    id="PC-30003",
                    owner_id="u_102",
                    type="monitor",
                    model="Unknown",
                    warranty_to=None,
                    status="online",
                ),
                Asset(
                    id="PC-30004",
                    owner_id="u_102",
                    type="laptop",
                    model="Today",
                    warranty_to=datetime.now(UTC).date(),
                    status="online",
                ),
            ]
        )
        await session.commit()

    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", warranty="expired")] == [
        "PC-30001"
    ]
    assert await repo.count_for_owner("u_102", warranty="expired") == 1
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", warranty="active")] == [
        "PC-30002",
        "PC-30004",
    ]
    assert await repo.count_for_owner("u_102", warranty="active") == 2
    assert [
        row["asset_id"]
        for row in await repo.list_for_owner(
            "u_102", asset_type="laptop", status="online", warranty="active", model="New"
        )
    ] == ["PC-30002"]
    assert (
        await repo.count_for_owner(
            "u_102", asset_type="laptop", status="online", warranty="active", model="old"
        )
        == 0
    )
