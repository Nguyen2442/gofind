from __future__ import annotations

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent / "app"


def _iter_app_py_files(subdir: str = ""):
    root = APP_ROOT / subdir if subdir else APP_ROOT
    return sorted(root.rglob("*.py"))


def _extract_imports(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append((node.lineno, node.module))
    return found


def test_clean_architecture_domain_is_pure():
    """
    Clean Architecture Invariant #1:
    app/domain/ MUST remain 100% pure business logic — ZERO imports from FastAPI,
    Starlette, SQLite, httpx, infrastructure, application, or interfaces layers.
    """
    forbidden_prefixes = (
        "fastapi",
        "starlette",
        "sqlite3",
        "httpx",
        "requests",
        "openai",
        "aiohttp",
        "app.infrastructure",
        "app.application",
        "app.interfaces",
        "app.container",
        "app.main",
    )
    offenders: list[str] = []
    for path in _iter_app_py_files("domain"):
        rel = path.relative_to(APP_ROOT).as_posix()
        for lineno, mod in _extract_imports(path):
            if any(mod == p or mod.startswith(f"{p}.") for p in forbidden_prefixes):
                offenders.append(f"{rel}:{lineno} imports {mod}")
    assert offenders == [], f"Clean Architecture violation in domain/: {offenders}"


def test_clean_architecture_application_never_depends_on_http_interfaces():
    """
    Clean Architecture Invariant #2:
    app/application/ (Use Cases & Orchestrator) MUST NOT import FastAPI/Starlette
    or app.interfaces delivery layer.
    """
    forbidden_prefixes = ("fastapi", "starlette", "app.interfaces", "app.main")
    offenders: list[str] = []
    for path in _iter_app_py_files("application"):
        rel = path.relative_to(APP_ROOT).as_posix()
        for lineno, mod in _extract_imports(path):
            if any(mod == p or mod.startswith(f"{p}.") for p in forbidden_prefixes):
                offenders.append(f"{rel}:{lineno} imports {mod}")
    assert offenders == [], f"Clean Architecture violation in application/: {offenders}"


def test_single_llm_http_choke_point():
    """Only infrastructure/llm/providers.py may import HTTP client libraries."""
    http_mods = ("httpx", "requests", "openai", "aiohttp", "urllib.request")
    offenders: list[str] = []
    for path in _iter_app_py_files():
        rel = path.relative_to(APP_ROOT).as_posix()
        for lineno, mod in _extract_imports(path):
            if mod in http_mods or mod.split(".")[0] in ("httpx", "requests", "openai", "aiohttp"):
                if rel != "infrastructure/llm/providers.py":
                    offenders.append(f"{rel}:{lineno}:{mod}")
    assert offenders == [], f"Unexpected HTTP clients outside infrastructure/llm/providers.py: {offenders}"


def test_single_t2_executor_choke_point():
    """Only infrastructure/actions/gateway.py may invoke private T2 executors."""
    offenders: list[str] = []
    for path in _iter_app_py_files():
        rel = path.relative_to(APP_ROOT).as_posix()
        if rel in ("infrastructure/actions/gateway.py", "infrastructure/actions/executors.py"):
            continue
        text = path.read_text(encoding="utf-8")
        if "_execute_book_viewing_in_tx" in text or "_execute_send_owner_message_in_tx" in text:
            offenders.append(rel)
    assert offenders == [], f"T2 executors referenced outside ActionGateway: {offenders}"


def test_no_eval_or_exec_in_app():
    """Prohibit unsafe Python eval()/exec() everywhere in backend/app."""
    offenders: list[str] = []
    for path in _iter_app_py_files():
        rel = path.relative_to(APP_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in ("eval", "exec"):
                    offenders.append(f"{rel}:{node.lineno}:{node.func.id}")
    assert offenders == [], f"Forbidden eval/exec found: {offenders}"


def test_no_hardcoded_sample_task_answers_in_app():
    """Ensure zero hard-coding of sample task specifics (Bình Thạnh, Phú Nhuận, 12000000) in app code."""
    forbidden = ("Bình Thạnh", "Phú Nhuận", "Chợ Bến Thành", "12000000", "12_000_000")
    offenders: list[str] = []
    for path in _iter_app_py_files():
        rel = path.relative_to(APP_ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{rel}:{token}")
    assert offenders == [], f"Hard-coded sample task strings in app logic: {offenders}"
