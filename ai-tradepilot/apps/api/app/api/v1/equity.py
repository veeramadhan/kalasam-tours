from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import Authenticated
from app.core.exceptions import ApiError
from app.equity.reporting import dashboard
from app.models import User
from app.scanner.service import load

router = APIRouter(prefix="/equity-paper", tags=["Equity paper portfolio"])


@router.get("/portfolio")
def portfolio(request: Request, response: Response, active: Authenticated):
    engine = request.app.state.equity_reader
    if engine is None:
        raise ApiError(503, "equity_unavailable", "Local equity dashboard connection is disabled.")
    try:
        with Session(engine) as db, db.begin():
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            owners = list(db.scalars(select(User).limit(2)))
            if len(owners) != 1 or owners[0].username != active.user.username:
                raise ApiError(403, "equity_access_denied", "Equity portfolio access denied.")
            owner = owners[0].id
            if load(db, owner, "eq-paper-state", "portfolio") is None:
                raise ApiError(503, "equity_unavailable", "The local equity ledger is unavailable.")
            response.headers["Cache-Control"] = "private, no-store"
            return dashboard(db, owner, datetime.now(UTC))
    except SQLAlchemyError as error:
        raise ApiError(503, "equity_unavailable", "Local equity database unavailable.") from error
