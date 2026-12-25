"""FastAPI application entry point."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from app.api import auth, chat, commerce, eval as eval_routes, orders
from app.core.config import settings
from app.db.base import SessionLocal, init_db
from app.db.models import Dish, Restaurant
from app.services.simulator import OrderSimulator

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger("twiggy")

simulator = OrderSimulator()


def _catalog_status() -> dict:
    db = SessionLocal()
    try:
        return {
            "restaurants": db.scalar(select(func.count()).select_from(Restaurant)) or 0,
            "dishes": db.scalar(select(func.count()).select_from(Dish)) or 0,
        }
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    status = _catalog_status()
    if status["restaurants"] == 0:
        logger.warning(
            "Catalog is empty. Run: python -m app.seed.importer --dataset-dir ../dataset"
        )
    else:
        logger.info("catalog ready: %s restaurants, %s dishes", status["restaurants"], status["dishes"])
    if settings.llm_enabled:
        logger.info("Genie agent mode: LLM (%s / %s)", settings.llm_provider, settings.llm_model)
    else:
        logger.info("Genie agent mode: offline deterministic planner (no API key configured)")
    simulator.start()
    try:
        yield
    finally:
        await simulator.stop()


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "AI-powered food commerce platform. Order through the Genie web app or through any "
        "MCP-compatible assistant (Claude, ChatGPT, Gemini, MCP Inspector) at `/mcp`."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": {"code": "internal_error", "message": "Something went wrong."}},
    )


@app.get("/health", tags=["system"])
def health() -> dict:
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.environment,
        "agent_mode": "llm" if settings.llm_enabled else "offline",
        "mcp_endpoint": settings.mcp_path,
        "catalog": _catalog_status(),
    }


app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(commerce.router, prefix=settings.api_prefix)
app.include_router(orders.router, prefix=settings.api_prefix)
app.include_router(chat.router, prefix=settings.api_prefix)
app.include_router(eval_routes.router, prefix=settings.api_prefix)
