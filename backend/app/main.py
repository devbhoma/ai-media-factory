import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.content_routes import router as content_router
from app.api.ops_routes import router as ops_router
from app.api.routes import router
from app.core.config import ensure_storage, get_settings
from app.core.db import get_session, init_engine
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.modules.channels.service import seed_if_needed
from app.modules.channels.topic_catalog import ensure_topic_catalog
from app.modules.content_library.backfill import ensure_content_library
from app.realtime import connection_manager, event_bus, realtime_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    settings = get_settings()
    if settings.app_env == "production" and settings.admin_password in {"change-me", "admin", ""}:
        raise RuntimeError("Set ADMIN_PASSWORD before running in production")
    if settings.app_env == "production" and settings.auth_secret in {"dev-only-change-me", "change-me"}:
        raise RuntimeError("Set AUTH_SECRET before running in production")
    if settings.admin_password == "change-me":
        logger.warning("ADMIN_PASSWORD is still the example value")
    init_engine()
    ensure_storage()
    db = get_session()
    try:
        seed_if_needed(db)
        if settings.app_env != "test":
            ensure_topic_catalog(db)
            ensure_content_library(db)
    except Exception:
        logger.exception("Database is not ready. Run alembic upgrade head.")
    finally:
        db.close()
    await event_bus.start(connection_manager)
    try:
        yield
    finally:
        await connection_manager.close_all(code=1001, reason="Server shutting down")
        await event_bus.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="AI Media Factory", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AppError)
    async def app_error(_request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    app.include_router(router, prefix="/api")
    app.include_router(content_router, prefix="/api")
    app.include_router(ops_router, prefix="/api")
    app.include_router(realtime_router, prefix="/api")
    return app


app = create_app()
