import unittest

from agent_framework.core.policy_engine import classify_change_impact


class TestPolicyEngine(unittest.TestCase):
    def test_micro_fix_classification(self):
        result = classify_change_impact(
            "修复购物车数量计算 bug",
            touched_files=["src/cart.py"],
            has_api_change=False,
            has_resource_change=False,
        )
        self.assertEqual(result, "micro_fix")


if __name__ == "__main__":
    unittest.main()
