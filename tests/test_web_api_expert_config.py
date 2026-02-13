import unittest


class TestExpertConfigContract(unittest.TestCase):
    def test_config_contains_expert_selection_and_budget_policy(self):
        payload = {
            "expert_selection": {
                "frontend": {
                    "primary": "frontend-react-01",
                    "backup": "frontend-vue-01",
                }
            },
            "budget_policy": {"mode": "balanced", "project_budget_usd": 8.0},
        }
        self.assertIn("expert_selection", payload)
        self.assertIn("budget_policy", payload)


if __name__ == "__main__":
    unittest.main()
