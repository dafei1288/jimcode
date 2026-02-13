import tempfile
import unittest
from pathlib import Path

from agent_framework.core.catalog_loader import CatalogLoader


class TestCatalogBootstrap(unittest.TestCase):
    def test_ensure_global_catalog_creates_template(self):
        with tempfile.TemporaryDirectory() as td:
            global_path = Path(td) / "catalog" / "catalog.yaml"
            self.assertFalse(global_path.exists())

            loader = CatalogLoader(global_catalog_path=global_path)
            created = loader.ensure_global_catalog()

            self.assertTrue(created.exists())
            catalog = loader.load_catalog(created)
            self.assertIn("claude_reasoner", catalog["llm_profiles"])
            self.assertIn("ollama_qwen_coder", catalog["llm_profiles"])
            self.assertIn("project_lead", catalog["routes"])
            self.assertIn("quality_judge", catalog["routes"])


if __name__ == "__main__":
    unittest.main()
