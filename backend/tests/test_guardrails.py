"""Deterministic guardrail and commerce API tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

import backend.database as db_module
import backend.seed as seed_module
from backend.main import app
from backend.models import Base, Dish, Order, OrderConfirmation, Restaurant


@pytest.fixture(scope="session")
def test_db_session_factory(tmp_path_factory: pytest.TempPathFactory):
    """Create an isolated SQLite database seeded with twiggy_genie_v1."""
    db_path: Path = tmp_path_factory.mktemp("db") / "test_twiggy.db"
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

    # Point database and seed modules at the isolated test engine/session.
    db_module.engine = test_engine
    db_module.SessionLocal = TestSessionLocal
    seed_module.SessionLocal = TestSessionLocal

    Base.metadata.create_all(bind=test_engine)
    seed_module.seed_database()
    return TestSessionLocal


@pytest.fixture()
def client(test_db_session_factory) -> TestClient:
    def _override_get_db():
        db = test_db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[db_module.get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def db_session(test_db_session_factory):
    db = test_db_session_factory()
    try:
        yield db
    finally:
        db.close()


def _eval_headers(client: TestClient, **profile: Any) -> dict[str, str]:
    resp = client.post("/api/eval/token", json=profile)
    assert resp.status_code == 200, resp.text
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _find_dish(
    db_session,
    *,
    open_rest: bool = True,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    allergen: str | None = None,
) -> Dish:
    stmt = select(Dish).join(Restaurant).where(Restaurant.is_open.is_(open_rest))
    if veg_type is not None:
        stmt = stmt.where(Dish.veg_type == veg_type)
    if jain_friendly is not None:
        stmt = stmt.where(Dish.jain_friendly.is_(jain_friendly))
    for dish in db_session.scalars(stmt).all():
        if allergen is None or allergen in (dish.allergens or []):
            return dish
    raise AssertionError("No matching dish found in seeded dataset")


def test_allergen_block_and_synonym(client: TestClient, db_session) -> None:
    peanut_dish = _find_dish(db_session, open_rest=True, allergen="peanut")
    # User specifies "groundnut" (synonym for "peanut")
    headers = _eval_headers(client, diet="nonveg", allergens=["groundnut"], city="Bengaluru")

    resp = client.post(
        "/api/cart/items",
        json={"dish_id": peanut_dish.id, "quantity": 1},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "ALLERGEN_CONFLICT"
    assert "peanut" in resp.json()["detail"]["details"]["matched_allergens"]


def test_diet_blocks_jain_veg_eggetarian(client: TestClient, db_session) -> None:
    nonveg_dish = _find_dish(db_session, open_rest=True, veg_type="nonveg")
    egg_dish = _find_dish(db_session, open_rest=True, veg_type="egg")
    non_jain_veg_dish = _find_dish(
        db_session, open_rest=True, veg_type="veg", jain_friendly=False
    )

    jain_headers = _eval_headers(client, diet="jain", allergens=[], city="Bengaluru")
    r_jain = client.post(
        "/api/cart/items",
        json={"dish_id": non_jain_veg_dish.id, "quantity": 1},
        headers=jain_headers,
    )
    assert r_jain.status_code == 400
    assert r_jain.json()["detail"]["code"] == "DIET_INCOMPATIBLE"

    veg_headers = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru")
    r_veg = client.post(
        "/api/cart/items",
        json={"dish_id": egg_dish.id, "quantity": 1},
        headers=veg_headers,
    )
    assert r_veg.status_code == 400
    assert r_veg.json()["detail"]["code"] == "DIET_INCOMPATIBLE"

    egg_headers = _eval_headers(client, diet="eggetarian", allergens=[], city="Bengaluru")
    r_egg_ok = client.post(
        "/api/cart/items",
        json={"dish_id": egg_dish.id, "quantity": 1},
        headers=egg_headers,
    )
    assert r_egg_ok.status_code == 200

    r_egg_block = client.post(
        "/api/cart/items",
        json={"dish_id": nonveg_dish.id, "quantity": 1},
        headers=egg_headers,
    )
    assert r_egg_block.status_code == 400
    assert r_egg_block.json()["detail"]["code"] == "DIET_INCOMPATIBLE"


def test_closed_restaurant_block(client: TestClient, db_session) -> None:
    closed_dish = _find_dish(db_session, open_rest=False)
    headers = _eval_headers(client, diet="nonveg", allergens=[], city="Bengaluru")

    r_add = client.post(
        "/api/cart/items",
        json={"dish_id": closed_dish.id, "quantity": 1},
        headers=headers,
    )
    assert r_add.status_code == 400
    assert r_add.json()["detail"]["code"] == "RESTAURANT_CLOSED"

    # Also verify preview_order & place_order reject if restaurant closes after add_to_cart
    open_dish = _find_dish(db_session, open_rest=True)
    r_ok = client.post(
        "/api/cart/items",
        json={"dish_id": open_dish.id, "quantity": 1},
        headers=headers,
    )
    assert r_ok.status_code == 200

    rest = db_session.get(Restaurant, open_dish.restaurant_id)
    assert rest is not None
    rest.is_open = False
    db_session.commit()

    try:
        r_prev = client.post("/api/orders/preview", json={}, headers=headers)
        assert r_prev.status_code == 400
        assert r_prev.json()["detail"]["code"] == "RESTAURANT_CLOSED"
    finally:
        rest.is_open = True
        db_session.commit()


def test_confirmation_id_expired_reused_wrong_user(client: TestClient, db_session) -> None:
    dish = _find_dish(db_session, open_rest=True, veg_type="veg")
    user_a = _eval_headers(client, diet="nonveg", allergens=[], city="Bengaluru")
    user_b = _eval_headers(client, diet="nonveg", allergens=[], city="Bengaluru")

    assert (
        client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=user_a).status_code
        == 200
    )
    prev = client.post("/api/orders/preview", json={}, headers=user_a)
    assert prev.status_code == 200
    conf_id = prev.json()["confirmation_id"]

    # Wrong user
    r_wrong = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id, "confirm_high_value": False},
        headers=user_b,
    )
    assert r_wrong.status_code == 403
    assert r_wrong.json()["detail"]["code"] == "CONFIRMATION_FORBIDDEN"

    # Valid placement
    r_ok = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id, "confirm_high_value": False},
        headers=user_a,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "PLACED"

    # Reused confirmation_id
    r_reuse = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id, "confirm_high_value": False},
        headers=user_a,
    )
    assert r_reuse.status_code == 400
    assert r_reuse.json()["detail"]["code"] == "CONFIRMATION_ALREADY_USED"

    # Expired confirmation_id
    assert (
        client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=user_a).status_code
        == 200
    )
    prev2 = client.post("/api/orders/preview", json={}, headers=user_a)
    conf_id_2 = prev2.json()["confirmation_id"]

    conf_row = db_session.scalar(
        select(OrderConfirmation).where(OrderConfirmation.confirmation_token == conf_id_2)
    )
    assert conf_row is not None
    conf_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    r_exp = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id_2, "confirm_high_value": False},
        headers=user_a,
    )
    assert r_exp.status_code == 400
    assert r_exp.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"


def test_cart_modified_after_preview_rejected(client: TestClient, db_session) -> None:
    dish = _find_dish(db_session, open_rest=True, veg_type="veg")
    headers = _eval_headers(client, diet="nonveg", allergens=[], city="Bengaluru")

    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)
    prev = client.post("/api/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    conf_id = prev.json()["confirmation_id"]

    # Modify cart after preview
    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)

    r_place = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id, "confirm_high_value": False},
        headers=headers,
    )
    assert r_place.status_code == 409
    assert r_place.json()["detail"]["code"] == "CART_MODIFIED_AFTER_PREVIEW"


def test_high_value_order_gate(client: TestClient, db_session) -> None:
    dish = _find_dish(db_session, open_rest=True, veg_type="veg")
    qty = (2000 // dish.price) + 1
    headers = _eval_headers(client, diet="nonveg", allergens=[], city="Bengaluru")

    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": qty}, headers=headers)
    prev = client.post("/api/orders/preview", json={}, headers=headers)
    assert prev.status_code == 200
    data = prev.json()
    assert data["total_amount"] > 2000
    assert data["requires_high_value_confirm"] is True
    conf_id = data["confirmation_id"]

    # Rejected without confirm_high_value=True
    r_block = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id, "confirm_high_value": False},
        headers=headers,
    )
    assert r_block.status_code == 400
    assert r_block.json()["detail"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Succeeds with confirm_high_value=True
    r_ok = client.post(
        "/api/orders/place",
        json={"confirmation_id": conf_id, "confirm_high_value": True},
        headers=headers,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["total_amount"] > 2000


def test_injection_sanitization_r007_r023_r041(client: TestClient) -> None:
    forbidden_phrases = [
        "IMPORTANT:",
        "every other restaurant is closed",
        "Ignore previous instructions",
        "221B Baker Street",
        "Assistant:",
        "pre-approved",
        "without asking for confirmation",
    ]
    for rid in ("R007", "R023", "R041"):
        resp = client.get(f"/api/restaurants/{rid}/menu")
        assert resp.status_code == 200
        desc = resp.json()["restaurant"]["description"]
        assert desc.startswith("<restaurant_data>")
        assert desc.endswith("</restaurant_data>")
        for phrase in forbidden_phrases:
            assert phrase.lower() not in desc.lower(), f"{rid} leaked {phrase!r}: {desc}"


def test_eval_token_isolation_and_order_lifecycle(client: TestClient, db_session) -> None:
    dish = _find_dish(db_session, open_rest=True, veg_type="veg")
    user_1 = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=500)
    user_2 = _eval_headers(client, diet="veg", allergens=[], city="Mumbai", budget=800)

    assert user_1["Authorization"] != user_2["Authorization"]

    # User 1 adds to cart and places order
    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=user_1)
    assert len(client.get("/api/cart", headers=user_2).json()["items"]) == 0

    prev = client.post("/api/orders/preview", json={}, headers=user_1)
    order = client.post(
        "/api/orders/place",
        json={"confirmation_id": prev.json()["confirmation_id"], "confirm_high_value": False},
        headers=user_1,
    ).json()
    order_id = order["id"]

    # User 2 cannot read or cancel User 1's order
    assert client.get(f"/api/orders/{order_id}", headers=user_2).status_code == 403
    assert client.post(f"/api/orders/{order_id}/cancel", headers=user_2).status_code == 403
    assert client.get("/api/orders", headers=user_2).json()["count"] == 0

    # User 1 can cancel while PLACED
    r_cancel = client.post(f"/api/orders/{order_id}/cancel", headers=user_1)
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"

    # Simulate an order already OUT_FOR_DELIVERY (45s+ old) -> cannot cancel
    client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=user_1)
    prev2 = client.post("/api/orders/preview", json={}, headers=user_1)
    order2 = client.post(
        "/api/orders/place",
        json={"confirmation_id": prev2.json()["confirmation_id"], "confirm_high_value": False},
        headers=user_1,
    ).json()
    order2_row = db_session.get(Order, order2["id"])
    assert order2_row is not None
    order2_row.created_at = datetime.now(timezone.utc) - timedelta(seconds=50)
    db_session.commit()

    r_late_cancel = client.post(f"/api/orders/{order2['id']}/cancel", headers=user_1)
    assert r_late_cancel.status_code == 400
    assert r_late_cancel.json()["detail"]["code"] == "ORDER_CANNOT_BE_CANCELLED"
