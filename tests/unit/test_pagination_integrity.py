from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient, ASGITransport

import main
from main import app


def test_actionable_daily_fixture_excludes_terminal_and_live_states(monkeypatch):
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    future = SimpleNamespace(
        match_date=now + timedelta(hours=2),
        status="NS",
        provider_status="NS",
        home_score=None,
        away_score=None,
        provider_updated_at=None,
    )
    finished = SimpleNamespace(
        match_date=now - timedelta(hours=1),
        status="FT",
        provider_status="FT",
        home_score=2,
        away_score=1,
        provider_updated_at=now,
    )
    live = SimpleNamespace(
        match_date=now - timedelta(minutes=10),
        status="1H",
        provider_status="1H",
        home_score=1,
        away_score=0,
        provider_updated_at=now,
    )

    monkeypatch.setattr(main, "now_lagos", lambda: now)
    assert main._actionable_daily_fixture(future, now, "2026-12-24") is True
    assert main._actionable_daily_fixture(finished, now, "2026-12-24") is False
    assert main._actionable_daily_fixture(live, now, "2026-12-24") is False
    assert main._actionable_daily_fixture(finished, now, "2026-12-23") is True


def test_daily_slate_version_changes_only_with_identity_or_lifecycle():
    base = SimpleNamespace(
        external_id="900001",
        home_team_id="10",
        away_team_id="20",
        match_date=datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc),
        status="NS",
        provider_status="NS",
        home_score=None,
        away_score=None,
        home_team="A",
        away_team="B",
    )
    changed_status = SimpleNamespace(
        external_id="900001",
        home_team_id="10",
        away_team_id="20",
        match_date=base.match_date,
        status="FT",
        provider_status="FT",
        home_score=1,
        away_score=0,
        home_team="A",
        away_team="B",
    )
    assert main._daily_slate_version([base]) != main._daily_slate_version([changed_status])
    assert main._daily_slate_version([base, base]) == main._daily_slate_version([base])


@pytest.mark.asyncio
@pytest.mark.parametrize("first_refresh, second_refresh", [(False, False), (False, True), (True, False), (True, True)])
async def test_concurrent_refreshes_share_one_provider_evaluation(monkeypatch, first_refresh, second_refresh):
    import asyncio

    calls = []
    gate = asyncio.Event()

    async def fake_provider(_service, target_date):
        calls.append(target_date)
        await gate.wait()
        return SimpleNamespace(success=True, matches=[{"id": "900001"}], user_message="ok")

    monkeypatch.setattr(main, "_fetch_provider_date", fake_provider)
    main._raw_date_inflight.clear()

    first = asyncio.create_task(main._fetch_date_with_raw_cache(SimpleNamespace(), "2026-12-24", refresh=first_refresh))
    await asyncio.sleep(0)
    second = asyncio.create_task(main._fetch_date_with_raw_cache(SimpleNamespace(), "2026-12-24", refresh=second_refresh))
    await asyncio.sleep(0)

    assert len(calls) == 1
    gate.set()
    first_result, second_result = await asyncio.gather(first, second)
    assert first_result is second_result


def _install_fake_slate(monkeypatch, count=146):
    target_date = (datetime.now(timezone.utc).astimezone(ZoneInfo("Africa/Lagos")).date() + timedelta(days=1)).isoformat()
    kickoff_base = datetime.combine(datetime.fromisoformat(target_date).date(), datetime.min.time(), tzinfo=timezone.utc)
    fixtures = [
        SimpleNamespace(
            id=i + 1,
            external_id=str(700000 + i),
            home_team=f"Home {i}",
            away_team=f"Away {i}",
            home_team_id=str(800000 + i * 2),
            away_team_id=str(800001 + i * 2),
            league_id="TEST",
            match_date=kickoff_base + timedelta(minutes=i),
            status="scheduled",
            provider_status="NS",
            home_score=None,
            away_score=None,
        )
        for i in range(count)
    ]

    async def fake_fetch(_service, _target_date, refresh=False, **_kwargs):
        return SimpleNamespace(success=True, matches=fixtures, user_message="test slate") , fixtures

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        return ([{"id": item.id, "external_id": item.external_id,
                 "match_date_wat": item.match_date.isoformat(), "time_wat": "00:00"}
                 for item in items], {})

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    main.calendar_slate_cache.clear()
    return target_date


@pytest.mark.asyncio
async def test_pagination_deterministic_and_no_overlap(monkeypatch):
    """Pagination works offline against a deterministic 146-fixture provider slate."""
    target_date = _install_fake_slate(monkeypatch)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.get(f"/api/calendar/daily-slate?date={target_date}&page=1&limit=10")
        assert r1.status_code == 200
        d1 = r1.json()
        p1_ids = [m["id"] for m in d1["matches"]]
        assert len(p1_ids) == 10

        r2 = await client.get(f"/api/calendar/daily-slate?date={target_date}&page=2&limit=10")
        assert r2.status_code == 200
        d2 = r2.json()
        p2_ids = [m["id"] for m in d2["matches"]]
        assert len(p2_ids) == 10
        assert set(p1_ids).isdisjoint(p2_ids)
        assert d1["page"] == 1
        assert d1["limit"] == 10
        assert d1["total_fixtures"] == 146
        assert d1["total_pages"] == 15
        assert d1["has_more"] is True


@pytest.mark.asyncio
async def test_pagination_limit_clamping(monkeypatch):
    target_date = _install_fake_slate(monkeypatch)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get(f"/api/calendar/daily-slate?date={target_date}&page=1&limit=1000")
        assert r.status_code == 200
        assert r.json()["limit"] == 25
        assert r.json()["page"] == 1


@pytest.mark.asyncio
async def test_pagination_navigates_across_all_fixtures(monkeypatch):
    """A requested page size above the cap is clamped to 25 without gaps or duplicates."""
    target_date = _install_fake_slate(monkeypatch)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        all_ids = []
        page = 1
        while True:
            r = await client.get(f"/api/calendar/daily-slate?date={target_date}&page={page}&limit=50")
            assert r.status_code == 200
            data = r.json()
            assert data["limit"] == 25
            for match in data["matches"]:
                assert match["id"] not in all_ids
                all_ids.append(match["id"])
            if not data["has_more"]:
                break
            page += 1

        assert len(all_ids) == 146
        assert page == 6  # 25 x 5 + 21 = 146
