import unittest

from agent_framework.core.policy_engine import classify_change_impact
from web_ui import decide_modify_intent


class TestModifyRouting(unittest.TestCase):
    def test_micro_fix_path(self):
        self.assertEqual(
            classify_change_impact(
                "修复订单详情页按钮文案错误",
                ["templates/project.html"],
                False,
                False,
            ),
            "micro_fix",
        )

    def test_intent_mapping_for_modify(self):
        self.assertEqual(decide_modify_intent("micro_fix"), "micro_fix_direct")
        self.assertEqual(decide_modify_intent("module_change"), "modify_module")
        self.assertEqual(decide_modify_intent("system_change"), "modify")


if __name__ == "__main__":
    unittest.main()
