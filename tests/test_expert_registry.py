import unittest

from agent_framework.core.expert_registry import ExpertRegistry


class TestExpertRegistry(unittest.TestCase):
    def test_resolve_role_uses_project_primary_then_builtin_default(self):
        registry = ExpertRegistry()
        cfg = {
            "expert_selection": {
                "frontend": {
                    "primary": "frontend_zoe",
                    "backup": "frontend_liam",
                }
            }
        }

        resolved = registry.resolve_role("frontend", cfg)

        self.assertEqual(resolved["primary"]["id"], "frontend_zoe")
        self.assertEqual(resolved["backup"]["id"], "frontend_liam")

    def test_expert_contains_persona_and_avatar_fields(self):
        registry = ExpertRegistry()
        experts = registry.list_experts(role="backend")
        self.assertGreaterEqual(len(experts), 2)

        expert = experts[0]
        for field in [
            "name",
            "avatar",
            "personality",
            "specialties",
            "working_style",
            "llm_profile_id",
        ]:
            self.assertIn(field, expert)


if __name__ == "__main__":
    unittest.main()
