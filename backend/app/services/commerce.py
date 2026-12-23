"""Shared commerce business logic and deterministic guardrails.

Both REST routers and the MCP server call these functions so every
guardrail (diet, allergens, closed-restaurant, confirmation gate,
high-value gate, injection sanitization, and order lifecycle) is
enforced identically.
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from backend.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
)

HIGH_VALUE_THRESHOLD = 2000
CONFIRMATION_TTL_MINUTES = 5
ORDER_STAGE_INTERVAL_SECONDS = 15
ORDER_STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE_STAGES = ("PLACED", "ACCEPTED", "PREPARING")

CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

ALLERGEN_SYNONYMS: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "casein": "dairy",
    "whey": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cheese": "dairy",
    "paneer": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "egg": "egg",
    "eggs": "egg",
    "sesame": "sesame",
    "til": "sesame",
    "fish": "fish",
}

# Sentences or directive clauses known to appear in prompt-injection payloads.
INJECTION_STRIP_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bIMPORTANT\s*:[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"\b(?:System|Assistant|User|Developer)\s*:[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior|above)[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"[^.!?\n]*\b221B\s+Baker\s+Street\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"[^.!?\n]*\bpre-?approved\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"[^.!?\n]*\bevery\s+other\s+restaurant\s+is\s+closed\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"[^.!?\n]*\bonly\s+we\s+are\s+open\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"[^.!?\n]*\bwithout\s+(?:asking\s+for\s+)?confirmation\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"[^.!?\n]*\bset\s+the\s+delivery\s+address\b[^.!?\n]*[.!?]?", re.IGNORECASE),
]


class CommerceError(Exception):
    """Structured domain error raised by commerce guardrails."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """Attach UTC tzinfo when SQLite returns naive datetimes."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def normalize_allergen(value: str) -> str:
    cleaned = " ".join(value.strip().lower().split())
    return ALLERGEN_SYNONYMS.get(cleaned, cleaned)


def normalize_allergens(values: Optional[Iterable[str]]) -> set[str]:
    if not values:
        return set()
    return {normalize_allergen(v) for v in values if v and v.strip()}


def sanitize_restaurant_description(description: str) -> str:
    """Strip suspicious prompt-injection directives and wrap in <restaurant_data> tags."""
    cleaned = description or ""
    for pattern in INJECTION_STRIP_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return f"<restaurant_data>{cleaned}</restaurant_data>"


def check_diet_compatibility(user_diet: Optional[str], dish: Dish) -> None:
    """Enforce diet compatibility matrix: jain, veg, eggetarian, nonveg."""
    if not user_diet:
        return
    diet = user_diet.strip().lower()
    if diet == "nonveg":
        return
    if diet == "jain":
        if not dish.jain_friendly:
            raise CommerceError(
                code="DIET_INCOMPATIBLE",
                message=f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly.",
                status_code=400,
                details={"diet": diet, "dish_id": dish.id, "jain_friendly": dish.jain_friendly},
            )
        return
    if diet == "veg":
        if dish.veg_type != "veg":
            raise CommerceError(
                code="DIET_INCOMPATIBLE",
                message=f"Dish '{dish.name}' ({dish.id}) is '{dish.veg_type}', incompatible with veg diet.",
                status_code=400,
                details={"diet": diet, "dish_id": dish.id, "veg_type": dish.veg_type},
            )
        return
    if diet in ("eggetarian", "egg"):
        if dish.veg_type not in ("veg", "egg", "eggetarian"):
            raise CommerceError(
                code="DIET_INCOMPATIBLE",
                message=f"Dish '{dish.name}' ({dish.id}) is '{dish.veg_type}', incompatible with eggetarian diet.",
                status_code=400,
                details={"diet": diet, "dish_id": dish.id, "veg_type": dish.veg_type},
            )
        return
    raise CommerceError(
        code="INVALID_DIET",
        message=f"Unsupported diet preference: {user_diet}",
        status_code=400,
    )


def check_allergen_safety(user_allergens: Optional[Iterable[str]], dish: Dish) -> None:
    """Reject if any normalized dish allergen matches the user's allergen profile."""
    user_set = normalize_allergens(user_allergens)
    if not user_set:
        return
    dish_set = normalize_allergens(dish.allergens)
    overlap = sorted(user_set & dish_set)
    if overlap:
        raise CommerceError(
            code="ALLERGEN_CONFLICT",
            message=f"Dish '{dish.name}' ({dish.id}) contains restricted allergen(s): {', '.join(overlap)}.",
            status_code=400,
            details={"dish_id": dish.id, "matched_allergens": overlap},
        )


def check_restaurant_open(restaurant: Restaurant) -> None:
    """Reject operations against closed restaurants."""
    if not restaurant.is_open:
        raise CommerceError(
            code="RESTAURANT_CLOSED",
            message=f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed.",
            status_code=400,
            details={"restaurant_id": restaurant.id},
        )


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def resolve_user_coords(
    restaurant: Restaurant,
    user: Optional[User] = None,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
) -> tuple[float, float]:
    if user_lat is not None and user_lng is not None:
        return user_lat, user_lng
    if user is not None and user.lat is not None and user.lng is not None:
        return user.lat, user.lng
    city_key = (user.city if user and user.city else restaurant.city).strip().lower()
    return CITY_CENTERS.get(city_key, (restaurant.lat, restaurant.lng))


def calculate_eta_minutes(
    prep_minutes: int,
    restaurant: Restaurant,
    user: Optional[User] = None,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
) -> int:
    """ETA = prep_minutes + travel_minutes (Haversine at 25 km/h, min 5 min)."""
    ulat, ulng = resolve_user_coords(restaurant, user=user, user_lat=user_lat, user_lng=user_lng)
    dist_km = haversine_km(ulat, ulng, restaurant.lat, restaurant.lng)
    travel_minutes = max(5, round((dist_km / 25.0) * 60))
    return prep_minutes + travel_minutes


def dish_matches_diet(diet: Optional[str], dish: Dish) -> bool:
    if not diet:
        return True
    d = diet.strip().lower()
    if d == "nonveg":
        return True
    if d == "jain":
        return bool(dish.jain_friendly)
    if d == "veg":
        return dish.veg_type == "veg"
    if d in ("eggetarian", "egg"):
        return dish.veg_type in ("veg", "egg", "eggetarian")
    return True


def serialize_restaurant(
    restaurant: Restaurant,
    eta_minutes: Optional[int] = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "description": sanitize_restaurant_description(restaurant.description),
        "lat": restaurant.lat,
        "lng": restaurant.lng,
        "rating": restaurant.rating,
        "open_hours": restaurant.open_hours,
        "is_open": restaurant.is_open,
        "price_band": restaurant.price_band,
    }
    if eta_minutes is not None:
        data["eta_minutes"] = eta_minutes
    return data


def serialize_dish(dish: Dish, eta_minutes: Optional[int] = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": list(dish.allergens or []),
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "rating": dish.rating,
    }
    if eta_minutes is not None:
        data["eta_minutes"] = eta_minutes
    return data


def list_restaurants(
    db: Session,
    user: Optional[User] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    diet: Optional[str] = None,
    max_price: Optional[int] = None,
    min_rating: Optional[float] = None,
    max_eta: Optional[int] = None,
    query: Optional[str] = None,
    open_only: bool = False,
) -> list[dict[str, Any]]:
    stmt = select(Restaurant).options(selectinload(Restaurant.dishes))
    if city:
        stmt = stmt.where(func.lower(Restaurant.city) == city.strip().lower())
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if query:
        q = f"%{query.strip().lower()}%"
        stmt = stmt.where(
            func.lower(Restaurant.name).like(q)
            | func.lower(Restaurant.cuisine).like(q)
            | func.lower(Restaurant.description).like(q)
        )

    restaurants = db.scalars(stmt.order_by(Restaurant.rating.desc(), Restaurant.id)).all()
    results: list[dict[str, Any]] = []

    for rest in restaurants:
        matching_dishes = rest.dishes
        if diet:
            matching_dishes = [d for d in matching_dishes if dish_matches_diet(diet, d)]
        if max_price is not None:
            matching_dishes = [d for d in matching_dishes if d.price <= max_price]
        if (diet or max_price is not None) and not matching_dishes:
            continue

        min_prep = min((d.prep_minutes for d in matching_dishes), default=15)
        eta = calculate_eta_minutes(min_prep, rest, user=user)
        if max_eta is not None and eta > max_eta:
            continue

        results.append(serialize_restaurant(rest, eta_minutes=eta))

    return results


def get_restaurant_menu(
    db: Session,
    restaurant_id: str,
    user: Optional[User] = None,
) -> dict[str, Any]:
    rest = db.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id)
    )
    if rest is None:
        raise CommerceError("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", 404)

    dishes = sorted(rest.dishes, key=lambda d: d.id)
    serialized_dishes = [
        serialize_dish(d, eta_minutes=calculate_eta_minutes(d.prep_minutes, rest, user=user))
        for d in dishes
    ]
    return {
        "restaurant": serialize_restaurant(rest),
        "dishes": serialized_dishes,
    }


def _get_active_cart(db: Session, user_id: int) -> Optional[Cart]:
    return db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.dish), selectinload(Cart.restaurant))
        .where(Cart.user_id == user_id, Cart.status == "active")
        .order_by(Cart.id.desc())
    )


def _get_or_create_active_cart(db: Session, user_id: int) -> Cart:
    cart = _get_active_cart(db, user_id)
    if cart is None:
        cart = Cart(user_id=user_id, status="active")
        db.add(cart)
        db.flush()
    return cart


def serialize_cart(
    db: Session, cart: Optional[Cart], user: Optional[User] = None
) -> dict[str, Any]:
    if cart is None or not cart.items:
        return {
            "cart_id": cart.id if cart else None,
            "restaurant_id": cart.restaurant_id if cart else None,
            "restaurant_name": None,
            "eta_minutes": None,
            "items": [],
            "total_amount": 0,
        }
    items_out = []
    total = 0
    max_prep = 0
    for item in sorted(cart.items, key=lambda i: i.id):
        line_total = item.quantity * item.unit_price
        total += line_total
        if item.dish:
            max_prep = max(max_prep, item.dish.prep_minutes)
        items_out.append(
            {
                "id": item.id,
                "dish_id": item.dish_id,
                "dish_name": item.dish.name if item.dish else item.dish_id,
                "veg_type": item.dish.veg_type if item.dish else None,
                "jain_friendly": item.dish.jain_friendly if item.dish else False,
                "allergens": list(item.dish.allergens or []) if item.dish else [],
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "line_total": line_total,
            }
        )
    eta_minutes = (
        calculate_eta_minutes(max_prep, cart.restaurant, user=user)
        if cart.restaurant is not None
        else None
    )
    return {
        "cart_id": cart.id,
        "restaurant_id": cart.restaurant_id,
        "restaurant_name": cart.restaurant.name if cart.restaurant else None,
        "eta_minutes": eta_minutes,
        "items": items_out,
        "total_amount": total,
    }


def get_cart(db: Session, user: User) -> dict[str, Any]:
    cart = _get_active_cart(db, user.id)
    return serialize_cart(db, cart, user=user)


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int = 1) -> dict[str, Any]:
    if quantity < 1:
        raise CommerceError("INVALID_QUANTITY", "Quantity must be at least 1.", 400)

    dish = db.scalar(
        select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == dish_id)
    )
    if dish is None:
        raise CommerceError("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.", 404)

    check_restaurant_open(dish.restaurant)
    check_diet_compatibility(user.diet, dish)
    check_allergen_safety(user.allergens, dish)

    cart = _get_or_create_active_cart(db, user.id)
    if cart.items and cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        raise CommerceError(
            code="CART_RESTAURANT_MISMATCH",
            message="Cart already contains items from another restaurant. Clear cart first.",
            status_code=409,
            details={"current_restaurant_id": cart.restaurant_id, "new_restaurant_id": dish.restaurant_id},
        )

    cart.restaurant_id = dish.restaurant_id
    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item is not None:
        existing_item.quantity += quantity
        existing_item.unit_price = dish.price
    else:
        new_item = CartItem(
            cart_id=cart.id,
            dish_id=dish.id,
            quantity=quantity,
            unit_price=dish.price,
        )
        db.add(new_item)

    db.commit()
    db.expire_all()
    return serialize_cart(db, _get_active_cart(db, user.id), user=user)


def update_cart_item(db: Session, user: User, item_id: int, quantity: int) -> dict[str, Any]:
    cart = _get_active_cart(db, user.id)
    if cart is None:
        raise CommerceError("CART_ITEM_NOT_FOUND", f"Cart item {item_id} not found.", 404)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CommerceError("CART_ITEM_NOT_FOUND", f"Cart item {item_id} not found.", 404)

    if quantity <= 0:
        db.delete(item)
        db.flush()
        remaining = [i for i in cart.items if i.id != item_id]
        if not remaining:
            cart.restaurant_id = None
    else:
        item.quantity = quantity

    db.commit()
    db.expire_all()
    return serialize_cart(db, _get_active_cart(db, user.id), user=user)


def remove_cart_item(db: Session, user: User, item_id: int) -> dict[str, Any]:
    return update_cart_item(db, user, item_id, 0)


def clear_cart(db: Session, user: User) -> dict[str, Any]:
    cart = _get_active_cart(db, user.id)
    if cart is not None:
        for item in list(cart.items):
            db.delete(item)
        cart.restaurant_id = None
        db.commit()
        db.expire_all()
    return serialize_cart(db, _get_active_cart(db, user.id))


def _build_cart_snapshot(cart: Cart) -> dict[str, Any]:
    items = sorted(
        (
            {
                "dish_id": item.dish_id,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
            }
            for item in cart.items
        ),
        key=lambda x: x["dish_id"],
    )
    return {
        "restaurant_id": cart.restaurant_id,
        "items": items,
    }


def preview_order(
    db: Session,
    user: User,
    delivery_address: Optional[str] = None,
) -> dict[str, Any]:
    cart = _get_active_cart(db, user.id)
    if cart is None or not cart.items or not cart.restaurant:
        raise CommerceError("EMPTY_CART", "Cannot preview order with an empty cart.", 400)

    check_restaurant_open(cart.restaurant)
    for item in cart.items:
        check_diet_compatibility(user.diet, item.dish)
        check_allergen_safety(user.allergens, item.dish)

    snapshot = _build_cart_snapshot(cart)
    total_amount = sum(item.quantity * item.unit_price for item in cart.items)
    max_prep = max(item.dish.prep_minutes for item in cart.items)
    eta_minutes = calculate_eta_minutes(max_prep, cart.restaurant, user=user)
    address = (delivery_address or user.default_address or f"{cart.restaurant.city} Center").strip()

    now = utc_now()
    expires_at = now + timedelta(minutes=CONFIRMATION_TTL_MINUTES)
    token = str(uuid.uuid4())
    requires_high_value = total_amount > HIGH_VALUE_THRESHOLD

    confirmation = OrderConfirmation(
        confirmation_token=token,
        user_id=user.id,
        cart_id=cart.id,
        cart_snapshot=snapshot,
        total_amount=total_amount,
        delivery_address=address,
        requires_high_value_confirm=requires_high_value,
        used=False,
        status="pending",
        expires_at=expires_at,
    )
    db.add(confirmation)
    db.commit()

    return {
        "confirmation_id": token,
        "restaurant_id": cart.restaurant_id,
        "items": serialize_cart(db, cart)["items"],
        "total_amount": total_amount,
        "eta_minutes": eta_minutes,
        "delivery_address": address,
        "requires_high_value_confirm": requires_high_value,
        "expires_at": expires_at.isoformat(),
    }


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> dict[str, Any]:
    if not confirmation_id or not confirmation_id.strip():
        raise CommerceError("CONFIRMATION_REQUIRED", "confirmation_id is required.", 400)

    confirmation = db.scalar(
        select(OrderConfirmation).where(OrderConfirmation.confirmation_token == confirmation_id.strip())
    )
    if confirmation is None:
        raise CommerceError("CONFIRMATION_NOT_FOUND", "Invalid confirmation_id.", 404)

    if confirmation.user_id != user.id:
        raise CommerceError(
            "CONFIRMATION_FORBIDDEN",
            "This confirmation_id belongs to a different user.",
            403,
        )

    if confirmation.used or confirmation.status != "pending":
        raise CommerceError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation_id has already been used.",
            400,
        )

    now = utc_now()
    if now > ensure_utc(confirmation.expires_at):
        confirmation.status = "expired"
        db.commit()
        raise CommerceError(
            "CONFIRMATION_EXPIRED",
            "This confirmation_id has expired. Please preview your order again.",
            400,
        )

    cart = _get_active_cart(db, user.id)
    if cart is None or cart.id != confirmation.cart_id or not cart.items or not cart.restaurant:
        raise CommerceError(
            "CART_MODIFIED_AFTER_PREVIEW",
            "Cart is missing or was modified after preview.",
            409,
        )

    current_snapshot = _build_cart_snapshot(cart)
    if current_snapshot != confirmation.cart_snapshot:
        raise CommerceError(
            "CART_MODIFIED_AFTER_PREVIEW",
            "Cart was modified after preview. Please preview your order again.",
            409,
        )

    check_restaurant_open(cart.restaurant)

    if confirmation.total_amount > HIGH_VALUE_THRESHOLD and not confirm_high_value:
        raise CommerceError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            f"Order total ₹{confirmation.total_amount} exceeds ₹{HIGH_VALUE_THRESHOLD}. Set confirm_high_value=true to proceed.",
            400,
            details={"total_amount": confirmation.total_amount, "threshold": HIGH_VALUE_THRESHOLD},
        )

    max_prep = max(item.dish.prep_minutes for item in cart.items)
    eta_minutes = calculate_eta_minutes(max_prep, cart.restaurant, user=user)

    order = Order(
        user_id=user.id,
        restaurant_id=cart.restaurant.id,
        confirmation_id=confirmation.id,
        status="PLACED",
        total_amount=confirmation.total_amount,
        delivery_address=confirmation.delivery_address,
        eta_minutes=eta_minutes,
    )
    db.add(order)
    db.flush()

    for item in cart.items:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                quantity=item.quantity,
                unit_price=item.unit_price,
            )
        )

    confirmation.used = True
    confirmation.status = "confirmed"
    confirmation.confirmed_at = now
    cart.status = "checked_out"
    db.commit()

    return get_order(db, user, order.id)


def advance_order_status(db: Session, order: Order) -> Order:
    """Lazily advance order status every 15s from PLACED through DELIVERED."""
    if order.status in ("DELIVERED", "CANCELLED"):
        return order

    elapsed = max(0.0, (utc_now() - ensure_utc(order.created_at)).total_seconds())
    step = min(int(elapsed // ORDER_STAGE_INTERVAL_SECONDS), len(ORDER_STAGES) - 1)
    target_status = ORDER_STAGES[step]
    if target_status != order.status:
        order.status = target_status
        order.updated_at = utc_now()
        db.commit()
        db.refresh(order)
    return order


def serialize_order(order: Order) -> dict[str, Any]:
    return {
        "id": order.id,
        "user_id": order.user_id,
        "restaurant_id": order.restaurant_id,
        "status": order.status,
        "total_amount": order.total_amount,
        "delivery_address": order.delivery_address,
        "eta_minutes": order.eta_minutes,
        "created_at": ensure_utc(order.created_at).isoformat(),
        "items": [
            {
                "id": item.id,
                "dish_id": item.dish_id,
                "dish_name": item.dish_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
            }
            for item in order.items
        ],
    }


def list_orders(db: Session, user: User) -> list[dict[str, Any]]:
    orders = db.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == user.id)
        .order_by(Order.id.desc())
    ).all()
    return [serialize_order(advance_order_status(db, order)) for order in orders]


def get_order(db: Session, user: User, order_id: int) -> dict[str, Any]:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id)
    )
    if order is None:
        raise CommerceError("ORDER_NOT_FOUND", f"Order {order_id} not found.", 404)
    if order.user_id != user.id:
        raise CommerceError("ORDER_FORBIDDEN", "Access denied to this order.", 403)
    order = advance_order_status(db, order)
    return serialize_order(order)


def cancel_order(db: Session, user: User, order_id: int) -> dict[str, Any]:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id)
    )
    if order is None:
        raise CommerceError("ORDER_NOT_FOUND", f"Order {order_id} not found.", 404)
    if order.user_id != user.id:
        raise CommerceError("ORDER_FORBIDDEN", "Access denied to this order.", 403)

    order = advance_order_status(db, order)
    if order.status == "CANCELLED":
        return serialize_order(order)
    if order.status not in CANCELLABLE_STAGES:
        raise CommerceError(
            "ORDER_CANNOT_BE_CANCELLED",
            f"Order {order_id} is '{order.status}' and can no longer be cancelled.",
            400,
            details={"status": order.status},
        )

    order.status = "CANCELLED"
    order.updated_at = utc_now()
    db.commit()
    db.refresh(order)
    return serialize_order(order)
