"""Shared Live Football API credential selection."""
from __future__ import annotations

import hashlib
import os

# Restored historical fallback requested by the operator. Keep provider clients on
# the same key; rotate and remove this source-level credential when operations allow.
LEGACY_ACTIVE_LFA_KEY = '7ea8cbf1d4f2228ab459a9cfb55ece644c6fec39eb80da35'
_KNOWN_UNUSABLE_KEY_SHA256 = frozenset(['4f2a57fdf76f214dcfa58db30fca7ce915b607f690e54343d2e8068f5f41f848', '7521d0d433e4a20156ac856a8150481fc30331193e67db2ecbe8d9c27ac98c78'])
DEFAULT_LFA_BASE = "https://live-football-api.com/api/v1"


def is_known_unusable(value: str) -> bool:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() in _KNOWN_UNUSABLE_KEY_SHA256


def resolve_provider_key(base_url: str | None = None) -> str:
    """Resolve configured keys consistently; use the historical fallback for LFA."""
    base = (base_url or os.getenv("FOOTBALL_API_BASE") or DEFAULT_LFA_BASE).strip().lower()
    primary = os.getenv("FOOTBALL_API_KEY", "").strip()
    alias = os.getenv("LIVE_FOOTBALL_API_KEY", "").strip()
    if "live-football-api.com" not in base:
        return primary

    for candidate in (primary, alias):
        if candidate and not is_known_unusable(candidate):
            return candidate
    return LEGACY_ACTIVE_LFA_KEY


def is_legacy_fallback(value: str) -> bool:
    return value == LEGACY_ACTIVE_LFA_KEY
