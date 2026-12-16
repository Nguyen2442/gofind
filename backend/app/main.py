from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.actions.gateway import ActionGatewayError
from app.api import actions, admin, brief, chat, plans, settings
from app.data.importer import seed_if_empty
from app.db import db
from app.llm.keyvault import install_log_redactors, sanitize_secret_text

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
install_log_redactors()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_schema()
    seed_if_empty(config.SAMPLE_DATA_PATH, database=db)
    yield


app = FastAPI(
    title="GoFind AI Assistant",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ActionGatewayError)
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


@app.exception_handler(Exception)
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


app.include_router(admin.router)
app.include_router(chat.router)
app.include_router(brief.router)
app.include_router(actions.router)
app.include_router(plans.router)
app.include_router(settings.router)

# Serve built React frontend in production / Docker single-container mode
if config.STATIC_DIR.exists() and (config.STATIC_DIR / "index.html").exists():
    assets_dir = config.STATIC_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Not found"}})
        candidate = config.STATIC_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(config.STATIC_DIR / "index.html"))
