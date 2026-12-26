from secrets import compare_digest

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import Authenticated, Database, require_frontend_origin
from app.core.cache import check_login_limit
from app.core.exceptions import ApiError
from app.core.security import csrf_token
from app.schemas.auth import LoginRequest, SessionView
from app.services import auth
from app.services.auth import ActiveSession

router = APIRouter(prefix="/auth", tags=["Authentication"])


def session_view(active: ActiveSession) -> SessionView:
    return SessionView(
        username=active.user.username,
        expires_at=active.record.expires_at,
        csrf_token=csrf_token(active.token),
    )


@router.post("/login", dependencies=[Depends(require_frontend_origin)])
def login(body: LoginRequest, request: Request, response: Response, db: Database) -> SessionView:
    settings = request.app.state.settings
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise ApiError(415, "unsupported_media_type", "Send credentials as JSON.")
    address = request.client.host if request.client else "unknown"
    check_login_limit(request.app.state.cache, settings, address)
    active = auth.login(
        db,
        body.username,
        body.password.get_secret_value(),
        settings.session_seconds,
        request.state.request_id,
    )
    response.set_cookie(
        settings.cookie_name,
        active.token,
        max_age=settings.session_seconds,
        path="/",
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
    )
    return session_view(active)


@router.get("/session")
def session(active: Authenticated) -> SessionView:
    return session_view(active)


@router.post("/logout", status_code=204, dependencies=[Depends(require_frontend_origin)])
def logout(request: Request, db: Database, active: Authenticated) -> Response:
    supplied = request.headers.get("x-csrf-token", "").encode()
    if not compare_digest(supplied, csrf_token(active.token).encode()):
        raise ApiError(403, "csrf_rejected", "CSRF token could not be verified.")
    auth.logout(db, active, request.state.request_id)
    settings = request.app.state.settings
    response = Response(status_code=204)
    response.delete_cookie(
        settings.cookie_name,
        path="/",
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
    )
    return response
