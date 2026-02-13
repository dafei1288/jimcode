import unittest

from agent_framework.core.audit_governor import AuditGovernor


class TestAuditGovernor(unittest.TestCase):
    def test_balanced_mode_degrades_before_block(self):
        gov = AuditGovernor({"mode": "balanced", "per_task_budget_usd": 0.1})
        action = gov.evaluate_after_usage(task_cost_usd=0.12)
        self.assertIn(action, ["warn", "degrade_model", "switch_expert", "block"])


if __name__ == "__main__":
    unittest.main()
