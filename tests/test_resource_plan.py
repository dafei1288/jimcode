import json
import tempfile
import unittest

from docker_manager import DockerManager


class TestResourcePlan(unittest.TestCase):
    def test_resource_plan_contract(self):
        plan = {"frontend": {"port": 13000}, "backend": {"port": 13001}}
        self.assertEqual(plan["frontend"]["port"], 13000)
        self.assertEqual(plan["backend"]["port"], 13001)

    def test_read_and_resolve_resource_plan(self):
        manager = DockerManager()
        with tempfile.TemporaryDirectory() as temp_dir:
            with open(f"{temp_dir}/resource_plan.json", "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "frontend": {"port": 13000, "container_port": 4173, "env": {"VITE_API_BASE": "http://localhost:13001"}},
                        "backend": {"port": 13001, "container_port": 8000, "env": {"LOG_LEVEL": "debug"}},
                    },
                    f,
                    ensure_ascii=False,
                )

            frontend = manager._resolve_resource_plan(temp_dir, "frontend")
            backend = manager._resolve_resource_plan(temp_dir, "backend")

            self.assertEqual(frontend["port"], 13000)
            self.assertEqual(frontend["container_port"], 4173)
            self.assertEqual(frontend["env"]["VITE_API_BASE"], "http://localhost:13001")

            self.assertEqual(backend["port"], 13001)
            self.assertEqual(backend["container_port"], 8000)
            self.assertEqual(backend["env"]["LOG_LEVEL"], "debug")


if __name__ == "__main__":
    unittest.main()
