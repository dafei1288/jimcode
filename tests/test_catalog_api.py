import unittest

from fastapi.testclient import TestClient

from web_ui import app


class TestCatalogAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_get_global_catalog_contract(self):
        response = self.client.get("/api/catalog/global")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("catalog", payload)
        self.assertIn("llm_profiles", payload["catalog"])
        self.assertIn("experts", payload["catalog"])

    def test_get_effective_catalog_contract(self):
        response = self.client.get("/api/catalog/effective")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("catalog", payload)
        catalog = payload["catalog"]
        self.assertIn("routes", catalog)
        self.assertIn("budget_policy", catalog)


if __name__ == "__main__":
    unittest.main()
