"""Admission and cooldown for real Live Football API requests in one worker."""

import asyncio
import math
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from weakref import WeakKeyDictionary


class ProviderRateLimited(Exception):
    """The provider's cooldown prevented an outbound request."""


class _RequestGate:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.next_start = 0.0
        self.blocked_until = 0.0
        self.generation = 0


_gates = WeakKeyDictionary()
_MIN_INTERVAL_SECONDS = 0.65
_DEFAULT_COOLDOWN_SECONDS = 60.0


def _cooldown_seconds(value):
    if value:
        try:
            delay = float(value)
        except (ValueError, TypeError, OverflowError):
            try:
                deadline = parsedate_to_datetime(value)
                delay = (deadline.astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds()
            except (ValueError, TypeError, OverflowError):
                delay = math.nan
        if math.isfinite(delay) and delay > 0:
            return delay
    return _DEFAULT_COOLDOWN_SECONDS


@asynccontextmanager
async def provider_response(session, url, *, guarded, **kwargs):
    if not guarded:
        async with session.get(url, **kwargs) as response:
            yield response
        return

    loop = asyncio.get_running_loop()
    gate = _gates.get(loop)
    if gate is None:
        gate = _RequestGate()
        _gates[loop] = gate
    generation = gate.generation
    if loop.time() < gate.blocked_until:
        raise ProviderRateLimited
    async with gate.lock:
        # Jobs queued before a rejection must not resume even if waiting on
        # the previous response consumed the entire cooldown.
        if generation != gate.generation or loop.time() < gate.blocked_until:
            raise ProviderRateLimited
        delay = gate.next_start - loop.time()
        if delay > 0:
            await asyncio.sleep(delay)
        gate.next_start = loop.time() + _MIN_INTERVAL_SECONDS
        async with session.get(url, **kwargs) as response:
            if response.status == 429:
                gate.generation += 1
                gate.blocked_until = loop.time() + _cooldown_seconds(response.headers.get("Retry-After"))
            yield response
