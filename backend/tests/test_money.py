from __future__ import annotations

import pytest

from app.domain.normalize.money import parse_money_vi


@pytest.mark.parametrize(
    "raw,expected_vnd",
    [
        ("10 củ", 10_000_000),
        ("10tr", 10_000_000),
        ("10 triệu", 10_000_000),
        ("10m", 10_000_000),
        ("10tr5", 10_500_000),
        ("10 triệu 5", 10_500_000),
        ("10 củ rưỡi", 10_500_000),
        ("10,5 triệu", 10_500_000),
        ("10.5tr", 10_500_000),
        ("10tr25", 10_250_000),
        ("10 triệu 500", 10_500_000),
        ("1 tỏi 2", 1_200_000_000),
        ("1 tỷ 2", 1_200_000_000),
        ("1 tỷ 200", 1_200_000_000),
        ("1 tỷ rưỡi", 1_500_000_000),
        ("500k", 500_000),
        ("500 nghìn", 500_000),
        ("500 ngàn", 500_000),
        ("12.000.000", 12_000_000),
        ("12000000", 12_000_000),
        ("chục củ", 10_000_000),
    ],
)
def test_money_exact_variants(raw: str, expected_vnd: int):
    res = parse_money_vi(raw)
    assert res.exact_vnd == expected_vnd
    assert res.confidence >= 0.85


def test_money_comparators():
    r_max = parse_money_vi("tối đa 12 triệu")
    assert r_max.max_vnd == 12_000_000
    assert r_max.min_vnd is None
    assert r_max.confidence == 1.0

    r_under = parse_money_vi("dưới 12 củ quay đầu")
    assert r_under.max_vnd == 12_000_000

    r_min = parse_money_vi("từ 8 triệu")
    assert r_min.min_vnd == 8_000_000
    assert r_min.max_vnd is None


def test_money_range():
    r = parse_money_vi("từ 8 đến 12 triệu")
    assert r.min_vnd == 8_000_000
    assert r.max_vnd == 12_000_000
    assert r.confidence == 1.0

    r2 = parse_money_vi("9 - 11.5tr")
    assert r2.min_vnd == 9_000_000
    assert r2.max_vnd == 11_500_000


def test_money_ambiguous_missing_unit():
    r = parse_money_vi("tầm 10")
    assert r.exact_vnd == 10_000_000
    assert r.confidence < 0.8
    assert r.is_ambiguous is True
    assert r.assumption is not None


@pytest.mark.parametrize("raw", ["", "rẻ rẻ", "vài đồng", "-5 triệu", "abc"])
def test_money_invalid_or_vague(raw: str):
    r = parse_money_vi(raw)
    assert r.exact_vnd is None
    assert r.max_vnd is None
    assert r.is_ambiguous is True
