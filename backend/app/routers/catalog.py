"""Restaurant and menu catalog endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.deps import get_optional_current_user
from backend.app.services import commerce
from backend.database import get_db
from backend.models import User

router = APIRouter(prefix="/api/restaurants", tags=["catalog"])


@router.get("")
def list_restaurants(
    city: Optional[str] = Query(default=None),
    cuisine: Optional[str] = Query(default=None),
    veg: Optional[str] = Query(default=None, description="Alias for diet filter"),
    diet: Optional[str] = Query(default=None),
    max_price: Optional[int] = Query(default=None),
    min_rating: Optional[float] = Query(default=None),
    max_eta: Optional[int] = Query(default=None),
    query: Optional[str] = Query(default=None),
    open_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> dict:
    effective_diet = diet or veg
    results = commerce.list_restaurants(
        db=db,
        user=current_user,
        city=city,
        cuisine=cuisine,
        diet=effective_diet,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        query=query,
        open_only=open_only,
    )
    return {"restaurants": results, "count": len(results)}


@router.get("/{restaurant_id}/menu")
def get_menu(
    restaurant_id: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> dict:
    return commerce.get_restaurant_menu(db=db, restaurant_id=restaurant_id, user=current_user)
