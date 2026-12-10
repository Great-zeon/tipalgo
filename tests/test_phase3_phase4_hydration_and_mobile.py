import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import main as m
from team_form_integrity_service import LiveFootballHistoryClient, TeamFormIntegrityEngine


ROOT_DIR = Path(__file__).resolve().parent.parent


class TestPhase3HydrationCoalescingAndReEvaluation:
    @pytest.mark.asyncio
    async def test_single_flight_coalescing_prevents_duplicate_team_sync(self):
        client = LiveFootballHistoryClient(api_key="test-key")
        client.is_configured = lambda: True
        engine = TeamFormIntegrityEngine(client=client)
        call_count = 0

        async def _fake_sync(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            await asyncio.sleep(0.05)
            return [], None

        engine.sync_team_history_if_needed = _fake_sync
        fx = {
            "external_id": "700001",
            "home_team": "Alpha FC",
            "away_team": "Beta FC",
            "home_team_id": "101",
            "away_team_id": "102",
            "match_date": datetime(2026, 12, 10, 15, 0),
        }

        res1, res2 = await asyncio.gather(
            engine.hydrate_fixtures_batch(None, [fx], sync_candidate_slice=[fx], allow_live_fetch=True),
            engine.hydrate_fixtures_batch(None, [fx], sync_candidate_slice=[fx], allow_live_fetch=True),
        )
        assert "700001" in res1 and "700001" in res2
        # 2 unique teams (101, 102) -> exactly 2 upstream calls total, NOT 4
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_hydrate_forms_returns_re_evaluated_predictions(self, tmp_path: Path):
        from migrations import migrator
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

        db_path = tmp_path / "hydrate_reeval.db"
        migrator.upgrade_sqlite_all(db_path)
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        ready_bundle = {
            "home_form": ["W", "W", "D", "W", "W"],
            "home_venue_form": ["W", "W", "W", "D", "W"],
            "away_form": ["L", "L", "D", "L", "W"],
            "away_venue_form": ["L", "L", "L", "D", "L"],
            "form_completeness": {},
            "form_provider": "live-football-api",
        }

        class _FakeHydrateEngine:
            async def hydrate_fixtures_batch(self, *args, **kwargs):
                return {"700002": ready_bundle}

        import team_form_integrity_service as tfi
        orig_get_engine = tfi.get_team_form_integrity_engine
        tfi.get_team_form_integrity_engine = lambda: _FakeHydrateEngine()

        async def _override_db():
            async with SessionLocal() as s:
                yield s

        m.app.dependency_overrides[m.get_db] = _override_db
        try:
            transport = ASGITransport(app=m.app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    "/api/calendar/hydrate-forms",
                    json={
                        "fixtures": [
                            {
                                "external_id": "700002",
                                "home_team": "Arsenal",
                                "away_team": "Bournemouth",
                                "home_team_id": "101",
                                "away_team_id": "102",
                                "league_id": "47",
                                "match_date_utc": "2026-12-10T15:00:00Z",
                                "home_odds": 1.55,
                                "draw_odds": 4.10,
                                "away_odds": 5.80,
                            }
                        ]
                    },
                )
                assert resp.status_code == 200
                data = resp.json()
                assert "forms" in data and "700002" in data["forms"]
                assert "predictions" in data and "700002" in data["predictions"]
                pred = data["predictions"]["700002"]
                assert pred["form_readiness"]["readiness"] == "READY"
                assert pred["prediction_status"] in ("READY", "BLOCKED")
        finally:
            tfi.get_team_form_integrity_engine = orig_get_engine
            m.app.dependency_overrides.pop(m.get_db, None)
            await engine.dispose()

    @pytest.mark.asyncio
    async def test_one_pending_fixture_does_not_block_other_predictions(self, tmp_path: Path, monkeypatch):
        from migrations import migrator
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

        db_path = tmp_path / "hydrate_mixed_pending.db"
        migrator.upgrade_sqlite_all(db_path)
        db_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        SessionLocal = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
        ready_bundle = {
            "home_form": ["W"] * 5, "home_venue_form": ["W"] * 5,
            "away_form": ["D"] * 5, "away_venue_form": ["D"] * 5,
            "home_venue_listed_form": [], "away_venue_listed_form": [],
            "form_completeness": {}, "form_provider": "live-football-api",
        }
        partial_bundle = {
            "home_form": ["W", "D"], "home_venue_form": [],
            "away_form": ["L"], "away_venue_form": [],
            "home_venue_listed_form": [], "away_venue_listed_form": [],
            "form_completeness": {}, "form_provider": "live-football-api",
        }

        class _FakeHydrateEngine:
            async def hydrate_fixtures_batch(self, *args, **kwargs):
                return {"700003": partial_bundle, "700004": ready_bundle}

        import team_form_integrity_service as tfi
        monkeypatch.setattr(tfi, "get_team_form_integrity_engine", lambda: _FakeHydrateEngine())
        reevaluated_ids = []

        async def _fake_format(proxies, *args, **kwargs):
            reevaluated_ids.extend(proxy.external_id for proxy in proxies)
            return ([{"external_id": proxy.external_id, "prediction_status": "READY"} for proxy in proxies], None)

        async def _skip_background(*args, **kwargs):
            return None

        monkeypatch.setattr(m, "format_fixture_cards_helper", _fake_format)
        monkeypatch.setattr(m, "_run_calendar_form_hydration_job", _skip_background)
        m._calendar_form_jobs_done.pop("700003", None)
        m._calendar_form_jobs_active.discard("700003")

        async def _override_db():
            async with SessionLocal() as session:
                yield session

        m.app.dependency_overrides[m.get_db] = _override_db
        try:
            transport = ASGITransport(app=m.app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post("/api/calendar/hydrate-forms", json={"fixtures": [
                    {"external_id": "700003", "home_team": "Partial Home", "away_team": "Partial Away",
                     "home_team_id": "301", "away_team_id": "302", "league_id": "TEST",
                     "match_date_utc": "2026-12-10T15:00:00Z"},
                    {"external_id": "700004", "home_team": "Ready Home", "away_team": "Ready Away",
                     "home_team_id": "401", "away_team_id": "402", "league_id": "TEST",
                     "match_date_utc": "2026-12-10T16:00:00Z"},
                ]})
            assert resp.status_code == 200
            payload = resp.json()
            assert payload["pending_fixtures"] == ["700003"]
            assert "700004" in payload["predictions"]
            assert "700003" not in payload["predictions"]
            assert reevaluated_ids == ["700004"]
        finally:
            m.app.dependency_overrides.pop(m.get_db, None)
            await db_engine.dispose()


class TestPhase4MobileSidebarOverflowFix:
    def test_mobile_betslip_sidebar_hidden_when_closed(self):
        css = (ROOT_DIR / "static" / "style.css").read_text(encoding="utf-8")
        assert "display: none !important;" in css
        assert ".betslip-sidebar.open {\n    display: flex !important;" in css
