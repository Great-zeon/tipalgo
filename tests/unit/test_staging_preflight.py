from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from provider_credentials import (
    DEFAULT_LFA_BASE,
    STAGING_LFA_KEY_ENV,
    STAGING_LIVE_REQUESTS_ENV,
    STAGING_PREFLIGHT_ENV,
    STAGING_REQUEST_LIMIT_ENV,
    is_legacy_fallback,
    resolve_provider_key,
    sanitize_provider_artifact,
    validate_staging_provider_credential,
)
from staging_preflight import (
    STAGING_INITIALIZED_MARKER,
    STAGING_RUN_MARKER,
    StagingRequestBudget,
    create_disposable_staging_database_path,
    get_staging_request_budget,
    mark_disposable_staging_database_initialized,
    validate_staging_database_paths,
    write_sanitized_staging_audit_artifact,
)
from football_ingestion import FootballDataService
from team_form_integrity_service import LiveFootballHistoryClient


ROOT = Path(__file__).resolve().parents[2]
TEST_STAGING_KEY = "staging-test-key-1234567890"


def _staging_environment(database_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    for name in (
        "DATABASE_URL",
        "FOOTBALL_API_KEY",
        "LIVE_FOOTBALL_API_KEY",
        "CANONICAL_BASE_URL",
        "RENDER_EXTERNAL_URL",
        "REDIS_URL",
        "SENTRY_DSN",
        "PAYSTACK_SECRET_KEY",
        STAGING_LIVE_REQUESTS_ENV,
    ):
        env.pop(name, None)
    env.update({
        "ENVIRONMENT": "staging",
        "SITE_URL": "http://127.0.0.1:8000",
        "FOOTBALL_API_BASE": DEFAULT_LFA_BASE,
        "DATABASE_PATH": str(database_path),
        "SPORTYMILL_TEST_DATABASE_PATH": str(database_path),
        STAGING_PREFLIGHT_ENV: "1",
        STAGING_LFA_KEY_ENV: TEST_STAGING_KEY,
        STAGING_REQUEST_LIMIT_ENV: "2",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return env


def _provider_match() -> dict:
    return {
        "id": "100001",
        "date": "2026-11-01T00:00:00Z",
        "status": "FT",
        "league": {"id": "700", "name": "Test League", "season": "2026"},
        "home": {"id": "100", "name": "Home FC", "score": 1},
        "away": {"id": "200", "name": "Away FC", "score": 0},
    }


def test_staging_key_is_required_and_never_uses_legacy_fallback(monkeypatch):
    monkeypatch.setenv(STAGING_PREFLIGHT_ENV, "1")
    monkeypatch.setenv("FOOTBALL_API_BASE", DEFAULT_LFA_BASE)
    monkeypatch.setenv("FOOTBALL_API_KEY", "wrong-environment-key-123456")
    monkeypatch.delenv(STAGING_LFA_KEY_ENV, raising=False)
    with pytest.raises(RuntimeError, match="dedicated"):
        resolve_provider_key()

    monkeypatch.setenv(STAGING_LFA_KEY_ENV, TEST_STAGING_KEY)
    resolved = resolve_provider_key()
    assert resolved == TEST_STAGING_KEY
    assert not is_legacy_fallback(resolved)
    with pytest.raises(RuntimeError, match="non-staging"):
        validate_staging_provider_credential("different-explicit-key-123456", DEFAULT_LFA_BASE)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://live-football-api.com/api/v1",
        "https://evil.example/api/v1",
        "https://live-football-api.com.evil.example/api/v1",
        "https://user@live-football-api.com/api/v1",
        "https://live-football-api.com/api/v1?api_key=unsafe",
    ],
)
def test_staging_rejects_unexpected_provider_hosts(monkeypatch, base_url):
    monkeypatch.setenv(STAGING_PREFLIGHT_ENV, "1")
    monkeypatch.setenv(STAGING_LFA_KEY_ENV, TEST_STAGING_KEY)
    with pytest.raises(RuntimeError, match="host"):
        resolve_provider_key(base_url)


def test_staging_client_requires_explicit_request_ceiling(monkeypatch):
    monkeypatch.setenv(STAGING_PREFLIGHT_ENV, "1")
    monkeypatch.setenv(STAGING_LFA_KEY_ENV, TEST_STAGING_KEY)
    monkeypatch.delenv(STAGING_REQUEST_LIMIT_ENV, raising=False)
    with pytest.raises(RuntimeError, match="request ceiling"):
        LiveFootballHistoryClient()


def test_database_preflight_creates_private_fresh_path_and_sanitizes_artifact():
    database_path = create_disposable_staging_database_path()
    run_dir = database_path.parent
    artifact = run_dir / "provider-response.json"
    secret = "another-staging-secret-123456"
    try:
        assert run_dir.parent.resolve() == Path("/private/tmp").resolve()
        assert not database_path.exists()
        assert run_dir.stat().st_mode & 0o777 == 0o700
        assert validate_staging_database_paths(
            database_path,
            database_path,
            None,
            resolved_database_url=f"sqlite+aiosqlite:///{database_path.resolve()}",
            require_fresh=True,
        ) == database_path.resolve()
        with pytest.raises(RuntimeError, match="same file"):
            validate_staging_database_paths(database_path, run_dir / "other.sqlite3", None)
        with pytest.raises(RuntimeError, match="DATABASE_URL"):
            validate_staging_database_paths(database_path, database_path, "postgresql://not-used")
        database_path.touch()
        with pytest.raises(RuntimeError, match="not initialized"):
            validate_staging_database_paths(database_path, database_path, None)
        mark_disposable_staging_database_initialized(database_path)
        mark_disposable_staging_database_initialized(database_path)
        assert validate_staging_database_paths(
            database_path,
            database_path,
            None,
        ) == database_path.resolve()
        with pytest.raises(RuntimeError, match="fresh"):
            validate_staging_database_paths(
                database_path,
                database_path,
                None,
                require_fresh=True,
            )
        database_path.unlink()

        write_sanitized_staging_audit_artifact(
            artifact,
            {
                "api_key": secret,
                "url": f"https://provider.example/matches?api_key={secret}",
                "raw": json.dumps({"access_token": secret, "note": secret}),
            },
            secret,
        )
        artifact_text = artifact.read_text(encoding="utf-8")
        assert secret not in artifact_text
        assert artifact_text.count("[REDACTED]") >= 4
        assert artifact.stat().st_mode & 0o777 == 0o600
        assert secret not in json.dumps(sanitize_provider_artifact({"url": f"?token={secret}"}, secret))
    finally:
        artifact.unlink(missing_ok=True)
        database_path.unlink(missing_ok=True)
        (run_dir / STAGING_INITIALIZED_MARKER).unlink(missing_ok=True)
        (run_dir / STAGING_RUN_MARKER).unlink(missing_ok=True)
        run_dir.rmdir()


def test_staging_application_resolves_exact_database_url_and_rejects_unwritable_path(tmp_path):
    database_path = create_disposable_staging_database_path()
    run_dir = database_path.parent
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import main; print(main.config.DATABASE_URL)",
            ],
            cwd=ROOT,
            env=_staging_environment(database_path),
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip().splitlines()[-1] == (
            f"sqlite+aiosqlite:///{database_path.resolve()}"
        )
        assert not database_path.exists()

        blocker = tmp_path / "not-a-directory"
        blocker.write_text("x", encoding="utf-8")
        env = os.environ.copy()
        env["DATABASE_PATH"] = str(blocker / "unwritable.sqlite3")
        env.pop(STAGING_PREFLIGHT_ENV, None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        failed = subprocess.run(
            [sys.executable, "-c", "import main"],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert failed.returncode != 0
        assert "refusing database fallback" in failed.stderr
        assert "tipalgo.db" not in failed.stderr
    finally:
        database_path.unlink(missing_ok=True)
        (run_dir / STAGING_INITIALIZED_MARKER).unlink(missing_ok=True)
        (run_dir / STAGING_RUN_MARKER).unlink(missing_ok=True)
        run_dir.rmdir()


def test_staging_application_rejects_shared_provider_key_before_database_write():
    database_path = create_disposable_staging_database_path()
    run_dir = database_path.parent
    try:
        env = _staging_environment(database_path)
        env["FOOTBALL_API_KEY"] = "non-staging-provider-key-123456"
        result = subprocess.run(
            [sys.executable, "-c", "import main"],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert result.returncode != 0
        assert "rejects shared provider" in result.stderr
        assert not database_path.exists()
    finally:
        database_path.unlink(missing_ok=True)
        (run_dir / STAGING_INITIALIZED_MARKER).unlink(missing_ok=True)
        (run_dir / STAGING_RUN_MARKER).unlink(missing_ok=True)
        run_dir.rmdir()


@pytest.mark.asyncio
async def test_request_ceiling_stops_pagination_and_season_traversal():
    calls = []

    async def paginated_response(url):
        calls.append(url)
        return 200, {
            "success": True,
            "credits_remaining": 9,
            "data": {
                "matches": [_provider_match()],
                "season": "2026",
                "available_seasons": ["2026", "2025"],
                "page": 1,
                "total_pages": 2,
            },
        }

    client = LiveFootballHistoryClient(
        api_key="mock-staging-key-123456",
        http_get=paginated_response,
        request_limit=1,
    )
    paginated = await client.fetch_team_matches_season("100")
    assert paginated["success"] is False
    assert paginated["error_code"] == "REQUEST_BUDGET_EXCEEDED"
    assert paginated["pages_fetched"] == 1
    assert len(calls) == 1

    calls.clear()

    async def season_response(url):
        calls.append(url)
        return 200, {
            "success": True,
            "credits_remaining": 9,
            "data": {
                "matches": [_provider_match()],
                "season": "2026",
                "available_seasons": ["2026", "2025"],
                "page": 1,
                "total_pages": 1,
            },
        }

    client = LiveFootballHistoryClient(
        api_key="mock-staging-key-123456",
        http_get=season_response,
        request_limit=1,
    )
    seasonal = await client.fetch_team_history_with_fallback(
        "100",
        team_name="Home FC",
        target_kickoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        min_venue_count=1,
    )
    assert seasonal["success"] is False
    assert seasonal["error_code"] == "REQUEST_BUDGET_EXCEEDED"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_retry_attempts_cannot_exceed_client_request_ceiling():
    calls = []

    async def rate_limited(url):
        calls.append(url)
        return 429, {"success": False, "message": "Rate limit exceeded"}

    client = LiveFootballHistoryClient(
        api_key="mock-staging-key-123456",
        http_get=rate_limited,
        request_limit=1,
    )
    result = await client._request_json(
        "/team_matches?team_id=100",
        max_retries=2,
        max_429_retries=5,
    )
    assert result["error_code"] == "REQUEST_BUDGET_EXCEEDED"
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("http_status", [200, 429])
async def test_staging_provider_clients_do_not_follow_redirects(monkeypatch, caplog, http_status):
    monkeypatch.setenv(STAGING_PREFLIGHT_ENV, "1")
    monkeypatch.setenv(STAGING_LFA_KEY_ENV, TEST_STAGING_KEY)
    monkeypatch.setenv(STAGING_LIVE_REQUESTS_ENV, "1")
    history_budget = StagingRequestBudget(limit=2)
    fixture_budget = StagingRequestBudget(limit=2)
    monkeypatch.setattr(
        "team_form_integrity_service.get_staging_request_budget",
        lambda: history_budget,
    )
    monkeypatch.setattr(
        "football_ingestion.get_staging_request_budget",
        lambda: fixture_budget,
    )
    request_options = []

    class MockResponse:
        status = http_status
        headers = {"Retry-After": "30", "RateLimit-Policy": TEST_STAGING_KEY,
                   "Set-Cookie": "must-not-be-logged"}

        async def text(self):
            return json.dumps({"success": True, "credits_remaining": 8, "data": {"matches": []}})

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

    class MockSession:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        def get(self, url, **kwargs):
            request_options.append(kwargs)
            return MockResponse()

    async def no_pacing(cls, min_interval=0.65, *, staging_budget=None):
        return None

    monkeypatch.setattr("aiohttp.ClientSession", MockSession)
    monkeypatch.setattr(
        LiveFootballHistoryClient,
        "pace_lfa_request",
        classmethod(no_pacing),
    )
    history_client = LiveFootballHistoryClient(api_key=TEST_STAGING_KEY)
    history_response = await history_client._request_json("/team_matches?team_id=100")
    fixture_response = await FootballDataService(
        api_key=TEST_STAGING_KEY,
    ).fetch_live_fixtures_with_provenance("2026-11-01")

    if http_status == 429:
        assert history_response["error_code"] == fixture_response.error_code == "RATE_LIMITED"
        assert history_budget.rate_limited and fixture_budget.rate_limited
        assert caplog.text.count("'Retry-After': '30'") == 2
        assert caplog.text.count("'RateLimit-Policy': '[REDACTED]'") == 2
        assert TEST_STAGING_KEY not in caplog.text
        assert "must-not-be-logged" not in caplog.text
    else:
        assert history_response["success"] is True
        assert fixture_response.error_code == "NO_MATCHES"
    assert [options["allow_redirects"] for options in request_options] == [False, False]


@pytest.mark.asyncio
async def test_staging_clients_block_real_requests_without_explicit_authorization(monkeypatch):
    monkeypatch.setenv(STAGING_PREFLIGHT_ENV, "1")
    monkeypatch.setenv(STAGING_LFA_KEY_ENV, TEST_STAGING_KEY)
    monkeypatch.setenv("FOOTBALL_API_BASE", DEFAULT_LFA_BASE)
    monkeypatch.setenv(STAGING_REQUEST_LIMIT_ENV, "1")
    monkeypatch.delenv(STAGING_LIVE_REQUESTS_ENV, raising=False)
    history_budget = StagingRequestBudget(limit=1)
    fixture_budget = StagingRequestBudget(limit=1)
    monkeypatch.setattr(
        "team_form_integrity_service.get_staging_request_budget",
        lambda: history_budget,
    )
    monkeypatch.setattr(
        "football_ingestion.get_staging_request_budget",
        lambda: fixture_budget,
    )

    def unexpected_network_call(*args, **kwargs):
        raise AssertionError("A live provider request must be blocked before HTTP.")

    monkeypatch.setattr("aiohttp.ClientSession", unexpected_network_call)
    history_client = LiveFootballHistoryClient()
    history_result = await history_client._request_json("/team_matches?team_id=100")
    fixture_result = await FootballDataService().fetch_live_fixtures_with_provenance("2026-11-01")

    assert history_result["error_code"] == "LIVE_PROVIDER_REQUESTS_DISABLED"
    assert fixture_result.error_code == "LIVE_PROVIDER_REQUESTS_DISABLED"
    assert history_budget.requests_made == 0
    assert fixture_budget.requests_made == 0


@pytest.mark.asyncio
async def test_staging_mode_stops_immediately_on_429_and_redacts_logs(monkeypatch, caplog):
    monkeypatch.setenv(STAGING_PREFLIGHT_ENV, "1")
    monkeypatch.setenv(STAGING_LFA_KEY_ENV, TEST_STAGING_KEY)
    monkeypatch.setenv(STAGING_REQUEST_LIMIT_ENV, "3")
    monkeypatch.setenv(STAGING_LIVE_REQUESTS_ENV, "1")
    monkeypatch.setenv("FOOTBALL_API_BASE", DEFAULT_LFA_BASE)
    calls = []

    async def rate_limited(url):
        calls.append(url)
        return 429, {"success": False, "message": f"Rejected {TEST_STAGING_KEY}"}

    client = LiveFootballHistoryClient(http_get=rate_limited)
    fixture_service = FootballDataService()
    assert fixture_service.staging_request_budget is client.request_budget
    result = await client._request_json(f"/team_matches?api_key={TEST_STAGING_KEY}")
    assert result["error_code"] == "RATE_LIMITED"
    assert (await client._request_json("/team_matches"))["error_code"] == "RATE_LIMITED"
    next_fixture = await fixture_service.fetch_live_fixtures_with_provenance("2026-12-28")
    assert next_fixture.error_code == "RATE_LIMITED"
    assert len(calls) == 1
    assert get_staging_request_budget().requests_made == 1
    assert TEST_STAGING_KEY not in caplog.text
    assert TEST_STAGING_KEY not in result["error_message"]


def test_opted_in_live_provider_test_refuses_non_staging_mode(tmp_path):
    env = os.environ.copy()
    env.pop(STAGING_PREFLIGHT_ENV, None)
    env.pop(STAGING_LFA_KEY_ENV, None)
    env.pop(STAGING_REQUEST_LIMIT_ENV, None)
    env.pop(STAGING_LIVE_REQUESTS_ENV, None)
    env["SPORTYMILL_RUN_LIVE_PROVIDER_TESTS"] = "1"
    env["SPORTYMILL_TEST_DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "tests/integration/test_football_api.py::test_live_api_connectivity",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0
    assert "fail-closed staging preflight mode" in result.stdout + result.stderr


def test_request_ceiling_is_shared_under_concurrent_reservations():
    from concurrent.futures import ThreadPoolExecutor

    budget = StagingRequestBudget(limit=48)
    with ThreadPoolExecutor(max_workers=16) as workers:
        approvals = list(workers.map(lambda _: budget.reserve(), range(128)))
    assert sum(approvals) == budget.requests_made == 48
    assert not budget.reserve()
