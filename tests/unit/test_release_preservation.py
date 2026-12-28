from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from starlette.requests import Request


@pytest.mark.asyncio
@pytest.mark.parametrize("account_exists", [False, True])
async def test_preserved_login_rejects_default_password_without_writing(monkeypatch, account_exists):
    import main

    monkeypatch.setattr(main.config, "PRESERVE_EXISTING_DATABASE", True)
    monkeypatch.setattr(main.config, "MASTER_PASSWORD_BYPASS_ENABLED", False)
    monkeypatch.setattr(main.config, "ALLOWED_USERNAMES", ["test-release-user"])
    monkeypatch.setenv("TIPALGO_DEFAULT_PASSWORD", "test-default-password")
    seed = AsyncMock()
    monkeypatch.setattr(main, "ensure_whitelisted_users", seed)
    original_hash = main.hash_password("test-existing-password")
    user = SimpleNamespace(username="test-release-user", password_hash=original_hash) if account_exists else None
    db = AsyncMock()
    db.execute.return_value = Mock(scalar_one_or_none=Mock(return_value=user))
    request = Request({"type": "http", "method": "POST", "path": "/auth/login", "headers": []})

    with pytest.raises(HTTPException) as error:
        await main.login_user(main.LoginRequest(username="test-release-user", password="test-default-password"), request, db)

    assert error.value.status_code == 401
    seed.assert_not_called()
    db.commit.assert_not_called()
    if user:
        assert user.password_hash == original_hash


@pytest.mark.asyncio
async def test_preserved_login_accepts_existing_password_without_changing_account(monkeypatch):
    import main

    monkeypatch.setattr(main.config, "PRESERVE_EXISTING_DATABASE", True)
    monkeypatch.setattr(main.config, "ALLOWED_USERNAMES", ["test-release-user"])
    expiry = datetime(2030, 1, 1, tzinfo=timezone.utc)
    original_hash = main.hash_password("test-existing-password")
    user = SimpleNamespace(
        id=1, username="test-release-user", email="test@example.com", phone_number=None,
        password_hash=original_hash, subscription_tier="pro", subscription_expiry=expiry,
        bankroll=0, personality_mode="PROFESSIONAL", locale="NG", is_admin=False,
    )
    db = AsyncMock()
    db.execute.return_value = Mock(scalar_one_or_none=Mock(return_value=user))
    request = Request({"type": "http", "method": "POST", "path": "/auth/login", "headers": []})

    result = await main.login_user(main.LoginRequest(username=user.username, password="test-existing-password"), request, db)

    assert result["access_token"]
    assert result["user"]["tier"] == "pro"
    assert user.password_hash == original_hash
    assert user.subscription_expiry == expiry
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_disabled_payments_block_checkout_verification_and_webhook(monkeypatch):
    import main

    monkeypatch.setattr(main.config, "PREVIEW_MODE", False)
    monkeypatch.setattr(main.config, "PAYMENTS_ENABLED", False)
    request = Request({"type": "http", "method": "POST", "path": "/webhook/paystack", "headers": []})

    with pytest.raises(HTTPException) as initialize:
        await main.payment_initialize(main.PaymentInitRequest(), user=None, db=None)
    with pytest.raises(HTTPException) as verify:
        await main.payment_verify("test-reference", user=None, db=None)
    with pytest.raises(HTTPException) as webhook:
        await main.paystack_webhook(request, db=None)

    assert initialize.value.status_code == verify.value.status_code == 503
    assert webhook.value.status_code == 404
