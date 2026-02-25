"""Multi-source business owner contact discovery."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

import httpx

from src.config import settings

logger = logging.getLogger(__name__)


class ContactFinder:
    def __init__(self, client: Optional[httpx.AsyncClient] = None):
        self._client = client or httpx.AsyncClient(timeout=15)
        self._owned_client = client is None
        self._hunter_disabled_until: datetime | None = None
        self._apollo_disabled_until: datetime | None = None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    async def find_contact(
        self,
        business_name: str,
        domain: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []

        if domain and settings.HUNTER_API_KEY and self._provider_available("hunter"):
            found = await self._hunter_domain_search(domain)
            if found:
                candidates.append(found)

        if settings.APOLLO_API_KEY and self._provider_available("apollo"):
            found = await self._apollo_search(business_name, city, state)
            if found:
                candidates.append(found)

        if domain and settings.HUNTER_API_KEY and self._provider_available("hunter"):
            found = await self._hunter_email_finder(domain)
            if found:
                candidates.append(found)

        if phone:
            candidates.append(
                {
                    "full_name": None,
                    "first_name": None,
                    "email": None,
                    "phone": phone,
                    "linkedin": None,
                    "source": "phone_fallback",
                }
            )

        if not candidates:
            return None

        ranked = sorted(candidates, key=self._contact_score, reverse=True)
        best = ranked[0]
        score = self._contact_score(best)
        return {
            "full_name": best.get("full_name"),
            "first_name": best.get("first_name"),
            "email": best.get("email"),
            "phone": best.get("phone"),
            "linkedin": best.get("linkedin"),
            "source": best.get("source"),
            "contact_score": score,
            "confidence": round(score / 100, 2),
            "candidate_count": len(candidates),
        }

    @staticmethod
    def _contact_score(contact: dict[str, Any]) -> int:
        score = 0
        email = str(contact.get("email") or "").strip().lower()
        first_name = str(contact.get("first_name") or "").strip()
        full_name = str(contact.get("full_name") or "").strip()
        phone = str(contact.get("phone") or "").strip()
        linkedin = str(contact.get("linkedin") or "").strip()
        source = str(contact.get("source") or "").strip().lower()

        if email:
            score += 45
            if ContactFinder._is_generic_email(email):
                score -= 12
            else:
                score += 10
        if first_name:
            score += 15
        if full_name:
            score += 10
        if phone:
            score += 15
        if linkedin:
            score += 5
        if email and phone:
            score += 5

        source_bonus = {
            "hunter_domain": 10,
            "apollo": 8,
            "hunter_email_finder": 5,
            "phone_fallback": 0,
        }
        score += source_bonus.get(source, 0)
        return max(0, min(score, 100))

    @staticmethod
    def _is_generic_email(email: str) -> bool:
        local = email.split("@")[0]
        generic_locals = {
            "info",
            "support",
            "contact",
            "hello",
            "office",
            "admin",
            "sales",
            "customerservice",
            "team",
            "mail",
        }
        return local in generic_locals

    def _provider_available(self, provider: str) -> bool:
        now = datetime.now(UTC)
        if provider == "hunter":
            return self._hunter_disabled_until is None or self._hunter_disabled_until <= now
        if provider == "apollo":
            return self._apollo_disabled_until is None or self._apollo_disabled_until <= now
        return True

    def _disable_provider(self, provider: str, reason: str) -> None:
        until = datetime.now(UTC) + timedelta(hours=1)
        if provider == "hunter":
            self._hunter_disabled_until = until
        elif provider == "apollo":
            self._apollo_disabled_until = until
        logger.warning("%s disabled for 1h due to %s", provider.capitalize(), reason)

    async def _hunter_domain_search(self, domain: str) -> Optional[dict[str, Any]]:
        try:
            resp = await self._client.get(
                "https://api.hunter.io/v2/domain-search",
                params={"domain": domain, "api_key": settings.HUNTER_API_KEY, "limit": 5},
            )
            resp.raise_for_status()
            data = resp.json()
            emails = data.get("data", {}).get("emails", [])
            if not emails:
                return None

            def _entry_to_contact(entry: dict[str, Any]) -> dict[str, Any]:
                first = (entry.get("first_name") or "").strip() or None
                last = (entry.get("last_name") or "").strip() or None
                full = " ".join(part for part in [first, last] if part) or None
                return {
                    "full_name": full,
                    "first_name": first,
                    "email": entry.get("value"),
                    "phone": None,
                    "linkedin": entry.get("linkedin"),
                    "source": "hunter_domain",
                }

            for email_data in emails:
                position = str(email_data.get("position") or "").lower()
                if any(role in position for role in ["owner", "founder", "ceo", "president"]):
                    return _entry_to_contact(email_data)

            for email_data in emails:
                if email_data.get("first_name") or email_data.get("last_name"):
                    return _entry_to_contact(email_data)

            return _entry_to_contact(emails[0])
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                self._disable_provider("hunter", f"HTTP {status}")
            logger.warning("Hunter domain search failed for %s: %s", domain, exc)
            return None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Hunter domain search failed for %s: %s", domain, exc)
            return None

    async def _hunter_email_finder(self, domain: str) -> Optional[dict[str, Any]]:
        try:
            resp = await self._client.get(
                "https://api.hunter.io/v2/email-finder",
                params={"domain": domain, "api_key": settings.HUNTER_API_KEY},
            )
            resp.raise_for_status()
            data = resp.json().get("data", {})
            email = data.get("email")
            if not email:
                return None
            first_name = data.get("first_name")
            last_name = data.get("last_name")
            full_name = " ".join(part for part in [first_name, last_name] if part) or None
            return {
                "full_name": full_name,
                "first_name": first_name,
                "email": email,
                "phone": None,
                "linkedin": data.get("linkedin_url"),
                "source": "hunter_email_finder",
            }
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                self._disable_provider("hunter", f"HTTP {status}")
            logger.warning("Hunter email finder failed for %s: %s", domain, exc)
            return None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Hunter email finder failed for %s: %s", domain, exc)
            return None

    async def _apollo_search(
        self,
        business_name: str,
        city: Optional[str],
        state: Optional[str],
    ) -> Optional[dict[str, Any]]:
        location = f"{city}, {state}" if city and state else city
        payloads: list[dict[str, Any]] = [
            {
                "api_key": settings.APOLLO_API_KEY,
                "q_organization_name": business_name,
                "person_seniorities": ["owner", "founder", "c_suite", "director", "manager"],
                "page": 1,
                "per_page": 5,
            },
            {
                "api_key": settings.APOLLO_API_KEY,
                "q_organization_name": business_name,
                "page": 1,
                "per_page": 5,
            },
        ]
        if location:
            payloads[0]["person_locations"] = [location]

        for idx, payload in enumerate(payloads):
            try:
                resp = await self._client.post(
                    "https://api.apollo.io/v1/mixed_people/search",
                    headers={"Content-Type": "application/json", "Cache-Control": "no-cache"},
                    json=payload,
                )
                resp.raise_for_status()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in {401, 403}:
                    self._disable_provider("apollo", f"HTTP {status}")
                    return None
                if status == 422 and idx < len(payloads) - 1:
                    logger.info("Apollo search 422 for %s, retrying with simplified payload", business_name)
                    continue
                logger.warning("Apollo search failed for %s: %s", business_name, exc)
                return None
            except Exception as exc:  # noqa: BLE001
                logger.warning("Apollo search failed for %s: %s", business_name, exc)
                return None

            people = resp.json().get("people", [])
            if not people:
                continue

            person = people[0]
            phone_numbers = person.get("phone_numbers") or []
            phone = None
            for entry in phone_numbers:
                if isinstance(entry, dict):
                    phone = entry.get("sanitized_number") or entry.get("raw_number")
                elif isinstance(entry, str):
                    phone = entry
                if phone:
                    break

            return {
                "full_name": person.get("name"),
                "first_name": person.get("first_name"),
                "email": person.get("email"),
                "phone": phone,
                "linkedin": person.get("linkedin_url"),
                "source": "apollo",
            }

        return None
