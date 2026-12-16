from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from app.domain.normalize.datetime_vi import parse_datetime_vi

VN = ZoneInfo("Asia/Ho_Chi_Minh")
WED_NOW = datetime(2026, 12, 16, 14, 0, tzinfo=VN)  # Wednesday 2026-12-16


def test_relative_weekdays_from_wednesday():
    r_sat = parse_datetime_vi("thứ 7 này", WED_NOW)
    assert r_sat.dates == [date(2026, 12, 19)]
    assert r_sat.confidence == 1.0
    assert r_sat.is_ambiguous is False

    r_next_sat = parse_datetime_vi("thứ 7 tuần sau", WED_NOW)
    assert r_next_sat.dates == [date(2026, 12, 26)]
    assert r_next_sat.confidence == 1.0

    r_sun = parse_datetime_vi("chủ nhật", WED_NOW)
    assert r_sun.dates == [date(2026, 12, 20)]


def test_relative_days():
    assert parse_datetime_vi("hôm nay", WED_NOW).dates == [date(2026, 12, 16)]
    assert parse_datetime_vi("mai", WED_NOW).dates == [date(2026, 12, 17)]
    assert parse_datetime_vi("mốt", WED_NOW).dates == [date(2026, 12, 18)]
    assert parse_datetime_vi("ngày kia", WED_NOW).dates == [date(2026, 12, 18)]


def test_weekend_ambiguous():
    r = parse_datetime_vi("cuối tuần này", WED_NOW)
    assert r.dates == [date(2026, 12, 19), date(2026, 12, 20)]
    assert r.is_ambiguous is True

    r_next = parse_datetime_vi("cuối tuần sau", WED_NOW)
    assert r_next.dates == [date(2026, 12, 26), date(2026, 12, 27)]
    assert r_next.is_ambiguous is True


def test_saturday_and_sunday_edge_cases():
    sat_morning = datetime(2026, 12, 19, 10, 0, tzinfo=VN)
    r1 = parse_datetime_vi("thứ 7 này", sat_morning)
    assert r1.dates == [date(2026, 12, 19)]
    assert r1.assumption is not None

    sat_late = datetime(2026, 12, 19, 22, 0, tzinfo=VN)
    r2 = parse_datetime_vi("thứ 7 này", sat_late)
    assert r2.dates == [date(2026, 12, 26)]

    sun_now = datetime(2026, 12, 20, 10, 0, tzinfo=VN)
    r3 = parse_datetime_vi("thứ 7 này", sun_now)
    assert r3.dates == [date(2026, 12, 26)]
    assert r3.assumption is not None


def test_explicit_dates_and_year_rollover():
    r1 = parse_datetime_vi("20/12", WED_NOW)
    assert r1.dates == [date(2026, 12, 20)]

    r2 = parse_datetime_vi("5/1", WED_NOW)
    assert r2.dates == [date(2027, 1, 5)]

    r3 = parse_datetime_vi("ngày 19 tháng 12 năm 2026", WED_NOW)
    assert r3.dates == [date(2026, 12, 19)]


def test_times_and_periods():
    r1 = parse_datetime_vi("9h sáng thứ 7 này", WED_NOW)
    assert r1.dates == [date(2026, 12, 19)]
    assert r1.time_exact == time(9, 0)

    r2 = parse_datetime_vi("3h chiều", WED_NOW)
    assert r2.time_exact == time(15, 0)

    r3 = parse_datetime_vi("15:30", WED_NOW)
    assert r3.time_exact == time(15, 30)

    r4 = parse_datetime_vi("chiều chủ nhật tuần sau", WED_NOW)
    assert r4.dates == [date(2026, 12, 27)]
    assert r4.time_window == (time(13, 0), time(17, 59))
