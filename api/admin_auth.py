"""Administrative API-key boundary for privileged TrendForge mutations."""

from __future__ import annotations

import os
import secrets
from typing import Mapping

from fastapi import Header, HTTPException

from core.admin_contract import (
    ADMIN_API_KEY_ENV,
    ADMIN_API_KEY_HEADER,
    MIN_ADMIN_API_KEY_LENGTH,
)


def _configured_key(environ: Mapping[str, str] | None = None) -> str:
    source = os.environ if environ is None else environ
    return str(source.get(ADMIN_API_KEY_ENV) or "").strip()


def admin_security_health(
    environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
    key = _configured_key(environ)
    configured = len(key) >= MIN_ADMIN_API_KEY_LENGTH
    return {
        "status": "ready" if configured else "disabled",
        "admin_api_key_configured": configured,
        "minimum_key_length": MIN_ADMIN_API_KEY_LENGTH,
        "protected_header": ADMIN_API_KEY_HEADER,
    }


def validate_admin_api_key(
    supplied: str | None,
    environ: Mapping[str, str] | None = None,
) -> None:
    expected = _configured_key(environ)
    if len(expected) < MIN_ADMIN_API_KEY_LENGTH:
        raise HTTPException(
            status_code=503,
            detail=(
                "Administrative mutations are disabled until "
                f"{ADMIN_API_KEY_ENV} is configured with at least "
                f"{MIN_ADMIN_API_KEY_LENGTH} characters."
            ),
        )
    if not supplied or not secrets.compare_digest(
        str(supplied).encode(), expected.encode()
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing administrative API key.",
            headers={"WWW-Authenticate": "ApiKey"},
        )


def require_admin_api_key(
    x_trendforge_admin_key: str | None = Header(
        default=None,
        alias=ADMIN_API_KEY_HEADER,
    ),
) -> None:
    validate_admin_api_key(x_trendforge_admin_key)


__all__ = [
    "ADMIN_API_KEY_ENV",
    "ADMIN_API_KEY_HEADER",
    "MIN_ADMIN_API_KEY_LENGTH",
    "admin_security_health",
    "validate_admin_api_key",
    "require_admin_api_key",
]
