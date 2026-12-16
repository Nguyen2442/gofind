from __future__ import annotations

from app.domain.normalize.area import resolve_areas, resolve_place
from app.domain.services.geo import estimate_road_km
from app.infrastructure.persistence.listing_repo import ListingRepository, Viewer


def test_resolve_areas_dynamic(seeded_repo: ListingRepository):
    areas = seeded_repo.get_distinct_areas()
    matched, unmatched = resolve_areas("Bình Thạnh hoặc Phú Nhuận", areas)
    assert set(matched) == {"Bình Thạnh", "Phú Nhuận"}
    assert unmatched == []

    # Abbreviations dynamically resolved from DB areas
    m2, _ = resolve_areas("BT hay PN, q7", areas)
    assert set(m2) == {"Bình Thạnh", "Phú Nhuận", "Quận 7"}

    # Non-existent area reported as unmatched
    m3, u3 = resolve_areas("Quận 12", areas)
    assert m3 == []
    assert len(u3) == 1


def test_resolve_place_never_guesses(seeded_repo: ListingRepository):
    places = seeded_repo.list_places()
    p1 = resolve_place("quận 1", places)
    assert p1 is not None and p1["id"] == "P01" and p1["name"] == "Chợ Bến Thành"

    p2 = resolve_place("tới sân bay", places)
    assert p2 is not None and p2["id"] == "P03"

    # Unknown place MUST return None (never hallucinate)
    assert resolve_place("Đầm Sen", places) is None
    assert resolve_place("Cần Giờ", places) is None


def test_dedupe_clusters_sample_data(seeded_repo: ListingRepository):
    all_active = seeded_repo.list_all(Viewer(role="renter"), only_active=True)
    canon = seeded_repo.list_all(Viewer(role="renter"), only_active=True, only_canonical=True)
    # 218 active listings (L026 & L076 inactive); L019->L001, L020/L021->L002, L072->L027 -> 4 duplicates collapsed
    assert len(all_active) == 218
    assert len(canon) == 214

    l001 = seeded_repo.get_by_id("L001", Viewer(role="renter"))
    assert l001["is_canonical"] is True
    assert "L019" in l001["duplicate_ids"]

    l002 = seeded_repo.get_by_id("L002", Viewer(role="renter"))
    assert l002["is_canonical"] is True
    assert set(l002["duplicate_ids"]) == {"L020", "L021"}

    l027 = seeded_repo.get_by_id("L027", Viewer(role="renter"))
    assert l027["is_canonical"] is True
    assert "L072" in l027["duplicate_ids"]


def test_geo_distance_estimate():
    # L001 (10.8012, 106.7003) -> P01 Chợ Bến Thành (10.7725, 106.6980) ~3.2km straight * 1.3 ~ 4.2km
    d = estimate_road_km(10.8012, 106.7003, 10.7725, 106.6980)
    assert 3.5 <= d <= 5.0
