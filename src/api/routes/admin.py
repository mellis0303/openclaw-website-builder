"""Admin dashboard API routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import and_, func, select

from src.config import settings
from src.database import AsyncSessionFactory
from src.models.agent_log import AgentLog
from src.models.business import Business, BusinessStatus
from src.models.conversation import ConversationMessage, MessageChannel, MessageDirection
from src.models.demo_site import DemoSite

router = APIRouter(prefix="/admin", tags=["admin"])


async def verify_admin_token(authorization: str = Header(...)) -> None:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header")
    token = authorization.split(" ", 1)[1]
    if token != settings.ADMIN_API_KEY:
        raise HTTPException(status_code=403, detail="Invalid admin token")


def _extract_note_payload(business: Business, agent: str, note_type: str, payload_key: str | None = None):
    notes = business.agent_notes if isinstance(business.agent_notes, list) else []
    for note in reversed(notes):
        if not isinstance(note, dict):
            continue
        if str(note.get("agent") or "") != agent:
            continue
        if str(note.get("type") or "") != note_type:
            continue
        if payload_key:
            value = note.get(payload_key)
            return value if value is not None else {}
        return note
    return {}


def _message_excerpt(value: str | None, limit: int = 180) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _resolved_demo_url(demo_site_url: str | None, demo_site_slug: str | None) -> str | None:
    if demo_site_url:
        return demo_site_url
    slug = str(demo_site_slug or "").strip()
    base = settings.DEMO_SITE_BASE_URL.strip().rstrip("/")
    if not slug or not base:
        return None
    return f"{base}/demo/{slug}"


@router.get("/pipeline", dependencies=[Depends(verify_admin_token)])
async def get_pipeline_stats() -> dict[str, dict[str, int]]:
    async with AsyncSessionFactory() as session:
        result = await session.execute(select(Business.status, func.count(Business.id)).group_by(Business.status))
    counts = {row[0].value: int(row[1]) for row in result.all()}
    return {"pipeline": counts}


@router.get("/revenue", dependencies=[Depends(verify_admin_token)])
async def get_revenue_stats() -> dict[str, float | int]:
    async with AsyncSessionFactory() as session:
        active_result = await session.execute(
            select(func.count(Business.id)).where(
                and_(Business.status == BusinessStatus.CLOSED_WON, Business.payment_status == "active")
            )
        )
        mrr_result = await session.execute(
            select(func.sum(Business.monthly_price)).where(
                and_(Business.status == BusinessStatus.CLOSED_WON, Business.payment_status == "active")
            )
        )

        month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        new_result = await session.execute(
            select(func.count(Business.id)).where(
                and_(Business.status == BusinessStatus.CLOSED_WON, Business.closed_at >= month_start)
            )
        )
        one_time_count_result = await session.execute(
            select(func.count(Business.id)).where(
                and_(Business.status == BusinessStatus.CLOSED_WON, Business.payment_status == "paid_one_time")
            )
        )
        one_time_rev_result = await session.execute(
            select(func.sum(Business.monthly_price)).where(
                and_(
                    Business.status == BusinessStatus.CLOSED_WON,
                    Business.payment_status == "paid_one_time",
                    Business.closed_at >= month_start,
                )
            )
        )

    return {
        "active_subscribers": int(active_result.scalar() or 0),
        "mrr": float(mrr_result.scalar() or 0),
        "new_this_month": int(new_result.scalar() or 0),
        "one_time_customers": int(one_time_count_result.scalar() or 0),
        "one_time_revenue_month": float(one_time_rev_result.scalar() or 0),
    }


@router.get("/businesses", dependencies=[Depends(verify_admin_token)])
async def list_businesses(
    status: Optional[str] = Query(None),
    city: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, list[dict[str, object]]]:
    async with AsyncSessionFactory() as session:
        query = select(Business).order_by(Business.created_at.desc()).limit(limit).offset(offset)
        if status:
            try:
                status_enum = BusinessStatus(status)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid status: {status}") from exc
            query = query.where(Business.status == status_enum)
        if city:
            query = query.where(Business.city.ilike(f"%{city}%"))
        result = await session.execute(query)
        businesses = result.scalars().all()

        latest_outbound: dict[UUID, ConversationMessage] = {}
        latest_demo: dict[UUID, DemoSite] = {}
        business_ids = [business.id for business in businesses]
        if business_ids:
            msg_result = await session.execute(
                select(ConversationMessage)
                .where(ConversationMessage.business_id.in_(business_ids))
                .where(ConversationMessage.direction == MessageDirection.OUTBOUND)
                .order_by(ConversationMessage.created_at.desc())
            )
            for message in msg_result.scalars().all():
                if message.business_id in latest_outbound:
                    continue
                latest_outbound[message.business_id] = message

            demo_result = await session.execute(
                select(DemoSite)
                .where(DemoSite.business_id.in_(business_ids))
                .order_by(DemoSite.created_at.desc())
            )
            for demo in demo_result.scalars().all():
                if demo.business_id in latest_demo:
                    continue
                latest_demo[demo.business_id] = demo

    payload = [
        {
            "id": str(b.id),
            "name": b.business_name,
            "status": b.status.value,
            "category": b.category,
            "city": b.city,
            "state": b.state,
            "outreach_channel": b.outreach_channel.value if b.outreach_channel else None,
            "outreach_count": b.outreach_count,
            "demo_site_slug": b.demo_site_slug or (latest_demo[b.id].slug if b.id in latest_demo else None),
            "demo_site_url": _resolved_demo_url(
                b.demo_site_url,
                b.demo_site_slug or (latest_demo[b.id].slug if b.id in latest_demo else None),
            ),
            "demo_html_available": bool(latest_demo[b.id].html_content) if b.id in latest_demo else False,
            "payment_status": b.payment_status,
            "website_score": b.website_score,
            "site_quality_score": int(_extract_note_payload(b, "builder", "site_quality").get("score") or 0),
            "signal_quality_score": int(_extract_note_payload(b, "intel", "signal_quality").get("score") or 0),
            "last_outreach_excerpt": _message_excerpt(
                latest_outbound[b.id].body if b.id in latest_outbound else ""
            ),
            "last_outreach_at": (
                latest_outbound[b.id].created_at.isoformat()
                if b.id in latest_outbound and latest_outbound[b.id].created_at
                else None
            ),
            "created_at": b.created_at.isoformat() if b.created_at else None,
        }
        for b in businesses
    ]
    return {"businesses": payload}


@router.get("/businesses/{business_id}", dependencies=[Depends(verify_admin_token)])
async def get_business_detail(business_id: str) -> dict[str, object]:
    try:
        business_uuid = UUID(business_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid business id") from exc

    async with AsyncSessionFactory() as session:
        result = await session.execute(select(Business).where(Business.id == business_uuid))
        business = result.scalar_one_or_none()
        demo_result = await session.execute(
            select(DemoSite)
            .where(DemoSite.business_id == business_uuid)
            .order_by(DemoSite.created_at.desc())
            .limit(1)
        )
        latest_demo = demo_result.scalar_one_or_none()

    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")

    demo_slug = business.demo_site_slug or (latest_demo.slug if latest_demo else None)
    demo_url = _resolved_demo_url(business.demo_site_url, demo_slug)

    return {
        "business": {
            "id": str(business.id),
            "name": business.business_name,
            "status": business.status.value,
            "category": business.category,
            "city": business.city,
            "state": business.state,
            "address": business.address,
            "phone": business.phone or business.owner_phone,
            "owner_name": business.owner_name,
            "owner_email": business.owner_email,
            "outreach_channel": business.outreach_channel.value if business.outreach_channel else None,
            "outreach_count": business.outreach_count,
            "demo_site_slug": demo_slug,
            "demo_site_url": demo_url,
            "demo_html_available": bool(latest_demo and latest_demo.html_content),
            "demo_preview_url": latest_demo.preview_url if latest_demo else None,
            "demo_site_screenshot_url": business.demo_site_screenshot_url,
            "production_domain": business.production_domain,
            "payment_status": business.payment_status,
            "website_score": business.website_score,
            "site_quality_score": _extract_note_payload(business, "builder", "site_quality").get("score"),
            "site_quality_gaps": _extract_note_payload(business, "builder", "site_quality").get("gaps") or [],
            "signal_quality_score": _extract_note_payload(business, "intel", "signal_quality").get("score"),
            "signal_quality_grade": _extract_note_payload(business, "intel", "signal_quality").get("grade"),
            "signal_quality_missing": _extract_note_payload(business, "intel", "signal_quality").get("missing_signals")
            or [],
            "monthly_payment_link": _extract_note_payload(
                business, "outreach", "payment_options", "monthly_url"
            )
            or business.stripe_payment_link,
            "one_time_payment_link": _extract_note_payload(
                business, "outreach", "payment_options", "one_time_url"
            )
            or "",
            "created_at": business.created_at.isoformat() if business.created_at else None,
            "updated_at": business.updated_at.isoformat() if business.updated_at else None,
            "first_contacted_at": business.first_contacted_at.isoformat() if business.first_contacted_at else None,
            "last_contacted_at": business.last_contacted_at.isoformat() if business.last_contacted_at else None,
        }
    }


@router.get("/insights", dependencies=[Depends(verify_admin_token)])
async def get_insights() -> dict[str, object]:
    async with AsyncSessionFactory() as session:
        demo_rows_result = await session.execute(select(func.count(DemoSite.id)))
        demo_rows = int(demo_rows_result.scalar() or 0)

        demo_rows_with_html_result = await session.execute(
            select(func.count(DemoSite.id)).where(DemoSite.html_content.is_not(None))
        )
        demo_rows_with_html = int(demo_rows_with_html_result.scalar() or 0)

        businesses_with_links_result = await session.execute(
            select(func.count(Business.id)).where(
                (Business.demo_site_url.is_not(None)) | (Business.demo_site_slug.is_not(None))
            )
        )
        businesses_with_links = int(businesses_with_links_result.scalar() or 0)

        site_built_result = await session.execute(
            select(func.count(Business.id)).where(Business.status == BusinessStatus.SITE_BUILT)
        )
        site_built_count = int(site_built_result.scalar() or 0)

        contacted_result = await session.execute(
            select(func.count(Business.id)).where(Business.first_contacted_at.is_not(None))
        )
        contacted_count = int(contacted_result.scalar() or 0)

        outbound_total_result = await session.execute(
            select(func.count(ConversationMessage.id)).where(ConversationMessage.direction == MessageDirection.OUTBOUND)
        )
        outbound_total = int(outbound_total_result.scalar() or 0)

        outbound_email_result = await session.execute(
            select(func.count(ConversationMessage.id)).where(
                and_(
                    ConversationMessage.direction == MessageDirection.OUTBOUND,
                    ConversationMessage.channel == MessageChannel.EMAIL,
                )
            )
        )
        outbound_email = int(outbound_email_result.scalar() or 0)

        outbound_sms_result = await session.execute(
            select(func.count(ConversationMessage.id)).where(
                and_(
                    ConversationMessage.direction == MessageDirection.OUTBOUND,
                    ConversationMessage.channel == MessageChannel.SMS,
                )
            )
        )
        outbound_sms = int(outbound_sms_result.scalar() or 0)

        inbound_total_result = await session.execute(
            select(func.count(ConversationMessage.id)).where(ConversationMessage.direction == MessageDirection.INBOUND)
        )
        inbound_total = int(inbound_total_result.scalar() or 0)

        latest_outbound_result = await session.execute(
            select(func.max(ConversationMessage.created_at)).where(
                ConversationMessage.direction == MessageDirection.OUTBOUND
            )
        )
        latest_outbound = latest_outbound_result.scalar()

        recent_messages_result = await session.execute(
            select(
                ConversationMessage.id,
                ConversationMessage.business_id,
                Business.business_name,
                ConversationMessage.direction,
                ConversationMessage.channel,
                ConversationMessage.subject,
                ConversationMessage.body,
                ConversationMessage.created_at,
            )
            .join(Business, Business.id == ConversationMessage.business_id)
            .order_by(ConversationMessage.created_at.desc())
            .limit(25)
        )

        recent_agent_actions_result = await session.execute(
            select(
                AgentLog.id,
                AgentLog.agent_name,
                AgentLog.action,
                AgentLog.status,
                AgentLog.error_message,
                AgentLog.business_id,
                AgentLog.created_at,
            )
            .order_by(AgentLog.created_at.desc())
            .limit(40)
        )

    recent_messages = [
        {
            "id": str(row.id),
            "business_id": str(row.business_id),
            "business_name": row.business_name,
            "direction": row.direction.value if row.direction else "unknown",
            "channel": row.channel.value if row.channel else "unknown",
            "subject": row.subject,
            "body_excerpt": _message_excerpt(row.body),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in recent_messages_result.all()
    ]

    recent_agent_actions = [
        {
            "id": str(row.id),
            "agent_name": row.agent_name,
            "action": row.action,
            "status": row.status,
            "error_message": _message_excerpt(row.error_message or "", limit=220),
            "business_id": str(row.business_id) if row.business_id else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in recent_agent_actions_result.all()
    ]

    return {
        "websites": {
            "site_built_status_count": site_built_count,
            "demo_rows": demo_rows,
            "demo_rows_with_html": demo_rows_with_html,
            "businesses_with_demo_link": businesses_with_links,
        },
        "outreach": {
            "ever_contacted": contacted_count,
            "outbound_total": outbound_total,
            "outbound_email": outbound_email,
            "outbound_sms": outbound_sms,
            "inbound_total": inbound_total,
            "latest_outbound_at": latest_outbound.isoformat() if latest_outbound else None,
        },
        "recent_messages": recent_messages,
        "recent_agent_actions": recent_agent_actions,
    }


@router.get("/businesses/{business_id}/conversation", dependencies=[Depends(verify_admin_token)])
async def get_conversation(business_id: str) -> dict[str, list[dict[str, object]]]:
    try:
        business_uuid = UUID(business_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid business id") from exc

    async with AsyncSessionFactory() as session:
        result = await session.execute(
            select(ConversationMessage)
            .where(ConversationMessage.business_id == business_uuid)
            .order_by(ConversationMessage.created_at.asc())
        )
        messages = result.scalars().all()

    return {
        "messages": [
            {
                "id": str(m.id),
                "direction": m.direction.value,
                "channel": m.channel.value,
                "subject": m.subject,
                "body": m.body,
                "classification": m.reply_classification.value if m.reply_classification else None,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in messages
        ]
    }


@router.get("/agents/health", dependencies=[Depends(verify_admin_token)])
async def get_agent_health() -> dict[str, dict[str, object]]:
    agents = ["scout", "intel", "builder", "outreach", "closer", "payments"]
    async with AsyncSessionFactory() as session:
        payload: dict[str, dict[str, object]] = {}
        for agent in agents:
            last_result = await session.execute(
                select(AgentLog)
                .where(AgentLog.agent_name == agent)
                .order_by(AgentLog.created_at.desc())
                .limit(1)
            )
            last_log = last_result.scalar_one_or_none()

            err_result = await session.execute(
                select(func.count(AgentLog.id)).where(
                    and_(
                        AgentLog.agent_name == agent,
                        AgentLog.status == "failure",
                        AgentLog.created_at >= datetime.now(UTC) - timedelta(hours=1),
                    )
                )
            )
            errors = int(err_result.scalar() or 0)

            healthy = bool(
                last_log
                and last_log.created_at >= datetime.now(UTC) - timedelta(minutes=30)
                and errors < 5
            )
            if last_log is None:
                degraded_reason = "no activity yet"
            elif last_log.created_at < datetime.now(UTC) - timedelta(minutes=30):
                degraded_reason = "no recent activity in last 30 minutes"
            elif errors >= 5:
                degraded_reason = f"{errors} failures in last hour"
            else:
                degraded_reason = None

            payload[agent] = {
                "last_activity": last_log.created_at.isoformat() if last_log else None,
                "last_status": last_log.status if last_log else "unknown",
                "errors_last_hour": errors,
                "healthy": healthy,
                "degraded_reason": degraded_reason,
            }

    return {"agents": payload}
