import unittest

from agent_framework.core.catalog_defaults import get_default_catalog
from agent_framework.core.llm_profile_resolver import apply_profile_to_agent, resolve_expert_profile


class _DummyConfig:
    def __init__(self):
        self.model = "gpt-4"
        self.temperature = 0.7
        self.max_tokens = 4096


class _DummyAgent:
    def __init__(self):
        self.config = _DummyConfig()
        self.llm = None


class TestLLMProfileBinding(unittest.TestCase):
    def test_resolve_backend_expert_profile(self):
        catalog = get_default_catalog()
        profile = resolve_expert_profile(catalog, "backend_evan")
        self.assertIsNotNone(profile)
        self.assertEqual(profile["id"], "ollama_qwen_coder")
        self.assertEqual(profile["llm_type"], "third_party")

    def test_apply_profile_updates_model_params(self):
        catalog = get_default_catalog()
        profile = resolve_expert_profile(catalog, "frontend_zoe")
        agent = _DummyAgent()

        apply_profile_to_agent(agent, profile)

        self.assertEqual(agent.config.model, profile["model"])
        self.assertEqual(agent.config.temperature, profile["temperature"])
        self.assertEqual(agent.config.max_tokens, profile["max_tokens"])
        self.assertIsNotNone(agent.llm)


if __name__ == "__main__":
    unittest.main()
