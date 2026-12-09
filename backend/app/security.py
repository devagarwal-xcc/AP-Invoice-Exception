import hashlib
import hmac
import secrets


def hash_password(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=64).hex()


def new_salt() -> str:
    return secrets.token_hex(16)


def verify_password(password: str, salt: str, expected: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), expected)


_DUMMY_SALT = secrets.token_hex(16)
_DUMMY_HASH = hash_password("not-a-real-password", _DUMMY_SALT)


def burn_password_check(password: str) -> None:
    """Spend the same time as a real check, so an unknown email cannot be told apart from a wrong password by timing."""
    verify_password(password, _DUMMY_SALT, _DUMMY_HASH)


def new_token() -> str:
    return secrets.token_hex(32)
