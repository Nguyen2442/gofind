from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0
URBAN_ROAD_FACTOR = 1.3


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_KM * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    return haversine_km(lat1, lng1, lat2, lng2) * 1000.0


def estimate_road_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Deterministic road distance estimate from coordinates (no external map API)."""
    return round(haversine_km(lat1, lng1, lat2, lng2) * URBAN_ROAD_FACTOR, 1)
