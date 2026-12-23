"""Authentication and user profile endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.deps import get_current_user, hash_password, issue_api_token, verify_password
from backend.database import get_db
from backend.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    email: str
    password: str = Field(min_length=4)
    name: str = "Twiggy User"
    diet: Optional[str] = None
    allergens: list[str] = Field(default_factory=list)
    city: Optional[str] = None
    budget: Optional[int] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    default_address: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = None
    diet: Optional[str] = None
    allergens: Optional[list[str]] = None
    city: Optional[str] = None
    budget: Optional[int] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    default_address: Optional[str] = None


def _serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "city": user.city,
        "budget": user.budget,
        "lat": user.lat,
        "lng": user.lng,
        "default_address": user.default_address,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> dict:
    existing = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMAIL_EXISTS", "message": "Email is already registered."},
        )

    user = User(
        email=payload.email.strip().lower(),
        name=payload.name,
        password_hash=hash_password(payload.password),
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
        lat=payload.lat,
        lng=payload.lng,
        default_address=payload.default_address,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = issue_api_token(db, user, label="register")
    return {"token": token, "user": _serialize_user(user)}


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_CREDENTIALS", "message": "Invalid email or password."},
        )
    token = issue_api_token(db, user, label="login")
    return {"token": token, "user": _serialize_user(user)}


@router.get("/me")
def me(current_user: User = Depends(get_current_user)) -> dict:
    return _serialize_user(current_user)


@router.patch("/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(current_user, field, value)
    db.commit()
    db.refresh(current_user)
    return _serialize_user(current_user)
