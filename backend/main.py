"""FastAPI application entrypoint for Twiggy Genie."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.mcp_server import create_mcp_asgi_app, mcp_server
from backend.app.routers import auth, cart, catalog, chat, eval as eval_router, orders
from backend.app.services.commerce import CommerceError
from backend.config import FRONTEND_URL
from backend.database import get_db, init_db


mcp_asgi_app = create_mcp_asgi_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize database schema and MCP session manager on startup."""
    init_db()
    mcp_asgi_app.rebuild()
    async with mcp_server.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie Commerce API",
    version="0.3.0",
    lifespan=lifespan,
)

cors_origins = list(
    dict.fromkeys(
        origin
        for origin in ["http://localhost:3000", "http://127.0.0.1:3000", FRONTEND_URL]
        if origin
    )
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(CommerceError)
async def commerce_error_handler(_request: Request, exc: CommerceError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        },
    )


app.include_router(auth.router)
app.include_router(eval_router.router)
app.include_router(catalog.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(chat.router)
app.mount("/mcp", mcp_asgi_app)


@app.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    """Verify API and database connectivity."""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
