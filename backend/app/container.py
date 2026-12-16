from __future__ import annotations

from dataclasses import dataclass

from app.application.turn_pipeline import TurnPipeline, turn_pipeline
from app.infrastructure.actions.gateway import ActionGateway, action_gateway
from app.infrastructure.clock import Clock, clock
from app.infrastructure.llm.gateway import LLMGateway, llm_gateway
from app.infrastructure.llm.keyvault import KeyVault, key_vault
from app.infrastructure.llm.meter import TokenMeter, token_meter
from app.infrastructure.persistence.brief_store import BriefStore, brief_store
from app.infrastructure.persistence.db import Database, db
from app.infrastructure.persistence.listing_repo import ListingRepository, listing_repo
from app.infrastructure.persistence.plan_store import PlanStore, plan_store
from app.infrastructure.persistence.session_store import SessionStore, session_store


@dataclass(frozen=True)
class AppContainer:
    """
    Explicit Composition Root (Clean Architecture Dependency Injection).
    Wires concrete Infrastructure adapters into Application use cases & HTTP delivery routes.
    """

    db: Database
    clock: Clock
    key_vault: KeyVault
    listing_repo: ListingRepository
    brief_store: BriefStore
    session_store: SessionStore
    plan_store: PlanStore
    action_gateway: ActionGateway
    token_meter: TokenMeter
    llm_gateway: LLMGateway
    turn_pipeline: TurnPipeline


container = AppContainer(
    db=db,
    clock=clock,
    key_vault=key_vault,
    listing_repo=listing_repo,
    brief_store=brief_store,
    session_store=session_store,
    plan_store=plan_store,
    action_gateway=action_gateway,
    token_meter=token_meter,
    llm_gateway=llm_gateway,
    turn_pipeline=turn_pipeline,
)
