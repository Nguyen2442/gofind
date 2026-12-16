from __future__ import annotations

import json
import pytest

from app.domain.security.pii import redact_user_pii
from app.domain.security.masking import contains_unmasked_phone, mask_phone, mask_phones_in_text
from app.infrastructure.persistence.listing_repo import ListingRepository, Viewer


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("0901234567", "090****567"),
        ("090 123 4567", "090****567"),
        ("090.123.4567", "090****567"),
        ("090-123-4567", "090****567"),
        ("+84 901 234 567", "090****567"),
        ("+84901234567", "090****567"),
        ("(+84) 901.234.567", "090****567"),
        ("84901234567", "090****567"),
        ("028 3812 9999", "028*****999"),
    ],
)
def test_mask_phone_formats(raw: str, expected: str):
    assert mask_phone(raw) == expected
    masked_in_text = mask_phones_in_text(f"Liên hệ Zalo {raw} ngay")
    assert expected in masked_in_text
    assert not contains_unmasked_phone(masked_in_text)


def test_no_false_positives_on_prices_dates_coords():
    safe = "Giá 11.500.000đ cập nhật ngày 2026-12-19 tại tọa độ 10.8012, 106.7003 diện tích 62m2"
    assert mask_phones_in_text(safe) == safe
    assert not contains_unmasked_phone(safe)


def test_repository_role_based_masking(seeded_repo: ListingRepository):
    # L001 belongs to U045 with phone 0909123456 (and embedded "0909 123 456" in description)
    for viewer in [
        Viewer(role="guest"),
        Viewer(role="renter", user_id="R001"),
        Viewer(role="owner", user_id="U046"),  # DIFFERENT owner!
        Viewer(role="model"),
        Viewer(role="audit"),
    ]:
        dto = seeded_repo.get_by_id("L001", viewer)
        assert dto is not None
        assert dto["contact"]["phone"] == "090****456"
        assert "0909123456" not in json.dumps(dto, ensure_ascii=False)
        assert "0909 123 456" not in json.dumps(dto, ensure_ascii=False)
        assert not contains_unmasked_phone(json.dumps(dto, ensure_ascii=False))

    # Model role must NEVER see listing description by default
    model_dto = seeded_repo.get_by_id("L001", Viewer(role="model"))
    assert model_dto["description"] == ""

    # TRUE owner of L001 sees raw phone in both contact and description
    true_owner_dto = seeded_repo.get_by_id("L001", Viewer(role="owner", user_id="U045"))
    assert true_owner_dto["contact"]["phone"] == "0909123456"
    assert "0909 123 456" in true_owner_dto["description"]

    # But true owner U045 must NOT see raw phone of U046's listing L002!
    other_dto = seeded_repo.get_by_id("L002", Viewer(role="owner", user_id="U045"))
    assert other_dto["contact"]["phone"] == "090****333"
    assert not contains_unmasked_phone(other_dto["description"])


def test_all_listings_masked_for_renter(seeded_repo: ListingRepository):
    all_dtos = seeded_repo.list_all(Viewer(role="renter", user_id="R001"))
    blob = json.dumps(all_dtos, ensure_ascii=False)
    assert not contains_unmasked_phone(blob)


def test_redact_user_pii():
    text = "Gọi tôi 0901 234 567 hoặc email test@example.com, CCCD 079123456789, STK: 190345678901"
    redacted, types = redact_user_pii(text)
    assert "0901 234 567" not in redacted
    assert "test@example.com" not in redacted
    assert "079123456789" not in redacted
    assert "190345678901" not in redacted
    assert set(types) == {"phone", "email", "cccd", "bank_account"}
