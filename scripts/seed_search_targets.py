"""Seed the search_targets table with category + geography combinations."""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert as pg_insert

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.database import AsyncSessionFactory  # noqa: E402
from src.models.search_target import SearchTarget  # noqa: E402

CATEGORIES = [
    "plumber",
    "electrician",
    "landscaping",
    "house cleaning",
    "auto detailing",
    "pressure washing",
    "hair salon",
    "barbershop",
    "tattoo parlor",
    "mobile mechanic",
    "handyman",
    "painting contractor",
    "roofing contractor",
    "HVAC repair",
    "pest control",
    "dog grooming",
    "pet sitting",
    "catering",
    "food truck",
    "photography",
    "tutoring",
    "personal trainer",
    "yoga instructor",
    "moving company",
    "junk removal",
    "carpet cleaning",
    "window cleaning",
    "tree service",
    "fencing contractor",
    "concrete contractor",
    "drywall contractor",
    "flooring installer",
    "garage door repair",
    "locksmith",
    "appliance repair",
    "pool cleaning",
    "lawn care",
    "snow removal",
    "septic service",
    "towing service",
]

SAMPLE_CITY_ZIPS: dict[str, list[tuple[str, str]]] = {
    "Los Angeles": [("CA", "90001"), ("CA", "90012"), ("CA", "90028"), ("CA", "90045")],
    "Houston": [("TX", "77001"), ("TX", "77024"), ("TX", "77040"), ("TX", "77060")],
    "Phoenix": [("AZ", "85001"), ("AZ", "85016"), ("AZ", "85032"), ("AZ", "85044")],
    "San Antonio": [("TX", "78201"), ("TX", "78216"), ("TX", "78240")],
    "Dallas": [("TX", "75201"), ("TX", "75225"), ("TX", "75240")],
    "Austin": [("TX", "78701"), ("TX", "78745"), ("TX", "78759")],
    "Denver": [("CO", "80201"), ("CO", "80220"), ("CO", "80249")],
    "Nashville": [("TN", "37201"), ("TN", "37211"), ("TN", "37221")],
    "Charlotte": [("NC", "28201"), ("NC", "28210"), ("NC", "28226")],
    "Atlanta": [("GA", "30301"), ("GA", "30318"), ("GA", "30339")],
}


async def seed_targets(cities: dict[str, list[tuple[str, str]]]) -> None:
    inserted = 0
    attempted = 0

    async with AsyncSessionFactory() as session:
        for city, state_zips in cities.items():
            for state, zip_code in state_zips:
                for category in CATEGORIES:
                    attempted += 1
                    stmt = (
                        pg_insert(SearchTarget)
                        .values(
                            category=category,
                            city=city,
                            state=state,
                            zip_code=zip_code,
                            radius_meters=8000,
                        )
                        .on_conflict_do_nothing(constraint="uq_category_zip")
                    )
                    result = await session.execute(stmt)
                    inserted += result.rowcount or 0

        await session.commit()

    print(f"Attempted {attempted} inserts. Added {inserted} new search targets across {len(cities)} cities.")


def _load_city_map_from_csv(path: str) -> dict[str, list[tuple[str, str]]]:
    city_map: dict[str, list[tuple[str, str]]] = {}
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        required = {"city", "state", "zip_code"}
        if not required.issubset(reader.fieldnames or set()):
            raise ValueError("CSV must include city,state,zip_code columns")
        for row in reader:
            city = row["city"].strip()
            city_map.setdefault(city, []).append((row["state"].strip(), row["zip_code"].strip()))
    return city_map


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed search targets for OpenClaw Scout agent")
    parser.add_argument("--cities", help="Comma-separated city names from SAMPLE_CITY_ZIPS")
    parser.add_argument("--all", action="store_true", help="Seed all sample cities")
    parser.add_argument("--zip-file", help="CSV with columns city,state,zip_code")
    args = parser.parse_args()

    if args.zip_file:
        cities = _load_city_map_from_csv(args.zip_file)
    elif args.all:
        cities = SAMPLE_CITY_ZIPS
    elif args.cities:
        names = [name.strip() for name in args.cities.split(",") if name.strip()]
        missing = [name for name in names if name not in SAMPLE_CITY_ZIPS]
        if missing:
            raise SystemExit(f"Unknown sample city names: {', '.join(missing)}")
        cities = {name: SAMPLE_CITY_ZIPS[name] for name in names}
    else:
        raise SystemExit("Provide --cities, --all, or --zip-file")

    asyncio.run(seed_targets(cities))


if __name__ == "__main__":
    main()
