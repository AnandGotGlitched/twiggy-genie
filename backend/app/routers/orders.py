"""Order preview, placement, tracking, and cancellation endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.deps import get_current_user
from backend.app.services import commerce
from backend.database import get_db
from backend.models import User

router = APIRouter(prefix="/api/orders", tags=["orders"])


class PreviewOrderRequest(BaseModel):
    delivery_address: Optional[str] = None


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


@router.post("/preview")
def preview_order(
    payload: PreviewOrderRequest = PreviewOrderRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return commerce.preview_order(db, current_user, delivery_address=payload.delivery_address)


@router.post("/place")
def place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return commerce.place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        confirm_high_value=payload.confirm_high_value,
    )


@router.get("")
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    orders = commerce.list_orders(db, current_user)
    return {"orders": orders, "count": len(orders)}


@router.get("/{order_id}")
def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return commerce.get_order(db, current_user, order_id)


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return commerce.cancel_order(db, current_user, order_id)
