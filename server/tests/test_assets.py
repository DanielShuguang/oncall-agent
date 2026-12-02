"""资产仓储：只查本人、可按资产号缩小范围（ADR-0034）。"""

from __future__ import annotations

from datetime import UTC, datetime

from app.tools.assets import InMemoryAssetRepository


async def test_list_for_owner_only_returns_own_assets() -> None:
    repo = InMemoryAssetRepository()

    rows = await repo.list_for_owner("u_102")
    assert [row["asset_id"] for row in rows] == ["PC-20481", "PC-20499"]
    assert all(row["owner_id"] == "u_102" for row in rows)

    other = await repo.list_for_owner("u_205")
    assert [row["asset_id"] for row in other] == ["PC-20517"]


async def test_list_for_owner_filters_asset_id_and_limits() -> None:
    repo = InMemoryAssetRepository()

    one = await repo.list_for_owner("u_102", asset_id="PC-20499")
    assert [row["asset_id"] for row in one] == ["PC-20499"]
    assert one[0]["warranty_until"] == "2026-12-31"
    assert one[0]["ip"] is None

    limited = await repo.list_for_owner("u_102", limit=1)
    assert [row["asset_id"] for row in limited] == ["PC-20481"]

    # 别人不能借 asset_id 越权查
    assert await repo.list_for_owner("u_205", asset_id="PC-20481") == []

    assert await repo.count_for_owner("u_102") == 2
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", model="thinkpad")] == [
        "PC-20481"
    ]
    assert await repo.count_for_owner("u_102", model="THINKPAD") == 1
    assert await repo.count_for_owner("u_102", model="macbook") == 0
    assert await repo.count_for_owner("u_102", model="%") == 0
    assert await repo.count_for_owner("u_102", model="_") == 0
    assert await repo.count_for_owner("u_102", asset_id="PC-20499") == 1
    assert await repo.count_for_owner("u_205", asset_id="PC-20481") == 0

    repo.add(
        {
            "asset_id": "PC-90002",
            "owner_id": "u_102",
            "type": "laptop",
            "model": "ThinkPad X1",
            "location": "5F",
            "ip": "10.20.99.2",
            "warranty_until": "2028-01-01",
            "status": "repairing",
        }
    )
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", status="repairing")] == [
        "PC-90002"
    ]
    assert await repo.count_for_owner("u_102", status="repairing") == 1
    assert await repo.count_for_owner("u_102", status="offline") == 0
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", asset_type="laptop")] == [
        "PC-20481",
        "PC-90002",
    ]
    assert await repo.count_for_owner("u_102", asset_type="laptop") == 2
    assert await repo.count_for_owner("u_102", asset_type="monitor") == 1
    assert await repo.count_for_owner("u_102", asset_type="printer") == 0
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", location="3F")] == [
        "PC-20481",
        "PC-20499",
    ]
    assert await repo.count_for_owner("u_102", location="3F") == 2
    assert await repo.count_for_owner("u_102", location="东区") == 2
    assert await repo.count_for_owner("u_102", location="5F") == 1
    assert await repo.count_for_owner("u_102", location="13F") == 0
    repo.add(
        {
            "asset_id": "PC-90003",
            "owner_id": "u_102",
            "type": "laptop",
            "model": "ThinkPad X1",
            "location": "13F-东区",
            "status": "online",
        }
    )
    assert await repo.count_for_owner("u_102", location="3F") == 2
    assert await repo.count_for_owner("u_102", location="3f") == 2
    assert await repo.count_for_owner("u_102", location="13F") == 1


async def test_add_injects_asset_for_tests_and_demo() -> None:
    repo = InMemoryAssetRepository()
    repo.add(
        {
            "asset_id": "PC-90001",
            "owner_id": "admin_1",
            "type": "laptop",
            "model": "ThinkPad X1",
            "location": "5F",
            "ip": "10.20.99.1",
            "warranty_until": "2028-01-01",
            "status": "online",
        }
    )

    rows = await repo.list_for_owner("admin_1")
    assert [row["asset_id"] for row in rows] == ["PC-90001"]


async def test_list_for_owner_filters_warranty_status() -> None:
    repo = InMemoryAssetRepository(
        [
            {
                "asset_id": "PC-10001",
                "owner_id": "u_102",
                "type": "laptop",
                "model": "Old",
                "warranty_until": "2000-01-01",
                "status": "online",
            },
            {
                "asset_id": "PC-10002",
                "owner_id": "u_102",
                "type": "laptop",
                "model": "New",
                "warranty_until": "2999-12-31",
                "status": "online",
            },
            {
                "asset_id": "PC-10003",
                "owner_id": "u_102",
                "type": "monitor",
                "model": "Unknown",
                "warranty_until": None,
                "status": "online",
            },
            {
                "asset_id": "PC-10004",
                "owner_id": "u_102",
                "type": "laptop",
                "model": "Today",
                "warranty_until": datetime.now(UTC).date().isoformat(),
                "status": "online",
            },
        ]
    )
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", warranty="expired")] == [
        "PC-10001"
    ]
    assert await repo.count_for_owner("u_102", warranty="expired") == 1
    assert [row["asset_id"] for row in await repo.list_for_owner("u_102", warranty="active")] == [
        "PC-10002",
        "PC-10004",
    ]
    assert await repo.count_for_owner("u_102", warranty="active") == 2
    combined = await repo.list_for_owner(
        "u_102", asset_type="laptop", status="online", warranty="active"
    )
    assert [row["asset_id"] for row in combined] == ["PC-10002", "PC-10004"]
    combined = await repo.list_for_owner(
        "u_102", asset_type="laptop", status="online", warranty="active", model="New"
    )
    assert [row["asset_id"] for row in combined] == ["PC-10002"]
    assert (
        await repo.count_for_owner(
            "u_102", asset_type="laptop", status="online", warranty="active", model="old"
        )
        == 0
    )


async def test_list_for_owner_filters_ip() -> None:
    repo = InMemoryAssetRepository()
    rows = await repo.list_for_owner("u_102", ip="10.20.31.44")
    assert [row["asset_id"] for row in rows] == ["PC-20481"]
    assert await repo.count_for_owner("u_102", ip="10.20.31.44") == 1
    assert await repo.list_for_owner("u_102", ip="10.20.31.45") == []
