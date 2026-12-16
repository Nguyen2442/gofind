from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.infrastructure.llm.gateway import llm_gateway
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.llm.presets import PROVIDER_PRESETS

router = APIRouter(prefix="/api/settings", tags=["settings"])


class LLMSettingsRequest(BaseModel):
    base_url: str
    model: str
    api_key: str | None = None
    secondary_model: str | None = None
    keep_existing_key: bool = False


@router.get("/llm")
def get_llm_settings() -> dict[str, Any]:
    return {
        **key_vault.get_public_status(),
        "presets": PROVIDER_PRESETS,
    }


@router.put("/llm")
def put_llm_settings(body: LLMSettingsRequest) -> dict[str, Any]:
    key_vault.configure(
        base_url=body.base_url,
        model=body.model,
        api_key=body.api_key,
        secondary_model=body.secondary_model,
        keep_existing_key=body.keep_existing_key,
        source="ui",
    )
    llm_gateway.clear_cache()
    return {
        **key_vault.get_public_status(),
        "presets": PROVIDER_PRESETS,
    }


@router.delete("/llm/key")
def delete_llm_key() -> dict[str, Any]:
    key_vault.clear_key()
    llm_gateway.clear_cache()
    return {
        **key_vault.get_public_status(),
        "presets": PROVIDER_PRESETS,
    }


@router.post("/llm/test")
async def test_llm_connection() -> dict[str, Any]:
    return await llm_gateway.test_connection()
