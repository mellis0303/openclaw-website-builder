"""Backfill missing enrichment fields for existing businesses."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import and_, or_, select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agents.intel import IntelAgent  # noqa: E402
from src.database import AsyncSessionFactory  # noqa: E402
from src.models.business import Business, BusinessStatus  # noqa: E402


async def run_backfill(limit: int) -> None:
    agent = IntelAgent()
    processed = 0
    try:
        async with AsyncSessionFactory() as session:
            result = await session.execute(
                select(Business)
                .where(
                    and_(
                        Business.status.in_([BusinessStatus.DISCOVERED, BusinessStatus.ENRICHED]),
                        Business.do_not_contact.is_(False),
                        or_(
                            Business.owner_email.is_(None),
                            Business.owner_name.is_(None),
                            Business.business_description.is_(None),
                            Business.reviews_summary.is_(None),
                        ),
                    )
                )
                .order_by(Business.updated_at.asc())
                .limit(limit)
            )
            businesses = result.scalars().all()

            for business in businesses:
                await agent._enrich_business(session, business)
                processed += 1

            await session.commit()
    finally:
        await agent.close()

    print(f"Backfill complete. Processed {processed} business(es).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill enrichment data for existing businesses")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()

    asyncio.run(run_backfill(args.limit))


if __name__ == "__main__":
    main()
