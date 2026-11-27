"""会话列表与按会话取历史（ADR-0030）。"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from unittest.mock import AsyncMock

from httpx import AsyncClient
from sqlalchemy.exc import SQLAlchemyError

from app.core.store import InMemoryRunStore
from app.rag.access import ROLES
from app.rag.retrieve import KnowledgeBase
from app.schemas.event import EventType


async def _run(
    store: InMemoryRunStore,
    session_id: str,
    message: str,
    *,
    user_id: str = "u_102",
) -> str:
    run_id = str(uuid.uuid4())
    await store.create(
        run_id=run_id,
        user_id=user_id,
        session_id=session_id,
        message=message,
    )
    return run_id


async def test_sessions_aggregate_runs_by_session(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_a", "打印机离线")
    await _run(mem_store, "sess_a", "还是不行")
    await _run(mem_store, "sess_b", "第二个会话")

    res = await client.get("/api/sessions")
    assert res.status_code == 200
    body = res.json()
    assert body["next_cursor"] is None
    items = body["items"]
    assert items[0]["session_id"] == "sess_b"
    a = next(item for item in items if item["session_id"] == "sess_a")
    assert a["title"] == "打印机离线"
    assert a["run_count"] == 2
    assert a["started_at"] is not None
    assert a["updated_at"] is not None


async def test_sessions_only_own_and_respects_limit(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_mine", "我的问题")
    await _run(mem_store, "sess_other", "别人的问题", user_id="u_205")

    res = await client.get("/api/sessions", params={"limit": 10})
    assert res.status_code == 200
    assert {item["session_id"] for item in res.json()["items"]} == {"sess_mine"}

    limited = await client.get("/api/sessions", params={"limit": 1})
    assert limited.status_code == 200
    assert len(limited.json()["items"]) == 1


async def test_sessions_title_falls_back_and_truncates(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_blank", "   ")
    await _run(mem_store, "sess_blank", "真实问题")
    await _run(mem_store, "sess_none", "   ")
    await _run(mem_store, "sess_long", "打" * 100)
    await _run(mem_store, "sess_exact", "字" * 60)

    response = await client.get("/api/sessions")
    items = {item["session_id"]: item for item in response.json()["items"]}
    assert items["sess_blank"]["title"] == "真实问题"
    assert items["sess_none"]["title"] is None
    assert items["sess_long"]["title"] is not None
    assert len(items["sess_long"]["title"]) == 60
    assert items["sess_long"]["title"].endswith("…")
    assert items["sess_exact"]["title"] == "字" * 60


async def test_runs_can_be_filtered_by_session(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    a_run = await _run(mem_store, "sess_a", "会话 A")
    await _run(mem_store, "sess_b", "会话 B")

    res = await client.get("/api/runs", params={"session_id": "sess_a"})
    assert res.status_code == 200
    assert [item["run_id"] for item in res.json()["items"]] == [a_run]

    missing = await client.get("/api/runs", params={"session_id": "sess_missing"})
    assert missing.status_code == 200
    assert missing.json()["items"] == []


async def test_sessions_paginate_with_cursor(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_a", "会话 A")
    await asyncio.sleep(0.005)
    await _run(mem_store, "sess_b", "会话 B")
    await asyncio.sleep(0.005)
    await _run(mem_store, "sess_c", "会话 C")

    first = await client.get("/api/sessions", params={"limit": 2})
    assert first.status_code == 200
    first_body = first.json()
    assert [item["session_id"] for item in first_body["items"]] == ["sess_c", "sess_b"]
    assert first_body["next_cursor"] is not None

    second = await client.get(
        "/api/sessions", params={"limit": 2, "cursor": first_body["next_cursor"]}
    )
    assert second.status_code == 200
    second_body = second.json()
    assert [item["session_id"] for item in second_body["items"]] == ["sess_a"]
    assert second_body["next_cursor"] is None


async def test_sessions_pin_and_legacy_cursor(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_a", "会话 A")
    await asyncio.sleep(0.005)
    await _run(mem_store, "sess_b", "会话 B")
    await asyncio.sleep(0.005)
    await _run(mem_store, "sess_c", "会话 C")
    await _run(mem_store, "sess_other", "别人的会话", user_id="u_205")

    assert (await client.post("/api/sessions/sess_a/pin")).status_code == 204
    body = (await client.get("/api/sessions")).json()
    assert [item["session_id"] for item in body["items"]] == ["sess_a", "sess_c", "sess_b"]
    assert [item["pinned"] for item in body["items"]] == [True, False, False]
    assert body["pinned_count"] == 1
    assert body["pin_limit"] == 50

    assert (await client.post("/api/sessions/sess_b/pin")).status_code == 204
    ordered_body = (await client.get("/api/sessions")).json()
    ordered = ordered_body["items"]
    assert [item["session_id"] for item in ordered] == ["sess_b", "sess_a", "sess_c"]
    assert ordered_body["pinned_count"] == 2

    first = await client.get("/api/sessions", params={"limit": 1})
    first_body = first.json()
    assert [item["session_id"] for item in first_body["items"]] == ["sess_b"]
    second = await client.get(
        "/api/sessions", params={"limit": 1, "cursor": first_body["next_cursor"]}
    )
    assert [item["session_id"] for item in second.json()["items"]] == ["sess_a"]
    third = await client.get(
        "/api/sessions", params={"limit": 1, "cursor": second.json()["next_cursor"]}
    )
    assert [item["session_id"] for item in third.json()["items"]] == ["sess_c"]

    assert (await client.delete("/api/sessions/sess_b/pin")).status_code == 204
    unpinned_body = (await client.get("/api/sessions")).json()
    unpinned = unpinned_body["items"]
    assert [item["session_id"] for item in unpinned] == ["sess_a", "sess_c", "sess_b"]
    assert unpinned_body["pinned_count"] == 1

    # 重复置顶幂等；置顶后隐藏会清掉置顶，恢复时恢复（ADR-0108）
    assert (await client.post("/api/sessions/sess_c/pin")).status_code == 204
    assert (await client.post("/api/sessions/sess_c/pin")).status_code == 204
    pinned = (await client.get("/api/sessions")).json()["items"]
    assert {item["session_id"]: item["pinned"] for item in pinned}["sess_c"] is True
    assert (await client.delete("/api/sessions/sess_c")).status_code == 204
    assert (await client.post("/api/sessions/sess_c/pin")).status_code == 404
    assert (await client.delete("/api/sessions/sess_c/hidden")).status_code == 204
    restored = (await client.get("/api/sessions")).json()["items"]
    assert {item["session_id"]: item["pinned"] for item in restored}["sess_c"] is True
    # 重复取消置顶也幂等
    assert (await client.delete("/api/sessions/sess_c/pin")).status_code == 204
    assert (await client.delete("/api/sessions/sess_c/pin")).status_code == 204

    # 别人的、不存在的会话都 404
    assert (await client.post("/api/sessions/sess_other/pin")).status_code == 404
    assert (await client.post("/api/sessions/sess_missing/pin")).status_code == 404

    # 旧的二段游标没有 p：仍可从非置顶段继续（ADR-0069 的兼容口径）
    assert (await client.delete("/api/sessions/sess_a/pin")).status_code == 204
    page = (await client.get("/api/sessions", params={"limit": 2})).json()
    assert [item["session_id"] for item in page["items"]] == ["sess_c", "sess_b"]
    legacy = base64.urlsafe_b64encode(
        json.dumps({"t": page["items"][-1]["updated_at"], "s": "sess_b"}).encode()
    ).decode()
    older = await client.get("/api/sessions", params={"limit": 2, "cursor": legacy})
    assert older.status_code == 200
    assert [item["session_id"] for item in older.json()["items"]] == ["sess_a"]


async def test_pin_session_limit(client: AsyncClient, mem_store: InMemoryRunStore) -> None:
    await _run(mem_store, "sess_a", "会话 A")
    await _run(mem_store, "sess_b", "会话 B")
    mem_store.pin_limit = 1

    assert (await client.post("/api/sessions/sess_a/pin")).status_code == 204
    assert (await client.get("/api/sessions")).json()["pin_limit"] == 1
    # 已置顶的会话仍幂等，不因达到上限而失败
    assert (await client.post("/api/sessions/sess_a/pin")).status_code == 204
    limited = await client.post("/api/sessions/sess_b/pin")
    assert limited.status_code == 409
    limited_body = limited.json()
    assert limited_body["code"] == "PIN_LIMIT_REACHED"
    assert "（1 个）" in limited_body["message"]

    assert (await client.delete("/api/sessions/sess_a/pin")).status_code == 204
    assert (await client.post("/api/sessions/sess_b/pin")).status_code == 204


async def test_sessions_search_by_title_is_case_insensitive(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_print", "打印机离线")
    await asyncio.sleep(0.005)
    await _run(mem_store, "sess_vpn", "VPN 连不上")
    await asyncio.sleep(0.005)
    await _run(mem_store, "sess_jam", "打印机卡纸")

    res = await client.get("/api/sessions", params={"q": "打印机"})
    assert res.status_code == 200
    assert [item["session_id"] for item in res.json()["items"]] == ["sess_jam", "sess_print"]

    lower = await client.get("/api/sessions", params={"q": "vpn"})
    assert [item["session_id"] for item in lower.json()["items"]] == ["sess_vpn"]

    missing = await client.get("/api/sessions", params={"q": "不存在的话题"})
    assert missing.status_code == 200
    missing_body = missing.json()
    assert missing_body["items"] == []
    assert missing_body["next_cursor"] is None
    assert missing_body["pinned_count"] == 0
    assert missing_body["pin_limit"] == 50

    blank = await client.get("/api/sessions", params={"q": "   "})
    assert blank.status_code == 200
    assert {item["session_id"] for item in blank.json()["items"]} == {
        "sess_print",
        "sess_vpn",
        "sess_jam",
    }

    # % / _ 是普通字符，不能当通配符
    literal = await client.get("/api/sessions", params={"q": "%"})
    assert literal.json()["items"] == []


async def test_sessions_search_paginates_and_validates_query(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    for index in range(3):
        await _run(mem_store, f"sess_p{index}", f"打印机问题 {index}")
        await asyncio.sleep(0.005)

    first = await client.get("/api/sessions", params={"q": "打印机", "limit": 2})
    body = first.json()
    assert [item["session_id"] for item in body["items"]] == ["sess_p2", "sess_p1"]
    assert body["next_cursor"] is not None
    second = await client.get(
        "/api/sessions",
        params={"q": "打印机", "limit": 2, "cursor": body["next_cursor"]},
    )
    assert [item["session_id"] for item in second.json()["items"]] == ["sess_p0"]

    assert (await client.get("/api/sessions", params={"q": "x" * 101})).status_code == 422


async def test_sessions_reject_invalid_cursor(client: AsyncClient) -> None:
    res = await client.get("/api/sessions", params={"cursor": "not-a-cursor"})
    assert res.status_code == 400
    assert res.json()["code"] == "INVALID_CURSOR"


async def test_session_history_pages_older_runs(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_a", "第一轮")
    await asyncio.sleep(0.005)
    second = await _run(mem_store, "sess_a", "第二轮")
    await asyncio.sleep(0.005)
    third = await _run(mem_store, "sess_a", "第三轮")

    first = await client.get("/api/runs", params={"session_id": "sess_a", "limit": 2})
    first_body = first.json()
    assert [item["run_id"] for item in first_body["items"]] == [third, second]
    assert first_body["next_cursor"] is not None

    older = await client.get(
        "/api/runs",
        params={"session_id": "sess_a", "limit": 2, "cursor": first_body["next_cursor"]},
    )
    older_body = older.json()
    assert len(older_body["items"]) == 1
    assert older_body["items"][0]["run_id"] not in {second, third}
    assert older_body["next_cursor"] is None


async def test_sessions_reject_bad_limit(client: AsyncClient) -> None:
    assert (await client.get("/api/sessions", params={"limit": 0})).status_code == 422
    assert (await client.get("/api/sessions", params={"limit": 51})).status_code == 422


async def test_sessions_database_failure_is_503(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    original_list = mem_store.list_sessions
    mem_store.list_sessions = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]

    res = await client.get("/api/sessions")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"

    # 计数失败也不能返回半截列表（ADR-0074）
    mem_store.list_sessions = original_list  # type: ignore[method-assign]
    mem_store.count_pinned_sessions = AsyncMock(  # type: ignore[method-assign]
        side_effect=SQLAlchemyError("boom")
    )
    res = await client.get("/api/sessions")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"


async def _detail(
    store: InMemoryRunStore,
    session_id: str,
    message: str,
    *,
    citations: list[dict[str, object]] | None = None,
    with_tool: bool = False,
    user_id: str = "u_102",
) -> str:
    """造一条有正文（可选引用/工具事件）的历史 run。"""
    run_id = str(uuid.uuid4())
    await store.create(
        run_id=run_id,
        user_id=user_id,
        session_id=session_id,
        message=message,
    )
    await store.append(run_id, EventType.RUN_STARTED, {"model": "mock", "max_steps": 12})
    payload: dict[str, object] = {"text": f"回答：{message}"}
    if citations is not None:
        payload["citations"] = citations
    await store.append(run_id, EventType.MESSAGE_COMPLETED, payload)
    if with_tool:
        await store.append(
            run_id,
            EventType.TOOL_CALL,
            {"call_id": f"call_{run_id}", "tool": "query_cmdb", "args": {}, "write": False},
        )
        await store.append(
            run_id,
            EventType.TOOL_RESULT,
            {"call_id": f"call_{run_id}", "tool": "query_cmdb", "status": "ok", "result": {}},
        )
    await store.append(run_id, EventType.RUN_COMPLETED, {"status": "completed", "steps": 1})
    return run_id


async def _public_doc(kb: KnowledgeBase) -> str:
    info, _ = await kb.index_text(
        title="打印机驱动",
        text="# 打印机驱动\n\n重启打印服务即可。\n",
        source=f"seed:{uuid.uuid4().hex}.md",
    )
    return info.id


async def test_session_runs_batch_returns_details_and_timeline(
    client: AsyncClient, mem_store: InMemoryRunStore, memory_kb: KnowledgeBase
) -> None:
    """批量详情一次返回正文/引用/运行过程，且不带 model_calls（ADR-0036）。"""
    doc_id = await _public_doc(memory_kb)
    older = await _detail(
        mem_store,
        "sess_batch",
        "怎么装驱动",
        citations=[
            {
                "chunk_id": 0,
                "document_id": doc_id,
                "ord": 0,
                "title": "打印机驱动",
                "snippet": "重启打印服务即可。",
            }
        ],
    )
    await asyncio.sleep(0.005)
    newer = await _detail(mem_store, "sess_batch", "重启了还是不行", with_tool=True)

    res = await client.get("/api/sessions/sess_batch/runs")
    assert res.status_code == 200
    body = res.json()
    assert body["session_id"] == "sess_batch"
    assert body["next_cursor"] is None
    assert [item["run_id"] for item in body["items"]] == [newer, older]
    first = body["items"][0]
    assert "model_calls" not in first
    assert first["content_redacted"] is False
    assert [item["kind"] for item in first["timeline"]] == ["tool"]
    assert first["timeline"][0]["status"] == "ok"
    second = body["items"][1]
    assert second["citations"][0]["document_id"] == doc_id


async def test_session_runs_missing_or_foreign_session_is_404(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _detail(mem_store, "sess_other", "别人的会话", user_id="u_205")

    assert (await client.get("/api/sessions/sess_missing/runs")).status_code == 404
    assert (await client.get("/api/sessions/sess_other/runs")).status_code == 404
    # 空 cursor 按「没有游标」处理，不能把 404 变成 200 空页
    empty_cursor = await client.get("/api/sessions/sess_missing/runs", params={"cursor": ""})
    assert empty_cursor.status_code == 404


async def test_session_runs_rejects_bad_limit(client: AsyncClient) -> None:
    assert (await client.get("/api/sessions/sess_any/runs", params={"limit": 0})).status_code == 422
    assert (
        await client.get("/api/sessions/sess_any/runs", params={"limit": 51})
    ).status_code == 422


async def test_session_runs_database_failure_is_503(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    mem_store.list_runs = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]

    res = await client.get("/api/sessions/sess_any/runs")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"


async def test_session_runs_paginate_older_runs(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    first = await _detail(mem_store, "sess_page", "第一轮")
    await asyncio.sleep(0.005)
    second = await _detail(mem_store, "sess_page", "第二轮")
    await asyncio.sleep(0.005)
    third = await _detail(mem_store, "sess_page", "第三轮")

    page = await client.get("/api/sessions/sess_page/runs", params={"limit": 2})
    body = page.json()
    assert [item["run_id"] for item in body["items"]] == [third, second]
    assert body["next_cursor"] is not None

    older = await client.get(
        "/api/sessions/sess_page/runs",
        params={"limit": 2, "cursor": body["next_cursor"]},
    )
    older_body = older.json()
    assert [item["run_id"] for item in older_body["items"]] == [first]
    assert older_body["next_cursor"] is None

    bad = await client.get(
        "/api/sessions/sess_page/runs",
        params={"cursor": "not-a-cursor"},
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "INVALID_CURSOR"


async def test_session_runs_cursor_past_end_returns_empty_page(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _detail(mem_store, "sess_empty", "唯一一轮")

    page = await client.get("/api/sessions/sess_empty/runs", params={"limit": 1})
    body = page.json()
    assert len(body["items"]) == 1
    assert body["next_cursor"] is not None

    empty = await client.get(
        "/api/sessions/sess_empty/runs",
        params={"limit": 1, "cursor": body["next_cursor"]},
    )
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["next_cursor"] is None


async def test_session_runs_redacts_only_the_restricted_run(
    client: AsyncClient, mem_store: InMemoryRunStore, memory_kb: KnowledgeBase
) -> None:
    """同一页里被回收的 run 只影响自己，正文与运行过程一起收起。"""
    public_id = await _public_doc(memory_kb)
    hidden_id = await _public_doc(memory_kb)
    await memory_kb.set_access(hidden_id, visibility=ROLES, allowed_roles=("hr",))

    visible = await _detail(
        mem_store,
        "sess_mix",
        "公开问题",
        citations=[{"document_id": public_id, "chunk_id": 0, "ord": 0}],
        with_tool=True,
    )
    await asyncio.sleep(0.005)
    hidden = await _detail(
        mem_store,
        "sess_mix",
        "受限问题",
        citations=[{"document_id": hidden_id, "chunk_id": 0, "ord": 0}],
        with_tool=True,
    )

    body = (await client.get("/api/sessions/sess_mix/runs")).json()
    items = {item["run_id"]: item for item in body["items"]}

    assert items[visible]["content_redacted"] is False
    assert items[visible]["output"] is not None
    assert items[visible]["timeline_available"] is True

    assert items[hidden]["content_redacted"] is True
    assert items[hidden]["output"] is None
    assert items[hidden]["citations"] == []
    assert items[hidden]["timeline"] == []
    assert items[hidden]["timeline_available"] is False


async def test_rename_session_changes_title_and_search(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_rename", "打印机离线")

    renamed = await client.patch("/api/sessions/sess_rename", json={"title": "  办公室打印机  "})
    assert renamed.status_code == 204

    items = {
        item["session_id"]: item for item in (await client.get("/api/sessions")).json()["items"]
    }
    assert items["sess_rename"]["title"] == "办公室打印机"

    # 改名后新标题能搜到，旧的首条问题也仍能搜到
    by_new = await client.get("/api/sessions", params={"q": "办公"})
    assert [item["session_id"] for item in by_new.json()["items"]] == ["sess_rename"]
    by_old = await client.get("/api/sessions", params={"q": "打印机"})
    assert [item["session_id"] for item in by_old.json()["items"]] == ["sess_rename"]

    restored = await client.patch("/api/sessions/sess_rename", json={"title": None})
    assert restored.status_code == 204
    items = (await client.get("/api/sessions")).json()["items"]
    assert items[0]["title"] == "打印机离线"
    assert (await client.get("/api/sessions", params={"q": "办公"})).json()["items"] == []


async def test_rename_session_validation_and_ownership(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_foreign", "别人的问题", user_id="u_205")

    assert (
        await client.patch("/api/sessions/sess_missing", json={"title": "新标题"})
    ).status_code == 404
    assert (
        await client.patch("/api/sessions/sess_foreign", json={"title": "新标题"})
    ).status_code == 404

    blank = await client.patch("/api/sessions/sess_missing", json={"title": "   "})
    assert blank.status_code == 422
    assert blank.json()["code"] == "INVALID_TITLE"

    too_long = await client.patch("/api/sessions/sess_missing", json={"title": "字" * 61})
    assert too_long.status_code == 422
    assert too_long.json()["code"] == "INVALID_TITLE"


async def test_rename_session_database_failure_is_503(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    mem_store.rename_session = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]

    res = await client.patch("/api/sessions/sess_any", json={"title": "新标题"})
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"


async def test_hidden_list_total_is_first_page_only(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_t1", "第一个")
    await asyncio.sleep(0.001)
    await _run(mem_store, "sess_t2", "第二个")
    assert (await client.delete("/api/sessions/sess_t1")).status_code == 204
    assert (await client.delete("/api/sessions/sess_t2")).status_code == 204

    first = (await client.get("/api/sessions/hidden", params={"limit": 1})).json()
    assert first["total"] == 2
    assert first["next_cursor"]
    second = (
        await client.get(
            "/api/sessions/hidden",
            params={"limit": 1, "cursor": first["next_cursor"]},
        )
    ).json()
    assert second["total"] is None

    # 空字符串游标等价于未传游标：列表按首屏解析，total 也必须返回（ADR-0134）
    empty_cursor = (
        await client.get("/api/sessions/hidden", params={"limit": 1, "cursor": ""})
    ).json()
    assert empty_cursor["total"] == 2

    # 计数与列表不是同一快照：total 小于已加载条数时降级为 null
    mem_store.count_hidden_sessions = AsyncMock(return_value=0)  # type: ignore[method-assign]
    degraded = (await client.get("/api/sessions/hidden")).json()
    assert degraded["total"] is None

    mem_store.count_hidden_sessions = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]
    res = await client.get("/api/sessions/hidden")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"


async def test_hide_session_removes_from_list_and_search(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    hidden_run_id = await _run(mem_store, "sess_hide", "打印机离线")
    await _run(mem_store, "sess_keep", "VPN 掉线")

    hidden = await client.delete("/api/sessions/sess_hide")
    assert hidden.status_code == 204

    items = (await client.get("/api/sessions")).json()["items"]
    assert [item["session_id"] for item in items] == ["sess_keep"]
    assert (await client.get("/api/sessions", params={"q": "打印"})).json()["items"] == []

    # 重复移除幂等
    assert (await client.delete("/api/sessions/sess_hide")).status_code == 204

    # 已移除视图（ADR-0043）：能找回并恢复；首屏带总数（ADR-0134）
    hidden_page = (await client.get("/api/sessions/hidden")).json()
    hidden_items = hidden_page["items"]
    assert [item["session_id"] for item in hidden_items] == ["sess_hide"]
    assert hidden_items[0]["title"] == "打印机离线"
    assert hidden_items[0]["run_count"] == 1
    assert hidden_page["total"] == 1
    assert (await client.delete("/api/sessions/sess_hide/hidden")).status_code == 204
    restored = (await client.get("/api/sessions")).json()["items"]
    assert {item["session_id"] for item in restored} == {"sess_hide", "sess_keep"}
    empty_page = (await client.get("/api/sessions/hidden")).json()
    assert empty_page["items"] == []
    assert empty_page["total"] == 0
    assert (await client.delete("/api/sessions/sess_hide/hidden")).status_code == 404

    # 软移除：run 与详情仍可直接访问，只是不再出现在列表/搜索里
    run_page = await client.get("/api/sessions/sess_hide/runs")
    assert run_page.status_code == 200
    assert [item["run_id"] for item in run_page.json()["items"]] == [hidden_run_id]
    assert (await client.get(f"/api/runs/{hidden_run_id}")).status_code == 200


async def test_hidden_sessions_paginate_and_search(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    for session_id, message in (
        ("sess_h1", "打印机离线"),
        ("sess_h2", "VPN 掉线"),
        ("sess_h3", "邮箱打不开"),
    ):
        await _run(mem_store, session_id, message)
        await asyncio.sleep(0.002)
        assert (await client.delete(f"/api/sessions/{session_id}")).status_code == 204

    first = (await client.get("/api/sessions/hidden", params={"limit": 2})).json()
    assert [item["session_id"] for item in first["items"]] == ["sess_h3", "sess_h2"]
    assert first["next_cursor"]

    second = (
        await client.get(
            "/api/sessions/hidden",
            params={"limit": 2, "cursor": first["next_cursor"]},
        )
    ).json()
    assert [item["session_id"] for item in second["items"]] == ["sess_h1"]
    assert second["next_cursor"] is None

    by_vpn = (await client.get("/api/sessions/hidden", params={"q": "vpn"})).json()
    assert [item["session_id"] for item in by_vpn["items"]] == ["sess_h2"]
    by_custom = (await client.get("/api/sessions/hidden", params={"q": "邮箱"})).json()
    assert [item["session_id"] for item in by_custom["items"]] == ["sess_h3"]
    assert (await client.get("/api/sessions/hidden", params={"q": "不存在"})).json()["items"] == []

    bad = await client.get("/api/sessions/hidden", params={"cursor": "not-a-cursor"})
    assert bad.status_code == 400
    assert bad.json()["code"] == "INVALID_CURSOR"


async def test_hidden_sessions_filter_by_was_pinned(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    for session_id, message in (
        ("sess_p1", "打印机离线"),
        ("sess_p2", "VPN 掉线"),
        ("sess_p3", "邮箱打不开"),
    ):
        await _run(mem_store, session_id, message)
    assert (await client.post("/api/sessions/sess_p1/pin")).status_code == 204
    assert (await client.post("/api/sessions/sess_p2/pin")).status_code == 204
    for session_id in ("sess_p1", "sess_p2", "sess_p3"):
        assert (await client.delete(f"/api/sessions/{session_id}")).status_code == 204

    pinned = (await client.get("/api/sessions/hidden", params={"was_pinned": True})).json()
    assert pinned["total"] == 2
    assert {item["session_id"] for item in pinned["items"]} == {"sess_p1", "sess_p2"}
    unpinned = (await client.get("/api/sessions/hidden", params={"was_pinned": False})).json()
    assert unpinned["total"] == 1
    assert [item["session_id"] for item in unpinned["items"]] == ["sess_p3"]

    first = (
        await client.get("/api/sessions/hidden", params={"limit": 1, "was_pinned": True})
    ).json()
    assert first["next_cursor"]
    # 过滤变化后旧游标必须失效，避免不同集合间翻页。
    cross = await client.get(
        "/api/sessions/hidden",
        params={"limit": 1, "cursor": first["next_cursor"]},
    )
    assert cross.status_code == 400
    assert cross.json()["code"] == "INVALID_CURSOR"

    unfiltered = (await client.get("/api/sessions/hidden", params={"limit": 1})).json()
    mismatch = await client.get(
        "/api/sessions/hidden",
        params={"limit": 1, "was_pinned": True, "cursor": unfiltered["next_cursor"]},
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["code"] == "INVALID_CURSOR"


async def test_restore_hidden_sessions_batch(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    for session_id, message in (("sess_b1", "打印机离线"), ("sess_b2", "VPN 掉线")):
        await _run(mem_store, session_id, message)
        assert (await client.delete(f"/api/sessions/{session_id}")).status_code == 204
    await _run(mem_store, "sess_other", "别人的问题", user_id="u_205")

    res = await client.post(
        "/api/sessions/hidden/restore",
        json={
            "session_ids": [
                "sess_b1",
                "sess_b1",
                "sess_b2",
                "sess_missing",
                "sess_other",
            ]
        },
    )
    assert res.status_code == 200
    # 去重后 4 个请求；只有本人真正移除过的 2 个被恢复
    assert res.json() == {
        "restored": 2,
        "requested": 4,
        "items": [
            {"session_id": "sess_b1", "restored": True},
            {"session_id": "sess_b2", "restored": True},
            {"session_id": "sess_missing", "restored": False},
            {"session_id": "sess_other", "restored": False},
        ],
    }
    assert (await client.get("/api/sessions/hidden")).json()["items"] == []
    restored = (await client.get("/api/sessions")).json()["items"]
    assert {"sess_b1", "sess_b2"} <= {item["session_id"] for item in restored}

    # 再恢复同一批是幂等的
    again = await client.post(
        "/api/sessions/hidden/restore",
        json={"session_ids": ["sess_b1", "sess_b2"]},
    )
    assert again.status_code == 200
    assert again.json() == {
        "restored": 0,
        "requested": 2,
        "items": [
            {"session_id": "sess_b1", "restored": False},
            {"session_id": "sess_b2", "restored": False},
        ],
    }

    # 空列表、超过 50 个、空字符串 id 都是 422
    for payload in (
        {"session_ids": []},
        {"session_ids": [f"sess_{index}" for index in range(51)]},
        {"session_ids": [""]},
    ):
        bad = await client.post("/api/sessions/hidden/restore", json=payload)
        assert bad.status_code == 422


async def test_hide_sessions_batch(client: AsyncClient, mem_store: InMemoryRunStore) -> None:
    await _run(mem_store, "sess_hide_a", "打印机离线")
    await _run(mem_store, "sess_hide_b", "VPN 掉线")
    await _run(mem_store, "sess_other", "别人的问题", user_id="u_205")
    assert (await client.post("/api/sessions/sess_hide_a/pin")).status_code == 204

    res = await client.post(
        "/api/sessions/hide",
        json={
            "session_ids": [
                "sess_hide_a",
                "sess_hide_a",
                "sess_hide_b",
                "sess_missing",
                "sess_other",
            ]
        },
    )
    assert res.status_code == 200
    assert res.json() == {
        "hidden": 2,
        "requested": 4,
        "items": [
            {"session_id": "sess_hide_a", "hidden": True},
            {"session_id": "sess_hide_b", "hidden": True},
            {"session_id": "sess_missing", "hidden": False},
            {"session_id": "sess_other", "hidden": False},
        ],
    }
    assert (await client.get("/api/sessions")).json()["items"] == []
    hidden_items = (await client.get("/api/sessions/hidden")).json()["items"]
    hidden_by_id = {item["session_id"]: item for item in hidden_items}
    assert set(hidden_by_id) == {"sess_hide_a", "sess_hide_b"}
    assert hidden_by_id["sess_hide_a"]["was_pinned"] is True
    assert hidden_by_id["sess_hide_b"]["was_pinned"] is False
    # 隐藏清置顶：置顶端点返回 404，且恢复后不回到顶部
    assert (await client.post("/api/sessions/sess_hide_a/pin")).status_code == 404

    # 重复移除幂等；已移除的 id 仍算 hidden=true
    again = await client.post("/api/sessions/hide", json={"session_ids": ["sess_hide_a"]})
    assert again.status_code == 200
    assert again.json() == {
        "hidden": 1,
        "requested": 1,
        "items": [{"session_id": "sess_hide_a", "hidden": True}],
    }

    # 空列表、超过 50 个、空字符串 id 都是 422
    for payload in (
        {"session_ids": []},
        {"session_ids": [f"sess_{index}" for index in range(51)]},
        {"session_ids": [""]},
    ):
        bad = await client.post("/api/sessions/hide", json=payload)
        assert bad.status_code == 422


async def test_hide_session_is_scoped_and_reports_database_failure(
    client: AsyncClient, mem_store: InMemoryRunStore
) -> None:
    await _run(mem_store, "sess_other", "别人的问题", user_id="u_205")

    assert (await client.delete("/api/sessions/sess_missing")).status_code == 404
    assert (await client.delete("/api/sessions/sess_other")).status_code == 404

    mem_store.hide_session = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]
    res = await client.delete("/api/sessions/sess_any")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"

    mem_store.list_hidden_sessions = AsyncMock(  # type: ignore[method-assign]
        side_effect=SQLAlchemyError("boom")
    )
    res = await client.get("/api/sessions/hidden")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"

    mem_store.unhide_session = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]
    res = await client.delete("/api/sessions/sess_any/hidden")
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"

    mem_store.unhide_sessions = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]
    res = await client.post("/api/sessions/hidden/restore", json={"session_ids": ["sess_any"]})
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"

    mem_store.hide_sessions = AsyncMock(side_effect=SQLAlchemyError("boom"))  # type: ignore[method-assign]
    res = await client.post("/api/sessions/hide", json={"session_ids": ["sess_any"]})
    assert res.status_code == 503
    assert res.json()["code"] == "DATABASE_UNAVAILABLE"
