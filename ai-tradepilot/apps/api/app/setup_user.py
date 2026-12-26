from argparse import ArgumentParser
from datetime import UTC, datetime
from getpass import getpass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.database import build_engine
from app.core.security import passwords
from app.models import AuditLog, AuthSession, User
from app.services.auth import setup_user


def rotate_password(db, username, password):
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password of 12–256 characters.")
    user = db.scalar(
        select(User).where(User.username == username.strip().lower()).with_for_update()
    )
    if user is None:
        raise ValueError("The private user does not exist.")
    user.password_hash = passwords.hash(password)
    db.execute(
        update(AuthSession)
        .where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    db.add(AuditLog(user_id=user.id, action="user.password_rotated"))
    db.commit()


def main():
    parser = ArgumentParser()
    parser.add_argument("--rotate-password", action="store_true")
    options = parser.parse_args()
    username = input("Private username: ")
    password = getpass("Password: ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    engine = build_engine(Settings())
    try:
        with Session(engine) as db:
            if options.rotate_password:
                rotate_password(db, username, password)
            else:
                setup_user(db, username, password)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        engine.dispose()
    if options.rotate_password:
        print("Private password rotated and existing sessions revoked.")
    else:
        print("Private account created with ₹10,000 in paper cash.")


if __name__ == "__main__":
    main()
