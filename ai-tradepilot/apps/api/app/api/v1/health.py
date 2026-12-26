from fastapi import APIRouter, Request, Response

from app.services.health import readiness

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request, response: Response) -> dict:
    state = request.app.state
    checks = readiness(state.engine, state.cache, cloud=state.settings.cloud)
    if checks["postgres"] == "ready" and not state.startup_schema_ready:
        checks["postgres"] = "restart_required"
    healthy = all(value == "ready" for value in checks.values())
    if not healthy:
        response.status_code = 503
    return {"status": "ready" if healthy else "unavailable", "checks": checks}
