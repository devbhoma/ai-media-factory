import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.content_routes import router as content_router
from app.api.control_room_routes import router as control_room_router
from app.api.identity_routes import router as identity_router
from app.api.meta_routes import router as meta_router
from app.api.ops_routes import router as ops_router
from app.api.routes import router
from app.api.series_routes import router as series_router
from app.api.new_video_routes import router as new_video_router
from app.core.config import ensure_storage, get_settings
from app.core.db import get_session, init_engine
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.core.tenant import bind_channel
from app.models import Channel
from app.modules.content_library.backfill import ensure_content_library
from app.realtime import connection_manager, event_bus, realtime_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    settings = get_settings()
    if settings.app_env == "production" and settings.auth_secret in {"dev-only-change-me", "change-me"}:
        raise RuntimeError("Set AUTH_SECRET before running in production")
    init_engine()
    ensure_storage()
    db = get_session()
    try:
        if settings.app_env != "test":
            for channel in db.scalars(select(Channel)).all():
                bind_channel(db, channel)
                ensure_content_library(db, channel)
    except Exception:
        logger.exception("Database is not ready. Run alembic upgrade head.")
    finally:
        db.close()
    await event_bus.start(connection_manager)
    stop = asyncio.Event()
    relay = host = None
    if settings.run_jobs_inline and settings.app_env != "test":
        from app.modules.work.runner import web_host
        from app.realtime.outbox import relay_loop

        relay = asyncio.create_task(relay_loop(stop, event_bus.publish))
        host = web_host()
        host.start()
    try:
        yield
    finally:
        stop.set()
        if host is not None:
            await asyncio.to_thread(host.stop, 1.0)  # what is still running goes on in the next process
        if relay is not None:
            relay.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await relay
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

    app.include_router(identity_router, prefix="/api")
    app.include_router(router, prefix="/api")
    app.include_router(content_router, prefix="/api")
    app.include_router(series_router, prefix="/api")
    app.include_router(new_video_router, prefix="/api")
    app.include_router(ops_router, prefix="/api")
    app.include_router(meta_router, prefix="/api")
    app.include_router(control_room_router, prefix="/api")
    app.include_router(realtime_router, prefix="/api")
    return app


app = create_app()
