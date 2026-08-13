from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from uuid import uuid4

import jwt
from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()


class TokenError(ValueError):
    pass


class EncryptionError(ValueError):
    pass


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, password_digest: str) -> bool:
    return password_hash.verify(password, password_digest)


@lru_cache(maxsize=1)
def _timing_equalizer_digest() -> str:
    """A throwaway Argon2 digest, built once per process on first use."""
    return hash_password(secrets.token_urlsafe(32))


def spend_password_verification_time() -> None:
    """Burn one password verification without revealing anything.

    Login must cost the same whether or not the email exists. Returning early
    for an unknown address skipped Argon2 entirely and left a ~36ms gap that
    is easily measured over the network, turning the login route into a
    user-enumeration oracle.
    """
    try:
        password_hash.verify(
            "forexai-timing-equalizer",
            _timing_equalizer_digest(),
        )
    except Exception:  # noqa: BLE001 - never surface the dummy comparison
        pass


def _create_token(
    *,
    subject: str,
    token_type: str,
    expires_delta: timedelta,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + expires_delta,
    }

    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def create_access_token(
    subject: str,
    *,
    role: str,
    status: str,
    token_version: int,
) -> str:
    return _create_token(
        subject=subject,
        token_type="access",
        expires_delta=timedelta(
            minutes=settings.access_token_expire_minutes
        ),
        extra_claims={
            "role": role,
            "status": status,
            "ver": token_version,
        },
    )


def create_refresh_token(subject: str) -> str:
    return _create_token(
        subject=subject,
        token_type="refresh",
        expires_delta=timedelta(
            days=settings.refresh_token_expire_days
        ),
    )


def decode_token(
    token: str,
    *,
    expected_type: str,
) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid or expired token.") from exc

    if payload.get("type") != expected_type:
        raise TokenError("Incorrect token type.")

    if not payload.get("sub"):
        raise TokenError("Token subject is missing.")

    return payload


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def fingerprint_mt5_account(
    *,
    server_name: str,
    account_number: str,
) -> str:
    normalized = (
        f"{server_name.strip().lower()}:{account_number.strip()}"
    )
    return hashlib.sha256(
        normalized.encode("utf-8")
    ).hexdigest()


def _fernet() -> Fernet:
    configured_key = settings.app_encryption_key.encode("utf-8")
    try:
        return Fernet(configured_key)
    except (ValueError, TypeError):
        # Generated hosting secrets retain their entropy after deterministic
        # conversion to the byte format Fernet requires. Existing Fernet keys
        # continue to use their original value for backward compatibility.
        derived_key = base64.urlsafe_b64encode(
            hashlib.sha256(configured_key).digest()
        )
        return Fernet(derived_key)


def encrypt_text(value: str) -> str:
    return (
        _fernet()
        .encrypt(value.encode("utf-8"))
        .decode("utf-8")
    )


def decrypt_text(value: str) -> str:
    try:
        return (
            _fernet()
            .decrypt(value.encode("utf-8"))
            .decode("utf-8")
        )
    except InvalidToken as exc:
        raise EncryptionError(
            "Encrypted value could not be decrypted."
        ) from exc


def mask_account_number(account_number: str) -> str:
    if not account_number:
        return "Not available"

    return f"**** {account_number[-4:]}"
