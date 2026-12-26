from asyncio import to_thread
from contextlib import asynccontextmanager
from http import HTTPStatus
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.agent.service import AgentWorker
from app.analyst.ollama import Ollama
from app.api.v1 import router
from app.brokers.offline import OfflineProvider
from app.brokers.upstox.client import UpstoxClient
from app.brokers.upstox.provider import UpstoxProvider
from app.config import Settings
from app.core.cache import PostgresLoginLimiter, build_cache
from app.core.database import build_engine
from app.core.exceptions import ApiError
from app.core.logging import configure_logging
from app.market_data.service import MarketService
from app.market_data.storage import MarketStorage
from app.market_data.stream import MarketStream
from app.paper.engine import PaperEngine
from app.paper.market import UpstoxExecutionMarket
from app.paper.monitor import PaperMonitor
from app.research.jobs import ResearchWorker
from app.services.health import schema_state


def error_response(
    request: Request, status: int, code: str, message: str, headers: dict | None = None
) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": str(request.state.request_id)}},
        status_code=status,
        headers=headers,
    )


def create_app(
    settings: Settings | None = None,
    *,
    allow_cloud_agent_control: bool = True,
    enable_ml_inference: bool = True,
) -> FastAPI:
    settings = settings or Settings()
    log = configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.enable_ml_inference = enable_ml_inference
        app.state.ollama = None if settings.cloud else Ollama(settings)
        app.state.engine = build_engine(settings)
        app.state.equity_reader = None
        if (settings.environment == "development" and not settings.cloud
                and settings.equity_dashboard_password):
            app.state.equity_reader = build_engine(settings.model_copy(update={
                "postgres_host": "127.0.0.1",
                "postgres_port": 55432,
                "postgres_database": "tradepilot_local_paper",
                "postgres_user": "tradepilot",
                "postgres_password": settings.equity_dashboard_password,
                "postgres_sslmode": "disable",
            }))
        app.state.cache = (
            PostgresLoginLimiter(app.state.engine) if settings.cloud else build_cache(settings)
        )
        token = settings.upstox_analytics_token
        secret = token.get_secret_value() if token else ""
        provider = (
            UpstoxProvider(UpstoxClient(secret))
            if settings.market_provider == "upstox"
            else OfflineProvider()
        )
        app.state.market = MarketService(
            provider, MarketStorage(app.state.engine), settings.quote_max_age_seconds,
            cloud=settings.cloud,
        )
        app.state.paper = PaperEngine(UpstoxExecutionMarket(app.state.market))
        monitor = None
        research = None
        agent = None
        schema = schema_state(app.state.engine, local=not settings.cloud)
        app.state.startup_schema_ready = schema == "ready"
        if schema == "ready":
            if (settings.local_background_workers and settings.environment != "test"
                    and not settings.cloud):
                monitor = PaperMonitor(app.state.engine, app.state.paper)
                monitor.thread.start()
                research = ResearchWorker(app.state.engine, provider)
                research.thread.start()
                agent = AgentWorker(app.state.engine, app.state.market, app.state.paper)
                agent.thread.start()
        else:
            log.error(
                "API database schema: %s. Run alembic upgrade head before accepting traffic.",
                schema,
            )
        stream = None
        if (
            schema == "ready"
            and isinstance(provider, UpstoxProvider)
            and not settings.cloud
            and settings.local_background_workers
            and settings.market_stream_enabled
            and secret
        ):
            stream = MarketStream(provider, app.state.market)
            stream.thread.start()
        try:
            yield
        finally:
            if agent is not None:
                agent.stop.set()
                await to_thread(agent.thread.join, 30)
            if research is not None:
                research.stop.set()
                await to_thread(research.thread.join, 30)
            if monitor is not None:
                monitor.stop.set()
                await to_thread(monitor.thread.join, 20)
            if stream is not None:
                stream.stop.set()
                await to_thread(stream.thread.join, 20)
            provider.close()
            app.state.cache.close()
            if app.state.equity_reader is not None:
                app.state.equity_reader.dispose()
            app.state.engine.dispose()

    private = settings.environment == "production"
    app = FastAPI(
        title="AI TradePilot API",
        version="0.2.0",
        lifespan=lifespan,
        docs_url=None if private else "/docs",
        redoc_url=None,
        openapi_url=None if private else "/openapi.json",
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = uuid4()
        started = perf_counter()
        try:
            path = request.url.path.rstrip("/")
            if settings.cloud and not path.startswith("/api/v1/health"):
                auth_write = path in {"/api/v1/auth/login", "/api/v1/auth/logout"}
                agent_write = allow_cloud_agent_control and path in {
                    "/api/v1/agent/configuration", "/api/v1/agent/control/start",
                    "/api/v1/agent/control/pause", "/api/v1/agent/control/stop",
                }
                scanner_write = (
                    request.method == "PUT" and path == "/api/v1/scanner/configuration"
                )
                if not settings.cloud_api_enabled or (
                    request.method not in {"GET", "HEAD", "OPTIONS"}
                    and not auth_write and not agent_write and not scanner_write
                ):
                    return error_response(
                        request, 403, "cloud_research_only", "Unavailable in scheduled cloud mode.",
                        headers={"Cache-Control": "no-store"},
                    )
            if not request.app.state.startup_schema_ready and not request.url.path.startswith(
                "/api/v1/health"
            ):
                response = error_response(
                    request,
                    503,
                    "database_schema_unready",
                    "The database schema is unavailable or needs migration. "
                    "Restart the API after migration.",
                )
            else:
                response = await call_next(request)
        except Exception as exc:
            log.error(
                "request.failed",
                extra={
                    "fields": {
                        "request_id": str(request.state.request_id),
                        "exception": type(exc).__name__,
                    }
                },
            )
            response = error_response(request, 500, "internal_error", "Unexpected server error.")
        response.headers["X-Request-ID"] = str(request.state.request_id)
        response.headers.setdefault("Cache-Control", "no-store")
        route = getattr(request.scope.get("route"), "path", "unmatched")
        log.info(
            "request.completed",
            extra={
                "fields": {
                    "request_id": str(request.state.request_id),
                    "method": request.method,
                    "route": route,
                    "status": response.status_code,
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                }
            },
        )
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return error_response(request, 422, "invalid_request", "Request validation failed.")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        status = HTTPStatus(exc.status_code)
        return error_response(
            request, status.value, status.name.lower(), status.phrase, exc.headers
        )

    @app.exception_handler(SQLAlchemyError)
    async def storage_error(request: Request, exc: SQLAlchemyError):
        log.error(
            "database.error",
            extra={
                "fields": {
                    "request_id": str(request.state.request_id),
                    "exception": type(exc).__name__,
                }
            },
        )
        return error_response(request, 503, "storage_unavailable", "Database is unavailable.")

    app.include_router(router)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
        expose_headers=["X-Request-ID"],
    )
    return app
