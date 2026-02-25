"""Admin API tests."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from src.api.main import app
from src.config import settings
from src.models.business import Business, BusinessStatus
from src.models.conversation import ConversationMessage, MessageChannel, MessageDirection
from src.models.demo_site import DemoSite


def test_admin_pipeline_endpoint(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.admin.AsyncSessionFactory", session_factory)

    session.add_all(
        [
            Business(business_name="A", status=BusinessStatus.DISCOVERED),
            Business(business_name="B", status=BusinessStatus.CONTACTED),
            Business(business_name="C", status=BusinessStatus.CONTACTED),
        ]
    )

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get("/admin/pipeline", headers={"Authorization": "Bearer test-admin-token"})
    assert response.status_code == 200
    data = response.json()["pipeline"]
    assert data["discovered"] == 1
    assert data["contacted"] == 2


def test_admin_business_detail_endpoint(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.admin.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Metro Plumbing",
        status=BusinessStatus.SITE_BUILT,
        category="plumber",
        city="Austin",
        state="TX",
        demo_site_url="https://api.example.com/demo/metro-plumbing-1234",
        production_domain="https://api.example.com/demo/metro-plumbing-1234",
    )
    session.add(business)

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get(
        f"/admin/businesses/{business.id}",
        headers={"Authorization": "Bearer test-admin-token"},
    )
    assert response.status_code == 200
    payload = response.json()["business"]
    assert payload["id"] == str(business.id)
    assert payload["name"] == "Metro Plumbing"
    assert payload["demo_site_url"] == "https://api.example.com/demo/metro-plumbing-1234"


def test_admin_businesses_includes_latest_outreach_excerpt(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.admin.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="North Star Electric",
        status=BusinessStatus.CONTACTED,
        category="electrician",
        city="Austin",
        state="TX",
    )
    session.add(business)

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.flush())
    session.add(
        ConversationMessage(
            business_id=business.id,
            direction=MessageDirection.OUTBOUND,
            channel=MessageChannel.EMAIL,
            subject="Demo ready",
            body="Here is your demo and pricing options for launch.",
            sequence_number=1,
        )
    )
    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get("/admin/businesses", headers={"Authorization": "Bearer test-admin-token"})
    assert response.status_code == 200
    item = next(row for row in response.json()["businesses"] if row["id"] == str(business.id))
    assert item["last_outreach_excerpt"].startswith("Here is your demo")
    assert item["last_outreach_at"] is not None


def test_admin_businesses_resolves_demo_url_from_slug(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.admin.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Westside Electric",
        status=BusinessStatus.SITE_BUILT,
        demo_site_slug="westside-electric-1234abcd",
        demo_site_url=None,
    )
    session.add(business)

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get("/admin/businesses", headers={"Authorization": "Bearer test-admin-token"})
    assert response.status_code == 200
    item = next(row for row in response.json()["businesses"] if row["id"] == str(business.id))
    assert item["demo_site_url"] == f"{settings.DEMO_SITE_BASE_URL}/demo/{business.demo_site_slug}"


def test_admin_insights_endpoint(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.admin.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Blue Ridge Plumbing",
        status=BusinessStatus.SITE_BUILT,
        demo_site_slug="blue-ridge-plumbing-deadbeef",
        first_contacted_at=datetime(2026, 2, 25, 11, 0, tzinfo=UTC),
    )
    session.add(business)

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.flush())
    session.add(
        DemoSite(
            business_id=business.id,
            slug="blue-ridge-plumbing-deadbeef",
            template_name="premium",
            preview_url="https://api.example.com/demo/blue-ridge-plumbing-deadbeef",
            html_content="<html><body>Hello</body></html>",
        )
    )
    session.add(
        ConversationMessage(
            business_id=business.id,
            direction=MessageDirection.OUTBOUND,
            channel=MessageChannel.EMAIL,
            subject="Your website is ready",
            body="We built your site and can launch this week.",
            sequence_number=1,
        )
    )
    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.get("/admin/insights", headers={"Authorization": "Bearer test-admin-token"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["websites"]["demo_rows"] >= 1
    assert payload["websites"]["demo_rows_with_html"] >= 1
    assert payload["outreach"]["ever_contacted"] >= 1
    assert payload["outreach"]["outbound_total"] >= 1
    assert payload["outreach"]["outbound_email"] >= 1
    assert len(payload["recent_messages"]) >= 1
    assert len(payload["recent_agent_actions"]) >= 0


def test_admin_health_includes_degraded_reason(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.admin.AsyncSessionFactory", session_factory)
    monkeypatch.setattr(
        "src.api.routes.admin.datetime",
        type(
            "FrozenDateTime",
            (),
            {
                "now": staticmethod(lambda tz=None: datetime(2026, 2, 25, 12, 0, tzinfo=UTC)),
            },
        ),
    )

    # No agent logs present -> all agents should report explicit degraded reason.
    client = TestClient(app)
    response = client.get("/admin/agents/health", headers={"Authorization": "Bearer test-admin-token"})
    assert response.status_code == 200
    intel = response.json()["agents"]["intel"]
    assert intel["healthy"] is False
    assert intel["degraded_reason"] == "no activity yet"
