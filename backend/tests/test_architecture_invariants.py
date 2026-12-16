from __future__ import annotations

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent / "app"


def _iter_app_py_files():
    return sorted(APP_ROOT.rglob("*.py"))


def test_single_llm_http_choke_point():
    """Only llm/providers.py may import HTTP client libraries (httpx/requests/openai/aiohttp/urllib.request)."""
    http_mods = ("httpx", "requests", "openai", "aiohttp", "urllib.request")
    offenders: list[str] = []
    for path in _iter_app_py_files():
        rel = path.relative_to(APP_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in http_mods or alias.name.split(".")[0] in ("httpx", "requests", "openai", "aiohttp"):
                        if rel != "llm/providers.py":
                            offenders.append(f"{rel}:{alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module in http_mods or node.module.split(".")[0] in ("httpx", "requests", "openai", "aiohttp"):
                    if rel != "llm/providers.py":
                        offenders.append(f"{rel}:{node.module}")
    assert offenders == [], f"Unexpected HTTP clients outside llm/providers.py: {offenders}"


def test_single_t2_executor_choke_point():
    """Only actions/gateway.py may invoke _execute_book_viewing_in_tx or _execute_send_owner_message_in_tx."""
    offenders: list[str] = []
    for path in _iter_app_py_files():
        rel = path.relative_to(APP_ROOT).as_posix()
        if rel in ("actions/gateway.py", "actions/executors.py"):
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
