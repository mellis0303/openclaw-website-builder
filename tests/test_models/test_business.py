"""Business status transition tests."""

from __future__ import annotations

import pytest

from src.models.business import Business, BusinessStatus


def test_valid_transition_succeeds() -> None:
    business = Business(business_name="Acme Plumbing", status=BusinessStatus.DISCOVERED)
    business.transition_to(BusinessStatus.ENRICHED)
    assert business.status == BusinessStatus.ENRICHED


def test_invalid_transition_raises() -> None:
    business = Business(business_name="Acme Plumbing", status=BusinessStatus.DISCOVERED)
    with pytest.raises(ValueError):
        business.transition_to(BusinessStatus.SITE_BUILT)


def test_can_transition_to_boolean() -> None:
    business = Business(business_name="Acme Plumbing", status=BusinessStatus.CONTACTED)
    assert business.can_transition_to(BusinessStatus.CLOSED_LOST) is True
    assert business.can_transition_to(BusinessStatus.ENRICHED) is False
