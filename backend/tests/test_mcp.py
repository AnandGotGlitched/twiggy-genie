"""Integration tests for the Remote Streamable HTTP MCP server at /mcp."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

import backend.database as db_module
import backend.seed as seed_module
from backend.main import app
from backend.models import Base, Dish, Restaurant


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def mcp_server_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Start FastAPI + /mcp on an ephemeral localhost port with an isolated seeded DB."""
    db_path: Path = tmp_path_factory.mktemp("mcp_db") / "test_mcp.db"
    test_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(test_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    db_module.engine = test_engine
    db_module.SessionLocal = TestSessionLocal
    seed_module.SessionLocal = TestSessionLocal

    Base.metadata.create_all(bind=test_engine)
    seed_module.seed_database()

    port = _get_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        raise RuntimeError("Uvicorn test server failed to start in time")

    yield base_url

    server.should_exit = True
    thread.join(timeout=5.0)


def _find_open_veg_dish_id() -> str:
    with db_module.SessionLocal() as db:
        dish = db.scalar(
            select(Dish)
            .join(Restaurant)
            .where(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        )
        assert dish is not None
        return dish.id


def _parse_tool_json(result: Any) -> dict[str, Any]:
    is_err = getattr(result, "is_error", getattr(result, "isError", False))
    assert not is_err, f"Unexpected MCP tool error: {result.content}"
    structured = getattr(result, "structured_content", getattr(result, "structuredContent", None))
    if structured is not None:
        return structured
    text_parts = [c.text for c in result.content if getattr(c, "text", None)]
    return json.loads("\n".join(text_parts))


def test_mcp_unauthenticated_returns_401(mcp_server_url: str) -> None:
    r_missing = httpx.post(f"{mcp_server_url}/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r_missing.status_code == 401

    r_bad = httpx.post(
        f"{mcp_server_url}/mcp/",
        headers={"Authorization": "Bearer invalid-token-xyz"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    )
    assert r_bad.status_code == 401


def test_mcp_tools_and_order_flow(mcp_server_url: str) -> None:
    # Mint isolated eval token via REST endpoint
    resp = httpx.post(
        f"{mcp_server_url}/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    assert resp.status_code == 200
    token = resp.json()["token"]
    dish_id = _find_open_veg_dish_id()

    async def _run_mcp_checks() -> None:
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"},
            timeout=10.0,
        ) as http_client:
            async with streamable_http_client(
                f"{mcp_server_url}/mcp/",
                http_client=http_client,
            ) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()

                    tools_resp = await session.list_tools()
                    tool_names = {t.name for t in tools_resp.tools}
                    expected_tools = {
                        "search_restaurants",
                        "get_menu",
                        "add_to_cart",
                        "view_cart",
                        "preview_order",
                        "place_order",
                        "track_order",
                        "cancel_order",
                    }
                    assert tool_names == expected_tools

                    # Ensure user_id is never accepted as a tool argument
                    for tool in tools_resp.tools:
                        schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", {})
                        props = schema.get("properties", {})
                        assert "user_id" not in props

                    # place_order must fail with a fake confirmation_id
                    bad_place = await session.call_tool(
                        "place_order",
                        {"confirmation_id": "00000000-0000-0000-0000-000000000000"},
                    )
                    assert getattr(bad_place, "is_error", getattr(bad_place, "isError", False)) is True

                    # Valid flow: add_to_cart -> preview_order -> place_order -> track_order
                    cart_res = _parse_tool_json(
                        await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1})
                    )
                    assert len(cart_res["items"]) == 1
                    assert cart_res["items"][0]["dish_id"] == dish_id

                    preview_res = _parse_tool_json(await session.call_tool("preview_order", {}))
                    conf_id = preview_res["confirmation_id"]
                    assert conf_id
                    assert "requires_high_value_confirm" in preview_res

                    order_res = _parse_tool_json(
                        await session.call_tool(
                            "place_order",
                            {"confirmation_id": conf_id, "confirm_high_value": False},
                        )
                    )
                    assert order_res["status"] == "PLACED"

                    tracked_res = _parse_tool_json(
                        await session.call_tool("track_order", {"order_id": order_res["id"]})
                    )
                    assert tracked_res["id"] == order_res["id"]

    asyncio.run(_run_mcp_checks())
