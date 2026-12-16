from __future__ import annotations

import ast
import operator
import re
from typing import Any

from app.domain.security.masking import contains_unmasked_phone

URL_RE = re.compile(r"(?i)(?:https?://|www\.)\S+")


class UnsafeDSLError(Exception):
    pass


def _unique_clusters(items: list[dict[str, Any]]) -> bool:
    cids = [x.get("dup_cluster_id") or x.get("id") for x in items]
    return len(cids) == len(set(cids))


def _sorted_desc(items: list[dict[str, Any]], field: str) -> bool:
    vals = [x.get(field) for x in items]
    return all(vals[i] >= vals[i + 1] for i in range(len(vals) - 1))


def _contains_url(text: Any) -> bool:
    return bool(URL_RE.search(str(text or "")))


def _word_count(text: Any) -> int:
    return len(str(text or "").split())


SAFE_FUNCTIONS: dict[str, Any] = {
    "len": len,
    "min": min,
    "max": max,
    "bool": bool,
    "unique_clusters": _unique_clusters,
    "sorted_desc": _sorted_desc,
    "contains_phone": lambda x: contains_unmasked_phone(str(x or "")),
    "contains_url": _contains_url,
    "word_count": _word_count,
}

COMPARE_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
}


def _eval_node(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in SAFE_FUNCTIONS:
            return SAFE_FUNCTIONS[node.id]
        raise UnsafeDSLError(f"Unknown identifier in done_when: {node.id}")
    if isinstance(node, ast.Attribute):
        if node.attr.startswith("_"):
            raise UnsafeDSLError(f"Forbidden private attribute: {node.attr}")
        base = _eval_node(node.value, env)
        if isinstance(base, dict):
            return base.get(node.attr)
        raise UnsafeDSLError(f"Attribute access only allowed on dict, got {type(base).__name__}")
    if isinstance(node, ast.Subscript):
        base = _eval_node(node.value, env)
        idx = _eval_node(node.slice, env)
        return base[idx]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval_node(e, env) for e in node.elts]
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return not _eval_node(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -_eval_node(node.operand, env)
        raise UnsafeDSLError(f"Unsupported unary op: {type(node.op).__name__}")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for v in node.values:
                if not _eval_node(v, env):
                    return False
            return True
        if isinstance(node.op, ast.Or):
            for v in node.values:
                if _eval_node(v, env):
                    return True
            return False
        raise UnsafeDSLError(f"Unsupported bool op: {type(node.op).__name__}")
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            fn = COMPARE_OPS.get(type(op))
            if fn is None:
                raise UnsafeDSLError(f"Unsupported comparison: {type(op).__name__}")
            right = _eval_node(comp, env)
            if not fn(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.BinOp):
        fn = BIN_OPS.get(type(node.op))
        if fn is None:
            raise UnsafeDSLError(f"Unsupported binary op: {type(node.op).__name__}")
        return fn(_eval_node(node.left, env), _eval_node(node.right, env))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCTIONS:
            raise UnsafeDSLError("Only whitelisted functions may be called in done_when")
        fn = SAFE_FUNCTIONS[node.func.id]
        args = [_eval_node(a, env) for a in node.args]
        return fn(*args)

    raise UnsafeDSLError(f"Disallowed AST node in done_when: {type(node).__name__}")


def evaluate_done_when(expr: str, env: dict[str, Any]) -> bool:
    """Safely evaluate a subtask done_when boolean expression without Python eval()."""
    tree = ast.parse(expr, mode="eval")
    return bool(_eval_node(tree, env))
