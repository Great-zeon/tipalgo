"""Shared Live Football API credential selection."""
from __future__ import annotations

import os

# Restored historical fallback requested by the operator. Keep provider clients on
# the same key; rotate and remove this source-level credential when operations allow.
LEGACY_ACTIVE_LFA_KEY = '7ea8cbf1d4f2228ab459a9cfb55ece644c6fec39eb80da35'
DEFAULT_LFA_BASE = "https://live-football-api.com/api/v1"


def resolve_provider_key(base_url: str | None = None) -> str:
    """Use the verified historical key for LFA; isolate API-Sports credentials."""
    base = (base_url or os.getenv("FOOTBALL_API_BASE") or DEFAULT_LFA_BASE).strip().lower()
    primary = os.getenv("FOOTBALL_API_KEY", "").strip()
    if "live-football-api.com" not in base:
        return primary

    return LEGACY_ACTIVE_LFA_KEY


def is_legacy_fallback(value: str) -> bool:
    return value == LEGACY_ACTIVE_LFA_KEY
