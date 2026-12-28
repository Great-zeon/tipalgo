"""Fail-closed helpers for isolated staging verification runs."""
from __future__ import annotations

import os
import json
import tempfile
import threading
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from provider_credentials import (
    STAGING_REQUEST_LIMIT_ENV,
    sanitize_provider_artifact,
    staging_preflight_enabled,
)

STAGING_DATABASE_ROOT = Path("/private/tmp")
STAGING_RUN_MARKER = ".sportymill-staging-run"
STAGING_INITIALIZED_MARKER = ".sportymill-staging-db-initialized"


@dataclass
class StagingRequestBudget:
    limit: int
    requests_made: int = 0
    _rate_limited: bool = field(default=False, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reserve(self) -> bool:
        with self._lock:
            if self._rate_limited or self.requests_made >= self.limit:
                return False
            self.requests_made += 1
            return True

    def stop_on_rate_limit(self) -> None:
        with self._lock:
            self._rate_limited = True

    @property
    def rate_limited(self) -> bool:
        with self._lock:
            return self._rate_limited


_staging_request_budget: StagingRequestBudget | None = None
_staging_request_budget_lock = threading.Lock()


def get_staging_request_budget() -> StagingRequestBudget:
    if not staging_preflight_enabled():
        raise RuntimeError("The staging request budget is available only in preflight mode.")
    raw_limit = os.getenv(STAGING_REQUEST_LIMIT_ENV, "").strip()
    try:
        limit = int(raw_limit)
    except ValueError as exc:
        raise RuntimeError("Staging provider request ceiling must be a positive integer.") from exc
    if limit <= 0:
        raise RuntimeError("Staging provider request ceiling must be a positive integer.")

    global _staging_request_budget
    with _staging_request_budget_lock:
        if _staging_request_budget is None:
            _staging_request_budget = StagingRequestBudget(limit=limit)
        elif _staging_request_budget.limit != limit:
            raise RuntimeError("The staging provider request ceiling cannot change during a run.")
        return _staging_request_budget


def create_disposable_staging_database_path() -> Path:
    root = STAGING_DATABASE_ROOT.resolve()
    if not root.is_dir():
        raise RuntimeError("The required /private/tmp staging database root is unavailable.")
    run_dir = Path(tempfile.mkdtemp(prefix="sportymill-staging-", dir=str(root)))
    os.chmod(run_dir, 0o700)
    marker = run_dir / STAGING_RUN_MARKER
    descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(secrets.token_hex(16))
    return run_dir / "verification.sqlite3"


def mark_disposable_staging_database_initialized(
    database_path: str | os.PathLike[str],
) -> None:
    path = Path(database_path).expanduser().resolve()
    root = STAGING_DATABASE_ROOT.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise RuntimeError("Staging database must remain under /private/tmp.") from exc
    run_dir = path.parent
    if (
        path.name != "verification.sqlite3"
        or run_dir.parent != root
        or not run_dir.name.startswith("sportymill-staging-")
        or not (run_dir / STAGING_RUN_MARKER).is_file()
        or not path.is_file()
    ):
        raise RuntimeError("Cannot mark a database that was not created by the disposable staging helper.")
    marker = run_dir / STAGING_INITIALIZED_MARKER
    if marker.is_file() and not marker.is_symlink():
        return
    descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write("initialized")


def write_sanitized_staging_audit_artifact(
    path: str | os.PathLike[str],
    payload: object,
    secret: str = "",
) -> Path:
    target = Path(path).expanduser()
    resolved_target = target.resolve()
    root = STAGING_DATABASE_ROOT.resolve()
    try:
        resolved_target.parent.relative_to(root)
    except ValueError as exc:
        raise RuntimeError("Staging audit artifacts must remain under /private/tmp.") from exc
    marker = resolved_target.parent / STAGING_RUN_MARKER
    if (
        target.is_symlink()
        or not resolved_target.parent.is_dir()
        or not marker.is_file()
        or marker.is_symlink()
    ):
        raise RuntimeError("Staging audit artifact path is not a regular isolated file path.")

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(resolved_target, flags, 0o600)
    complete = False
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(sanitize_provider_artifact(payload, secret), stream, ensure_ascii=False, indent=2)
        complete = True
    finally:
        if not complete:
            resolved_target.unlink(missing_ok=True)
    return resolved_target


def validate_staging_database_paths(
    database_path: str | os.PathLike[str] | None,
    test_database_path: str | os.PathLike[str] | None,
    database_url_override: str | None,
    *,
    resolved_database_url: str | None = None,
    require_fresh: bool = False,
) -> Path:
    if database_url_override:
        raise RuntimeError("Staging preflight rejects DATABASE_URL; use the isolated SQLite path only.")
    if not database_path or not test_database_path:
        raise RuntimeError(
            "Staging preflight requires both DATABASE_PATH and SPORTYMILL_TEST_DATABASE_PATH."
        )

    raw_database_path = Path(database_path).expanduser()
    raw_test_path = Path(test_database_path).expanduser()
    if raw_database_path.is_symlink() or raw_test_path.is_symlink():
        raise RuntimeError("Staging preflight rejects symlinked database paths.")

    resolved_path = raw_database_path.resolve()
    resolved_test_path = raw_test_path.resolve()
    root = STAGING_DATABASE_ROOT.resolve()
    try:
        resolved_path.relative_to(root)
        resolved_test_path.relative_to(root)
    except ValueError as exc:
        raise RuntimeError("Staging database paths must remain under /private/tmp.") from exc

    if resolved_path != resolved_test_path:
        raise RuntimeError("DATABASE_PATH and SPORTYMILL_TEST_DATABASE_PATH must resolve to the same file.")
    run_dir = resolved_path.parent
    marker = run_dir / STAGING_RUN_MARKER
    if (
        resolved_path.name != "verification.sqlite3"
        or run_dir.parent != root
        or not run_dir.name.startswith("sportymill-staging-")
        or not marker.is_file()
        or marker.is_symlink()
    ):
        raise RuntimeError("Staging database path was not created by the disposable database helper.")
    if resolved_path == Path(__file__).resolve().parent / "tipalgo.db":
        raise RuntimeError("Staging preflight rejects the repository database.")
    if resolved_path.exists() and not resolved_path.is_file():
        raise RuntimeError("Staging database target must be a regular SQLite file path.")
    if require_fresh and resolved_path.exists():
        raise RuntimeError("Staging preflight requires a fresh database path that does not already exist.")
    if resolved_path.exists() and not (resolved_path.parent / STAGING_INITIALIZED_MARKER).is_file():
        raise RuntimeError("Staging preflight rejects an existing database not initialized in this run.")

    if resolved_database_url is not None:
        expected_url = f"sqlite+aiosqlite:///{resolved_path}"
        if resolved_database_url != expected_url:
            raise RuntimeError("The application's resolved database URL does not match the isolated SQLite file.")

    return resolved_path


def validate_local_application_url(value: str) -> None:
    try:
        parsed = urlsplit(str(value or "").strip())
        valid = parsed.scheme in {"http", "https"} and parsed.hostname in {
            "localhost",
            "127.0.0.1",
            "::1",
        } and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeError("Staging preflight requires a local application URL.")
