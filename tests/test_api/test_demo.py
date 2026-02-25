"""Public demo page route tests."""

from __future__ import annotations

import asyncio
import uuid

from fastapi.testclient import TestClient

from src.api.main import app
from src.models.business import Business, BusinessStatus
from src.models.demo_site import DemoSite


def test_demo_route_serves_html(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.demo.AsyncSessionFactory", session_factory)

    business = Business(
        id=uuid.uuid4(),
        business_name="ACME",
        status=BusinessStatus.SITE_BUILT,
    )
    session.add(business)

    demo = DemoSite(
        business_id=business.id,
        slug="acme-demo-1234abcd",
        template_name="premium",
        preview_url="https://example.com",
        html_content="<html><body><h1>ACME</h1></body></html>",
    )
    session.add(demo)
    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get("/demo/acme-demo-1234abcd")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "<h1>ACME</h1>" in response.text


def test_demo_route_handles_invalid_unicode_without_500(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.demo.AsyncSessionFactory", session_factory)

    business = Business(
        id=uuid.uuid4(),
        business_name="Broken Unicode Co",
        status=BusinessStatus.SITE_BUILT,
    )
    session.add(business)

    demo = DemoSite(
        business_id=business.id,
        slug="broken-unicode-1234abcd",
        template_name="premium",
        preview_url="https://example.com",
        html_content="<html><body>\udcff</body></html>",
    )
    session.add(demo)
    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get("/demo/broken-unicode-1234abcd")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert b"\xef\xbf\xbd" in response.content
