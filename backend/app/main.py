from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.infrastructure.actions.gateway import ActionGatewayError
from app.infrastructure.llm.keyvault import install_log_redactors, key_vault, sanitize_secret_text
from app.infrastructure.persistence.db import db
from app.infrastructure.persistence.importer import seed_if_empty
from app.interfaces.http.routes import actions, admin, brief, chat, history, insights, plans, settings

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
install_log_redactors()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_schema()
    seed_if_empty(config.SAMPLE_DATA_PATH, database=db)
    # Optional zero-friction judge bootstrap from env vars into RAM-only KeyVault
    key_vault.load_from_env()
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="GoFind AI Assistant",
        version="1.2.0",
        description="Clean Architecture AI Rental Assistant with deterministic safety gateways & extreme token efficiency.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:10]}"
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response

    @application.exception_handler(ActionGatewayError)
    async def handle_gateway_error(_request: Request, exc: ActionGatewayError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": sanitize_secret_text(exc.message),
                    "details": exc.details,
                }
            },
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": sanitize_secret_text(f"Lỗi hệ thống: {type(exc).__name__}: {exc}"),
                    "details": {},
                }
            },
        )

    application.include_router(admin.router)
    application.include_router(chat.router)
    application.include_router(brief.router)
    application.include_router(history.router)
    application.include_router(insights.router)
    application.include_router(actions.router)
    application.include_router(plans.router)
    application.include_router(settings.router)

    if config.STATIC_DIR.exists() and (config.STATIC_DIR / "index.html").exists():
        assets_dir = config.STATIC_DIR / "assets"
        if assets_dir.exists():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @application.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "NOT_FOUND", "message": "Not found"}},
                )
            candidate = config.STATIC_DIR / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(config.STATIC_DIR / "index.html"))

    return application


app = create_app()
