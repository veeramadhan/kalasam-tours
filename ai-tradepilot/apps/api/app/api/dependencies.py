from collections.abc import Iterator
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.security import csrf_token
from app.services.auth import ActiveSession, load_session


def database(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine, expire_on_commit=False) as db:
        yield db


Database = Annotated[Session, Depends(database)]


def current_session(request: Request, db: Database) -> ActiveSession:
    settings = request.app.state.settings
    return load_session(db, request.cookies.get(settings.cookie_name))


Authenticated = Annotated[ActiveSession, Depends(current_session)]


def require_frontend_origin(request: Request) -> None:
    if request.headers.get("origin") != request.app.state.settings.frontend_origin:
        raise ApiError(403, "csrf_rejected", "Request origin could not be verified.")


def require_csrf(request: Request, active: Authenticated) -> None:
    require_frontend_origin(request)
    supplied = request.headers.get("x-csrf-token", "").encode()
    if not compare_digest(supplied, csrf_token(active.token).encode()):
        raise ApiError(403, "csrf_rejected", "CSRF token could not be verified.")
