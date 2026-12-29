"""Shared Live Football API credential selection."""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from urllib.parse import quote, urlsplit

# Reject the retired credential without retaining its value.
_LEGACY_LFA_KEY_DIGEST = 'adc2076948cd3fd89a2884f329a0effaa6a510f88f25dab5f1456fd3cd80e1dd'
DEFAULT_LFA_BASE = "https://live-football-api.com/api/v1"
STAGING_PREFLIGHT_ENV = "SPORTYMILL_STAGING_PREFLIGHT"
STAGING_LFA_KEY_ENV = "SPORTYMILL_STAGING_LFA_API_KEY"
STAGING_REQUEST_LIMIT_ENV = "SPORTYMILL_STAGING_MAX_PROVIDER_REQUESTS"
STAGING_LIVE_REQUESTS_ENV = "SPORTYMILL_STAGING_LIVE_REQUESTS"


def staging_preflight_enabled() -> bool:
    return os.getenv(STAGING_PREFLIGHT_ENV) == "1"


def staging_live_requests_enabled() -> bool:
    return staging_preflight_enabled() and os.getenv(STAGING_LIVE_REQUESTS_ENV) == "1"


def _validate_staging_lfa_host(base_url: str) -> None:
    try:
        parsed = urlsplit(str(base_url or "").strip())
        valid = (
            parsed.scheme == "https"
            and parsed.hostname == "live-football-api.com"
            and parsed.port in (None, 443)
            and parsed.path.rstrip("/") == "/api/v1"
            and not parsed.username
            and not parsed.password
            and "@" not in parsed.netloc
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeError("Staging preflight rejected the Live Football API host.")


def validate_staging_provider_credential(api_key: str, base_url: str) -> None:
    if not staging_preflight_enabled():
        return
    _validate_staging_lfa_host(base_url)
    expected = os.getenv(STAGING_LFA_KEY_ENV, "").strip()
    if not expected:
        raise RuntimeError("Staging preflight requires its dedicated Live Football API key.")
    if api_key != expected or is_legacy_fallback(api_key):
        raise RuntimeError("Staging preflight rejected a non-staging Live Football API key.")


def redacted_rate_limit_headers(headers, api_key):
    """Return only retry and rate-limit metadata safe for staging logs."""
    names = ("Retry-After", "RateLimit", "RateLimit-Policy", "RateLimit-Limit",
             "RateLimit-Remaining", "RateLimit-Reset", "X-RateLimit-Limit",
             "X-RateLimit-Remaining", "X-RateLimit-Reset")
    return {name: redact_provider_secrets(headers[name], api_key)
            for name in names if name in headers}


def redact_provider_secrets(value: object, secret: str = "") -> str:
    text = str(value or "")
    if secret:
        text = text.replace(secret, "[REDACTED]")
        encoded_secret = quote(secret, safe="")
        if encoded_secret != secret:
            text = text.replace(encoded_secret, "[REDACTED]")
    return re.sub(
        r"(?i)([?&](?:x[_-]?api[_-]?key|api[_-]?key|access[_-]?token|token|authorization|secret|password)=)[^&#\s]+",
        r"\1[REDACTED]",
        text,
    )


def sanitize_provider_artifact(value: object, secret: str = "") -> object:
    if isinstance(value, Mapping):
        sanitized = {}
        for key, item in value.items():
            key_text = str(key)
            if re.search(r"(?i)(x[_-]?api[_-]?key|api[_-]?key|access[_-]?token|authorization|token|secret|password)", key_text):
                sanitized[key_text] = "[REDACTED]"
            else:
                sanitized[key_text] = sanitize_provider_artifact(item, secret)
        return sanitized
    if isinstance(value, list):
        return [sanitize_provider_artifact(item, secret) for item in value]
    if isinstance(value, tuple):
        return [sanitize_provider_artifact(item, secret) for item in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return redact_provider_secrets(value, secret)
        if isinstance(parsed, (dict, list)):
            return sanitize_provider_artifact(parsed, secret)
        return redact_provider_secrets(value, secret)
    return value


def resolve_provider_key(base_url: str | None = None) -> str:
    """Read provider credentials from the environment."""
    base = (base_url or os.getenv("FOOTBALL_API_BASE") or DEFAULT_LFA_BASE).strip().lower()
    if staging_preflight_enabled():
        _validate_staging_lfa_host(base)
        staging_key = os.getenv(STAGING_LFA_KEY_ENV, "").strip()
        if not staging_key:
            raise RuntimeError("Staging preflight requires its dedicated Live Football API key.")
        if is_legacy_fallback(staging_key):
            raise RuntimeError("Staging preflight cannot use the legacy Live Football API key.")
        return staging_key

    primary = os.getenv("FOOTBALL_API_KEY", "").strip()
    if "live-football-api.com" not in base:
        return primary

    key = os.getenv("LIVE_FOOTBALL_API_KEY", "").strip() or primary
    return "" if is_legacy_fallback(key) else key


def is_legacy_fallback(value: str) -> bool:
    return hashlib.sha256(value.encode()).hexdigest() == _LEGACY_LFA_KEY_DIGEST
