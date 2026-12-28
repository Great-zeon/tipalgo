import pytest
from fastapi import HTTPException
from starlette.requests import Request


@pytest.mark.asyncio
async def test_preview_mode_disables_payment_initialize_and_verification(monkeypatch):
    import main

    monkeypatch.setattr(main.config, "PREVIEW_MODE", True)
    with pytest.raises(HTTPException) as init_error:
        await main.payment_initialize(main.PaymentInitRequest(), user=None, db=None)
    assert init_error.value.status_code == 503

    with pytest.raises(HTTPException) as verify_error:
        await main.payment_verify("preview-reference", user=None, db=None)
    assert verify_error.value.status_code == 503


@pytest.mark.asyncio
async def test_preview_mode_disables_paystack_webhook(monkeypatch):
    import main

    monkeypatch.setattr(main.config, "PREVIEW_MODE", True)
    request = Request({"type": "http", "method": "POST", "path": "/webhook/paystack", "headers": []})
    with pytest.raises(HTTPException) as error:
        await main.paystack_webhook(request, db=None)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_preview_mode_requires_explicit_demo_password(monkeypatch):
    import main

    monkeypatch.setattr(main.config, "PREVIEW_MODE", True)
    monkeypatch.delenv("TIPALGO_DEFAULT_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="explicit TIPALGO_DEFAULT_PASSWORD"):
        await main.ensure_whitelisted_users(db=None)


def test_preview_html_uses_no_index_and_preview_banner(monkeypatch, tmp_path):
    import main

    monkeypatch.setattr(main.config, "PREVIEW_MODE", True)
    page = tmp_path / "preview.html"
    page.write_text(
        '<html><head><meta name="robots" content="index, follow"></head>'
        '<body><div id="previewEnvironmentBanner" hidden>STAGING PREVIEW</div></body></html>',
        encoding="utf-8",
    )
    response = main._render_seo_html(page)
    assert 'name="robots" content="noindex, nofollow"' in response.body.decode()
    assert 'id="previewEnvironmentBanner">' in response.body.decode()



@pytest.mark.asyncio
async def test_preview_requires_an_account_for_pro_access(monkeypatch):
    import main

    monkeypatch.setattr(main.config, "PREVIEW_MODE", True)
    with pytest.raises(HTTPException) as error:
        await main.get_demo_token(db=None)
    assert error.value.status_code == 404
