from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

passwords = PasswordHasher()
dummy_hash = passwords.hash(token_urlsafe(32))


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return passwords.verify(password_hash or dummy_hash, password) and bool(password_hash)
    except (InvalidHashError, VerificationError):
        return False


def session_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return session_digest(f"tradepilot:csrf:{token}")
