"""Hashing de senha (argon2). Tokens JWT entram com a autenticação."""

from pwdlib import PasswordHash

_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """``password_hash`` nulo significa login não habilitado."""
    if not password_hash:
        return False
    return _hasher.verify(password, password_hash)
