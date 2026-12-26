from fastapi import APIRouter, Request

from app.api.dependencies import Authenticated, Database
from app.schemas.accounts import PaperAccountSummary

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.get("/paper/summary")
def paper_summary(request: Request, db: Database, active: Authenticated) -> PaperAccountSummary:
    engine = request.app.state.paper
    account = engine.account(db, active.user.id, read_lock=not request.app.state.settings.cloud)
    return engine.summary(db, account)
