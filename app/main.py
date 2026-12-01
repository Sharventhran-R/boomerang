import asyncio
import hmac
import logging
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import JSONResponse

from app.api.admin import router as admin_router
from app.api.auth import auth_router, users_router
from app.api.devices import devices_router
from app.api.matches import matches_router
from app.api.moderation import router as moderation_router
from app.api.notifications import notifications_router
from app.api.recovery import recovery_router
from app.api.reports import reports_router
from app.core.config import settings
from app.core.logging import (
    configure_logging,
    correlation_id_var,
    request_id_var,
)
from app.core.metrics import metrics, setup_opentelemetry
from app.core.observability import collect_full_operational_snapshot
from app.db.database import engine, get_db

configure_logging(
    level=settings.LOG_LEVEL,
    log_format=settings.LOG_FORMAT,
    service_name=settings.OTEL_SERVICE_NAME,
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    dispatcher_task: asyncio.Task[None] | None = None
    stop_event: asyncio.Event | None = None

    if settings.RATE_LIMIT_ENABLED:
        from app.core.redis import init_redis_pool

        init_redis_pool()

    if settings.PUSH_DISPATCHER_ENABLED:
        from app.services.push_dispatcher import PushDispatcher

        stop_event = asyncio.Event()
        dispatcher = PushDispatcher()
        dispatcher_task = asyncio.create_task(
            dispatcher.run_loop(stop_event=stop_event)
        )

    try:
        yield
    finally:
        if stop_event is not None and dispatcher_task is not None:
            stop_event.set()
            try:
                await asyncio.wait_for(dispatcher_task, timeout=5.0)
            except (TimeoutError, asyncio.CancelledError):
                dispatcher_task.cancel()

        if settings.RATE_LIMIT_ENABLED:
            from app.core.redis import close_redis_pool

            await close_redis_pool()

        await engine.dispose()


app = FastAPI(
    title="Community Missing Item & Asset Tracker",
    lifespan=lifespan,
)

if settings.OTEL_ENABLED:
    setup_opentelemetry(
        app,
        service_name=settings.OTEL_SERVICE_NAME,
        otlp_endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT,
    )


@app.middleware("http")
async def request_observability_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    corr_id = request.headers.get("X-Correlation-ID") or req_id
    req_token = request_id_var.set(req_id)
    corr_token = correlation_id_var.set(corr_id)
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Correlation-ID"] = corr_id
        return response
    finally:
        elapsed_s = time.perf_counter() - started
        route = request.scope.get("route")
        path_template = getattr(route, "path", "unmatched")
        metrics.inc_counter(
            "boomerang_http_requests_total",
            labels={
                "method": request.method,
                "path": str(path_template),
                "status_code": str(status_code),
            },
            help_text="Total HTTP requests processed by route and status",
        )
        metrics.observe_histogram(
            "boomerang_http_request_duration_seconds",
            elapsed_s,
            labels={"method": request.method, "path": str(path_template)},
            help_text="HTTP request latency in seconds",
        )
        logger.info(
            "HTTP request completed",
            extra={
                "http_method": request.method,
                "http_path": str(path_template),
                "http_status": status_code,
                "duration_ms": round(elapsed_s * 1000.0, 2),
            },
        )
        request_id_var.reset(req_token)
        correlation_id_var.reset(corr_token)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"])
app.include_router(users_router, prefix=f"{settings.API_V1_STR}/users", tags=["users"])
app.include_router(
    reports_router, prefix=f"{settings.API_V1_STR}/reports", tags=["reports"]
)
app.include_router(
    recovery_router,
    prefix=f"{settings.API_V1_STR}/recovery-requests",
    tags=["recovery-requests"],
)
app.include_router(matches_router, prefix=f"{settings.API_V1_STR}", tags=["matches"])
app.include_router(
    notifications_router,
    prefix=f"{settings.API_V1_STR}/notifications",
    tags=["notifications"],
)
app.include_router(
    devices_router,
    prefix=f"{settings.API_V1_STR}/devices",
    tags=["devices"],
)
app.include_router(
    moderation_router,
    prefix=f"{settings.API_V1_STR}",
    tags=["moderation"],
)
app.include_router(
    admin_router,
    prefix=f"{settings.API_V1_STR}",
    tags=["admin"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    print(f"GLOBAL EXCEPTION CAUGHT: {exc}")
    import traceback

    traceback.print_exc()

    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def _verify_ops_access(
    authorization: str | None = Header(default=None),
) -> None:
    """Enforces optional bearer token guard for /metrics and /health/details."""
    expected = settings.METRICS_TOKEN
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid operational bearer token.",
        )
    supplied = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid operational bearer token.",
        )


@app.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        # Check database connectivity
        await db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "error"

    redis_status = "disabled"
    if settings.RATE_LIMIT_ENABLED:
        from app.core.redis import check_redis_health

        redis_ok = await check_redis_health()
        redis_status = "ok" if redis_ok else "error"

    overall_status = (
        "ok"
        if db_status == "ok" and (redis_status in ("ok", "disabled"))
        else "degraded"
    )
    return {
        "status": overall_status,
        "database": db_status,
        "redis": redis_status,
    }


@app.get("/health/live")
async def health_live() -> dict[str, str]:
    """Process liveness probe (no external dependency checks)."""
    return {"status": "alive"}


@app.get("/health/ready")
async def health_ready(
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Dependency readiness probe (PostgreSQL + Redis)."""
    result = await health_check(db=db)
    if result["status"] != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


@app.get("/health/details", dependencies=[Depends(_verify_ops_access)])
async def health_details(
    include_kafka: bool = False,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Detailed infrastructure telemetry for operators and alerts."""
    return await collect_full_operational_snapshot(
        db,
        include_kafka=include_kafka or settings.HEALTH_CHECK_KAFKA_ENABLED,
    )


@app.get(
    "/metrics",
    response_class=PlainTextResponse,
    dependencies=[Depends(_verify_ops_access)],
)
async def prometheus_metrics(db: AsyncSession = Depends(get_db)) -> PlainTextResponse:
    """Prometheus text exposition metrics endpoint."""
    if not settings.METRICS_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metrics endpoint disabled.",
        )
    await collect_full_operational_snapshot(
        db,
        include_kafka=settings.HEALTH_CHECK_KAFKA_ENABLED,
    )
    return PlainTextResponse(
        content=metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
