import unittest

from agent_framework.core.expert_registry import ExpertRegistry


class TestExpertRegistry(unittest.TestCase):
    def test_resolve_role_uses_project_primary_then_builtin_default(self):
        registry = ExpertRegistry()
        cfg = {
            "expert_selection": {
                "frontend": {
                    "primary": "frontend-react-01",
                    "backup": "frontend-vue-01",
                }
            }
        }

        resolved = registry.resolve_role("frontend", cfg)

        self.assertEqual(resolved["primary"]["id"], "frontend-react-01")
        self.assertEqual(resolved["backup"]["id"], "frontend-vue-01")


if __name__ == "__main__":
    unittest.main()
