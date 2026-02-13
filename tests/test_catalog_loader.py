import tempfile
import unittest
from pathlib import Path

from agent_framework.core.catalog_loader import CatalogLoader


class TestCatalogLoader(unittest.TestCase):
    def test_merge_project_overrides_global(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            global_file = root / "global.yaml"
            project_file = root / "project.yaml"
            global_file.write_text(
                """
version: 1
llm_profiles:
  claude_reasoner:
    llm_type: anthropic
    model: claude-3-5-sonnet-20241022
experts:
  backend_evan:
    name: Evan
    avatar: /static/avatars/evan.png
    role: backend
    personality: 稳健
    specialties: [fastapi]
    working_style: 契约先行
    persona_prompt: 你是 Evan
    llm_profile_id: claude_reasoner
    enabled: true
routes:
  backend: {primary: backend_evan, backup: null}
budget_policy: {mode: balanced}
""",
                encoding="utf-8",
            )
            project_file.write_text(
                """
version: 1
experts:
  backend_evan:
    name: Evan-Pro
    avatar: /static/avatars/evan-pro.png
    role: backend
    personality: 更激进
    specialties: [fastapi, redis]
    working_style: 快速迭代
    persona_prompt: 你是 Evan Pro
    llm_profile_id: claude_reasoner
    enabled: true
""",
                encoding="utf-8",
            )
            loader = CatalogLoader(global_file, project_file)
            merged = loader.load_effective_catalog()
            self.assertEqual(merged["experts"]["backend_evan"]["name"], "Evan-Pro")
            self.assertEqual(
                merged["experts"]["backend_evan"]["avatar"],
                "/static/avatars/evan-pro.png",
            )

    def test_validate_rejects_missing_profile_reference(self):
        bad_catalog = {
            "version": 1,
            "llm_profiles": {"a": {"llm_type": "openai", "model": "x"}},
            "experts": {
                "e": {
                    "name": "E",
                    "avatar": "/static/avatars/e.png",
                    "role": "backend",
                    "personality": "p",
                    "specialties": ["s"],
                    "working_style": "w",
                    "persona_prompt": "p",
                    "llm_profile_id": "not_exists",
                }
            },
            "routes": {"backend": {"primary": "e", "backup": None}},
            "budget_policy": {"mode": "balanced"},
        }
        loader = CatalogLoader()
        with self.assertRaises(ValueError):
            loader.validate_catalog(bad_catalog)

    def test_write_project_catalog_accepts_routes_overlay(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            global_file = root / "global.yaml"
            project_file = root / "project.yaml"
            global_file.write_text(
                """
version: 1
llm_profiles:
  gpt4o_fast:
    llm_type: openai
    model: gpt-4o-mini
experts:
  backend_evan:
    name: Evan
    avatar: /static/avatars/evan.png
    role: backend
    personality: 稳健
    specialties: [fastapi]
    working_style: 契约先行
    persona_prompt: 你是 Evan
    llm_profile_id: gpt4o_fast
    enabled: true
routes:
  backend: {primary: backend_evan, backup: null}
budget_policy: {mode: balanced}
""",
                encoding="utf-8",
            )
            loader = CatalogLoader(global_file, project_file)
            overlay = {"version": 1, "routes": {"backend": {"primary": "backend_evan", "backup": None}}}
            loader.write_project_catalog(overlay, project_catalog_path=project_file)

            saved = loader.load_catalog(project_file)
            self.assertEqual(saved.get("routes", {}).get("backend", {}).get("primary"), "backend_evan")

            effective = loader.load_effective_catalog(project_catalog_path=project_file)
            self.assertIn("llm_profiles", effective)
            self.assertIn("experts", effective)
            self.assertEqual(effective.get("routes", {}).get("backend", {}).get("primary"), "backend_evan")


if __name__ == "__main__":
    unittest.main()
