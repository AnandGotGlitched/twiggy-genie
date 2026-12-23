"""Evaluation token provisioning endpoint."""

from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.deps import hash_password, issue_api_token
from backend.database import get_db
from backend.models import User

router = APIRouter(prefix="/api/eval", tags=["eval"])


class EvalTokenRequest(BaseModel):
    diet: Optional[Literal["veg", "jain", "eggetarian", "nonveg"]] = None
    allergens: list[str] = Field(default_factory=list)
    city: Optional[str] = None
    budget: Optional[int] = None


@router.post("/token")
def create_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    """Provision an isolated eval user with a unique email and return a Bearer token."""
    unique_id = uuid.uuid4().hex
    user = User(
        email=f"eval_{unique_id}@eval.local",
        name=f"Eval User {unique_id[:8]}",
        password_hash=hash_password(unique_id),
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = issue_api_token(db, user, label="eval")
    return {"token": token}
