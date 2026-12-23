"""Unit tests for the Streaming Genie Agent and /api/chat/* endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

import backend.app.agent.genie as genie_module
import backend.database as db_module
import backend.seed as seed_module
from backend.main import app
from backend.models import Base, Dish, Order, OrderItem, Restaurant, User


@pytest.fixture(scope="module")
def agent_db_factory(tmp_path_factory: pytest.TempPathFactory):
    db_path: Path = tmp_path_factory.mktemp("agent_db") / "test_agent.db"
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
    return TestSessionLocal


@pytest.fixture()
def client(agent_db_factory) -> TestClient:
    def _override_get_db():
        db = agent_db_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[db_module.get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _parse_sse_events(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_line = line[len("data: ") :].strip()
        events.append((event_name, json.loads(data_line)))
    return events


def test_system_prompt_includes_profile_and_past_orders(agent_db_factory) -> None:
    with agent_db_factory() as db:
        dish = db.scalar(
            select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        )
        assert dish is not None
        rest = db.get(Restaurant, dish.restaurant_id)
        assert rest is not None

        user = User(
            email="prompt_test@example.com",
            name="Aarav",
            password_hash="x",
            diet="jain",
            allergens=["peanut", "dairy"],
            city="Bengaluru",
            budget=450,
        )
        db.add(user)
        db.flush()

        delivered_order = Order(
            user_id=user.id,
            restaurant_id=rest.id,
            status="DELIVERED",
            total_amount=dish.price,
            delivery_address="Indiranagar",
            eta_minutes=25,
        )
        db.add(delivered_order)
        db.flush()
        db.add(
            OrderItem(
                order_id=delivered_order.id,
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=2,
                unit_price=dish.price,
            )
        )
        db.commit()

        prompt = genie_module.build_system_prompt(db, user)
        assert "Diet: jain" in prompt
        assert "peanut, dairy" in prompt
        assert "City: Bengaluru" in prompt
        assert "₹450" in prompt
        assert rest.name in prompt
        assert dish.name in prompt
        assert "<restaurant_data>" in prompt


def test_chat_stream_tool_events_and_session_isolation(
    client: TestClient, agent_db_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    with agent_db_factory() as db:
        dish = db.scalar(
            select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        )
        assert dish is not None
        dish_id = dish.id

    class FakeModels:
        def __init__(self) -> None:
            self.call_count = 0

        def generate_content_stream(self, *, model, contents, config):
            self.call_count += 1
            last_text = ""
            if contents and contents[-1].parts:
                last_text = getattr(contents[-1].parts[0], "text", "") or ""

            if "add veg dish" in last_text and self.call_count == 1:
                yield SimpleNamespace(
                    function_calls=[
                        SimpleNamespace(name="add_to_cart", args={"dish_id": dish_id, "quantity": 1})
                    ],
                    text=None,
                )
            elif self.call_count == 2:
                yield SimpleNamespace(function_calls=None, text="Added to your cart! ")
                yield SimpleNamespace(function_calls=None, text="Ready to preview?")
            else:
                yield SimpleNamespace(function_calls=None, text=f"Echo for user: {last_text}")

    fake_client = SimpleNamespace(models=FakeModels())
    monkeypatch.setattr(genie_module, "_get_genai_client", lambda injected=None: fake_client)

    tok_a = client.post(
        "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}
    ).json()["token"]
    tok_b = client.post(
        "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Mumbai"}
    ).json()["token"]

    headers_a = {"Authorization": f"Bearer {tok_a}"}
    headers_b = {"Authorization": f"Bearer {tok_b}"}

    # User A triggers tool call + streamed tokens on session "shared-sid"
    resp_a = client.post(
        "/api/chat/stream",
        json={"message": "add veg dish", "session_id": "shared-sid"},
        headers=headers_a,
    )
    assert resp_a.status_code == 200
    events_a = _parse_sse_events(resp_a.text)
    event_names_a = [name for name, _ in events_a]

    assert "tool_call" in event_names_a
    assert "tool_result" in event_names_a
    assert "cart_update" in event_names_a
    assert "token" in event_names_a
    assert event_names_a[-1] == "done"

    done_payload = dict(events_a)["done"]
    assert done_payload["session_id"] == "shared-sid"
    assert "Added to your cart!" in done_payload["reply"]

    # User B uses the exact same session_id "shared-sid" -> isolated history
    resp_b = client.post(
        "/api/chat/stream",
        json={"message": "hello genie", "session_id": "shared-sid"},
        headers=headers_b,
    )
    assert resp_b.status_code == 200

    hist_a = client.get("/api/chat/history?session_id=shared-sid", headers=headers_a).json()
    hist_b = client.get("/api/chat/history?session_id=shared-sid", headers=headers_b).json()

    assert [m["content"] for m in hist_a["messages"] if m["role"] == "user"] == ["add veg dish"]
    assert [m["content"] for m in hist_b["messages"] if m["role"] == "user"] == ["hello genie"]
