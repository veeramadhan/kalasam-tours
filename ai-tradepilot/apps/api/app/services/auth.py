from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ApiError
from app.core.security import passwords, session_digest, verify_password
from app.models import AuditLog, AuthSession, TradingAccount, User
from app.paper.engine import provision

STARTING_CAPITAL = Decimal("10000.00")


@dataclass(frozen=True)
class ActiveSession:
    record: AuthSession
    user: User
    token: str


def setup_user(db: Session, username: str, password: str) -> None:
    username = username.strip().lower()
    if not 1 <= len(username) <= 64 or not 12 <= len(password) <= 256:
        raise ValueError("Use a username of 1–64 characters and a password of 12–256 characters.")
    if db.scalar(select(User.id)) is not None:
        raise ValueError("The private user is already configured.")

    try:
        user = User(username=username, password_hash=passwords.hash(password))
        db.add(user)
        db.flush()
        account = TradingAccount(
            user_id=user.id,
            currency="INR",
            mode="paper",
            initial_capital=STARTING_CAPITAL,
            cash_balance=STARTING_CAPITAL,
        )
        db.add(account)
        provision(db, account)
        db.add(AuditLog(user_id=user.id, action="user.setup"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ValueError("The private user is already configured.") from None


def login(db: Session, username: str, password: str, ttl: int, request_id: UUID) -> ActiveSession:
    user = db.scalar(select(User).where(User.username == username.strip().lower()))
    if not verify_password(password, user.password_hash if user else None) or user is None:
        db.add(AuditLog(action="auth.login_failed", request_id=request_id))
        db.commit()
        raise ApiError(401, "invalid_credentials", "Invalid username or password.")

    if passwords.check_needs_rehash(user.password_hash):
        user.password_hash = passwords.hash(password)
    token = token_urlsafe(32)
    record = AuthSession(
        user_id=user.id,
        token_hash=session_digest(token),
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
    )
    db.add_all([record, AuditLog(user_id=user.id, action="auth.login", request_id=request_id)])
    db.commit()
    return ActiveSession(record, user, token)


def load_session(db: Session, token: str | None) -> ActiveSession:
    if token and len(token) == 43:
        row = db.execute(
            select(AuthSession, User)
            .join(User)
            .where(
                AuthSession.token_hash == session_digest(token),
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > datetime.now(UTC),
            )
        ).one_or_none()
        if row:
            return ActiveSession(row[0], row[1], token)
    raise ApiError(401, "session_required", "Sign in to continue.")


def logout(db: Session, active: ActiveSession, request_id: UUID) -> None:
    result = db.execute(
        update(AuthSession)
        .where(AuthSession.id == active.record.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    if result.rowcount:
        db.add(AuditLog(user_id=active.user.id, action="auth.logout", request_id=request_id))
    db.commit()
