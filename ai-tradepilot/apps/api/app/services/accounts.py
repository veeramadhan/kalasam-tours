from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.models import TradingAccount


def paper_account(db: Session, user_id: UUID, *, lock=False, read_lock=False) -> TradingAccount:
    query = select(TradingAccount).where(TradingAccount.user_id == user_id)
    if lock or read_lock:
        query = query.with_for_update(read=read_lock)
    account = db.scalar(query)
    if account is None:
        raise ApiError(404, "account_missing", "Paper account setup is incomplete.")
    return account
