from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # /gofind or /app
DB_PATH = Path(os.getenv("GOFIND_DB_PATH", str(BASE_DIR / "var" / "gofind.db")))
SAMPLE_DATA_PATH = Path(
    os.getenv("GOFIND_DATA_PATH", str(BASE_DIR / "data" / "sample_listings.json"))
)
STATIC_DIR = Path(
    os.getenv("GOFIND_STATIC_DIR", str(BASE_DIR / "frontend" / "dist"))
)

VN_TZ_NAME = "Asia/Ho_Chi_Minh"
DEFAULT_BRIEF_TTL_DAYS = 30
STALE_PRICE_DAYS = 30
ACTION_TOKEN_TTL_MINUTES = 10
DEFAULT_USER_ID = "R001"
DEFAULT_ROLE = "renter"
