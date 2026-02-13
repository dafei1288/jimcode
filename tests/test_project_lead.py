import unittest

from agent_framework.core.project_lead import ProjectLead


class TestProjectLead(unittest.TestCase):
    def test_route_task_uses_primary_then_backup(self):
        lead = ProjectLead()
        route = {
            "backend": {
                "primary": "backend-java-01",
                "backup": "backend-python-01",
            }
        }

        self.assertEqual(lead.route_task("backend", route, failed_agents=[]), "backend-java-01")
        self.assertEqual(
            lead.route_task("backend", route, failed_agents=["backend-java-01"]),
            "backend-python-01",
        )


if __name__ == "__main__":
    unittest.main()
