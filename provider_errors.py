"""Conservative classification of Live Football API access failures."""
from __future__ import annotations

import json
from typing import Any, Optional


def classify_live_football_error(
    status_code: int,
    body: Any,
    *,
    credits_remaining: Optional[int] = None,
) -> tuple[str, str]:
    """Return (code, user message) without guessing at ambiguous 403 causes."""
    if isinstance(body, dict):
        message = str(body.get("message") or body.get("error") or "")
        if credits_remaining is None and body.get("credits_remaining") is not None:
            try:
                credits_remaining = int(body["credits_remaining"])
            except (TypeError, ValueError):
                pass
        searchable = f"{message} {json.dumps(body, sort_keys=True, default=str)}".lower()
    else:
        message = str(body or "")
        searchable = message.lower()

    if status_code == 429:
        return "RATE_LIMITED", "The football data provider rate limited this request. Please try again later."
    if status_code == 401:
        return "AUTH_FAILURE", "Football data authentication failed. Verify the configured provider API key."

    hedged = any(phrase in searchable for phrase in (
        "possible reasons", "may be caused", "could be caused", "might be caused",
        "one of the following", "for example",
    ))
    if credits_remaining == 0 or (
        not hedged and any(phrase in searchable for phrase in (
            "insufficient credits", "credits exhausted", "credit exhausted",
            "no credits remaining", "out of credits", "zero credits remaining",
        ))
    ):
        return "INSUFFICIENT_CREDITS", "The football data provider confirmed that no API credits remain."

    if not hedged and any(phrase in searchable for phrase in (
        "invalid api key", "invalid key", "missing api key", "unauthorized", "authentication failed",
    )):
        return "AUTH_FAILURE", "Football data authentication failed. Verify the configured provider API key."

    if not hedged and any(phrase in searchable for phrase in (
        "daily limit exceeded", "rate limit exceeded", "too many requests",
    )):
        return "RATE_LIMITED", "The football data provider rate limited this request. Please try again later."

    if status_code == 403:
        return (
            "PROVIDER_ACCESS_DENIED",
            "The football data provider denied this request, but did not confirm the cause. Check the configured API key, account status, access permissions, and quota. Credits are not confirmed exhausted.",
        )

    return "PROVIDER_ERROR", message or "The football data provider returned an unclassified error."
