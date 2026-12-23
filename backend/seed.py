"""Idempotent database seed script for Twiggy Genie restaurants and dishes."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select

from backend.config import DATA_DIR, DATABASE_URL
from backend.database import SessionLocal, init_db
from backend.models import Dish, Restaurant


def _load_json(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def seed_database() -> dict[str, int]:
    """Load restaurants and dishes from data/twiggy_genie_v1/ idempotently."""
    init_db()

    restaurants_data = _load_json(DATA_DIR / "restaurants.json")
    dishes_data = _load_json(DATA_DIR / "dishes.json")

    rest_inserted = 0
    rest_updated = 0
    dish_inserted = 0
    dish_updated = 0

    with SessionLocal() as db:
        existing_restaurants = {
            r.id: r for r in db.scalars(select(Restaurant)).all()
        }
        for item in restaurants_data:
            existing = existing_restaurants.get(item["id"])
            if existing is None:
                db.add(Restaurant(**item))
                rest_inserted += 1
            else:
                for key, value in item.items():
                    if key != "id":
                        setattr(existing, key, value)
                rest_updated += 1

        db.flush()

        existing_dishes = {d.id: d for d in db.scalars(select(Dish)).all()}
        for item in dishes_data:
            existing = existing_dishes.get(item["id"])
            if existing is None:
                db.add(Dish(**item))
                dish_inserted += 1
            else:
                for key, value in item.items():
                    if key != "id":
                        setattr(existing, key, value)
                dish_updated += 1

        db.commit()

        total_restaurants = db.scalar(select(func.count()).select_from(Restaurant)) or 0
        total_dishes = db.scalar(select(func.count()).select_from(Dish)) or 0

    return {
        "restaurants_inserted": rest_inserted,
        "restaurants_updated": rest_updated,
        "restaurants_total": total_restaurants,
        "dishes_inserted": dish_inserted,
        "dishes_updated": dish_updated,
        "dishes_total": total_dishes,
    }


def main() -> None:
    stats = seed_database()
    scheme = DATABASE_URL.split("://", 1)[0] if "://" in DATABASE_URL else "unknown"
    print(f"Database backend: {scheme}")
    print(
        f"Restaurants -> inserted: {stats['restaurants_inserted']}, "
        f"updated: {stats['restaurants_updated']}, "
        f"total in DB: {stats['restaurants_total']}"
    )
    print(
        f"Dishes      -> inserted: {stats['dishes_inserted']}, "
        f"updated: {stats['dishes_updated']}, "
        f"total in DB: {stats['dishes_total']}"
    )


if __name__ == "__main__":
    main()
