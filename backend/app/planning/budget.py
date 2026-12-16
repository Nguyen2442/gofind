from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BudgetGuard:
    """Enforces plan-level token budget with 80% degrade mode and 100% hard stop."""

    total_budget_tokens: int
    warn_at_pct: int = 80
    tokens_used: int = 0

    def add_usage(self, tokens: int) -> None:
        self.tokens_used += max(0, int(tokens))

    @property
    def pct_used(self) -> float:
        if self.total_budget_tokens <= 0:
            return 0.0
        return (self.tokens_used / self.total_budget_tokens) * 100.0

    @property
    def is_degraded(self) -> bool:
        return self.total_budget_tokens > 0 and self.pct_used >= self.warn_at_pct

    @property
    def is_exceeded(self) -> bool:
        return self.total_budget_tokens > 0 and self.tokens_used >= self.total_budget_tokens

    def can_call_llm(self) -> bool:
        return not self.is_exceeded
