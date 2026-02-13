"""Audit Governor for lightweight cost-control decisions."""

from __future__ import annotations

from typing import Dict


class AuditGovernor:
    """Apply budget policies and return suggested mitigation actions."""

    def __init__(self, policy: Dict | None = None):
        self.policy = policy or {}

    def evaluate_after_usage(self, task_cost_usd: float) -> str:
        """Return action based on current budget policy and observed task cost."""
        limit = float(self.policy.get("per_task_budget_usd", 0) or 0)
        mode = str(self.policy.get("mode", "balanced") or "balanced").lower()

        if limit <= 0:
            return "allow"
        if task_cost_usd <= limit:
            return "allow"

        if mode == "strict":
            return "block"
        if mode == "aggressive":
            return "switch_expert"
        if task_cost_usd <= limit * 1.25:
            return "warn"
        return "degrade_model"
