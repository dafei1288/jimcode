import tempfile
import unittest

from agent_framework.core import CatalogLoader, CatalogValidationError, ExpertRegistry, get_default_catalog
from agent_framework.workflow import MultiAgentWorkflow


class TestHardSwitch(unittest.TestCase):
    def test_expert_registry_fails_fast_on_invalid_catalog(self):
        with self.assertRaises(CatalogValidationError):
            ExpertRegistry(loader=CatalogLoader(), effective_catalog={"version": 1})

    def test_workflow_ignores_legacy_expert_selection(self):
        catalog = get_default_catalog()
        expected_backend_primary = catalog["routes"]["backend"]["primary"]

        with tempfile.TemporaryDirectory() as output_dir:
            workflow = MultiAgentWorkflow(
                project_name="hard-switch-check",
                output_dir=output_dir,
                max_iterations=1,
                catalog=catalog,
                expert_selection={
                    "backend": {
                        "primary": "legacy-backend-id",
                        "backup": "legacy-backup-id",
                    }
                },
                enable_testing=False,
                enable_bug_fix=False,
                enable_evaluation=False,
                generate_readme=False,
                generate_design_doc=False,
            )

            route = workflow.context["project_lead"]["expert_route"]
            self.assertEqual(route["backend"]["primary"], expected_backend_primary)
            self.assertNotEqual(route["backend"]["primary"], "legacy-backend-id")


if __name__ == "__main__":
    unittest.main()
