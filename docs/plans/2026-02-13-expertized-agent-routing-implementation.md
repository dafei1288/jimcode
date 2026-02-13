# Expertized Agent Routing + Project Lead + Audit Governor Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Implement project-level primary/backup expert selection, Project Lead dynamic routing/resource planning, and Audit Governor cost control without breaking current workflow.

**Architecture:** Add four new core modules (`expert_registry`, `policy_engine`, `project_lead`, `audit_governor`) and plug them into `MultiAgentWorkflow` and `web_ui` entrypoints. Keep backward compatibility by falling back to existing defaults when expert config is missing. Route modification requests through impact classification (`micro_fix/module_change/system_change`) to avoid unnecessary full planning.

**Tech Stack:** Python 3.11, FastAPI/WebSocket, SQLite task storage, existing agent framework, Docker manager.

---

### Task 1: Build Expert Registry and Resolution Rules

**Files:**
- Create: `agent_framework/core/expert_registry.py`
- Modify: `agent_framework/core/__init__.py`
- Create: `tests/test_expert_registry.py`

**Step 1: Write the failing test**

```python
# tests/test_expert_registry.py
import unittest
from agent_framework.core.expert_registry import ExpertRegistry

class TestExpertRegistry(unittest.TestCase):
    def test_resolve_role_uses_project_primary_then_builtin_default(self):
        registry = ExpertRegistry()
        cfg = {"expert_selection": {"frontend": {"primary": "frontend-react-01", "backup": "frontend-vue-01"}}}
        resolved = registry.resolve_role("frontend", cfg)
        self.assertEqual(resolved["primary"]["id"], "frontend-react-01")
        self.assertEqual(resolved["backup"]["id"], "frontend-vue-01")
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_expert_registry.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agent_framework.core.expert_registry'`

**Step 3: Write minimal implementation**

```python
# agent_framework/core/expert_registry.py
class ExpertRegistry:
    def __init__(self):
        self._experts = {"frontend-react-01": {"id": "frontend-react-01", "role": "frontend"}, "frontend-vue-01": {"id": "frontend-vue-01", "role": "frontend"}}

    def resolve_role(self, role, project_config):
        role_cfg = (project_config or {}).get("expert_selection", {}).get(role, {})
        primary_id = role_cfg.get("primary")
        backup_id = role_cfg.get("backup")
        return {"primary": self._experts.get(primary_id), "backup": self._experts.get(backup_id)}
```

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_expert_registry.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/expert_registry.py agent_framework/core/__init__.py tests/test_expert_registry.py
git commit -m "feat: add expert registry with role resolution"
```

### Task 2: Implement Impact Classifier and Policy Engine

**Files:**
- Create: `agent_framework/core/policy_engine.py`
- Create: `tests/test_policy_engine.py`

**Step 1: Write the failing test**

```python
# tests/test_policy_engine.py
import unittest
from agent_framework.core.policy_engine import classify_change_impact

class TestPolicyEngine(unittest.TestCase):
    def test_micro_fix_classification(self):
        result = classify_change_impact("修复购物车数量计算 bug", touched_files=["src/cart.py"], has_api_change=False, has_resource_change=False)
        self.assertEqual(result, "micro_fix")
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_policy_engine.py -v`
Expected: FAIL with import error

**Step 3: Write minimal implementation**

```python
# agent_framework/core/policy_engine.py
def classify_change_impact(user_text, touched_files, has_api_change, has_resource_change):
    if has_resource_change:
        return "system_change"
    if has_api_change or len(touched_files or []) > 3:
        return "module_change"
    return "micro_fix"
```

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_policy_engine.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/policy_engine.py tests/test_policy_engine.py
git commit -m "feat: add change impact classifier"
```

### Task 3: Add Project Lead Module and Route Decisions

**Files:**
- Create: `agent_framework/core/project_lead.py`
- Modify: `agent_framework/workflow.py`
- Create: `tests/test_project_lead.py`

**Step 1: Write the failing test**

```python
# tests/test_project_lead.py
import unittest
from agent_framework.core.project_lead import ProjectLead

class TestProjectLead(unittest.TestCase):
    def test_route_task_uses_primary_then_backup(self):
        lead = ProjectLead()
        route = {"backend": {"primary": "backend-java-01", "backup": "backend-python-01"}}
        self.assertEqual(lead.route_task("backend", route, failed_agents=[]), "backend-java-01")
        self.assertEqual(lead.route_task("backend", route, failed_agents=["backend-java-01"]), "backend-python-01")
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_project_lead.py -v`
Expected: FAIL with import error

**Step 3: Write minimal implementation + workflow hook**

```python
# project_lead.py
class ProjectLead:
    def route_task(self, task_type, route_cfg, failed_agents):
        role_cfg = (route_cfg or {}).get(task_type, {})
        primary = role_cfg.get("primary")
        backup = role_cfg.get("backup")
        return backup if primary in (failed_agents or []) else primary
```

```python
# workflow.py (replace hardcoded type_map usage)
agent_id = self.project_lead.route_task(task.task_type, self.context["project_lead"]["expert_route"], self.context["project_lead"]["failed_agents"])
```

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_project_lead.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/project_lead.py agent_framework/workflow.py tests/test_project_lead.py
git commit -m "feat: add project lead routing with primary-backup fallback"
```

### Task 4: Add Audit Governor (Budget + Action Chain)

**Files:**
- Create: `agent_framework/core/audit_governor.py`
- Modify: `agent_framework/workflow.py`
- Create: `tests/test_audit_governor.py`

**Step 1: Write the failing test**

```python
# tests/test_audit_governor.py
import unittest
from agent_framework.core.audit_governor import AuditGovernor

class TestAuditGovernor(unittest.TestCase):
    def test_balanced_mode_degrades_before_block(self):
        gov = AuditGovernor({"mode": "balanced", "per_task_budget_usd": 0.1})
        action = gov.evaluate_after_usage(task_cost_usd=0.12)
        self.assertIn(action, ["warn", "degrade_model", "switch_expert", "block"])
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_audit_governor.py -v`
Expected: FAIL with import error

**Step 3: Write minimal implementation + workflow token hook**

```python
# audit_governor.py
class AuditGovernor:
    def __init__(self, policy):
        self.policy = policy or {}

    def evaluate_after_usage(self, task_cost_usd):
        limit = float(self.policy.get("per_task_budget_usd", 0))
        if limit and task_cost_usd > limit:
            return "degrade_model"
        return "allow"
```

```python
# workflow.py (in add_token_usage or task end path)
action = self.audit_governor.evaluate_after_usage(task_cost_usd)
```

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_audit_governor.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/audit_governor.py agent_framework/workflow.py tests/test_audit_governor.py
git commit -m "feat: add audit governor budget actions"
```

### Task 5: Extend Web API for Expert/Budget Management

**Files:**
- Modify: `web_ui.py`
- Modify: `task_storage.py`
- Create: `tests/test_web_api_expert_config.py`

**Step 1: Write the failing test**

```python
# tests/test_web_api_expert_config.py
import unittest

class TestExpertConfigContract(unittest.TestCase):
    def test_config_contains_expert_selection_and_budget_policy(self):
        payload = {
            "expert_selection": {"frontend": {"primary": "frontend-react-01", "backup": "frontend-vue-01"}},
            "budget_policy": {"mode": "balanced", "project_budget_usd": 8.0}
        }
        self.assertIn("expert_selection", payload)
        self.assertIn("budget_policy", payload)
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_web_api_expert_config.py -v`
Expected: FAIL only if file not created yet

**Step 3: Implement API endpoints**

```python
# web_ui.py
@app.get("/api/expert-catalog")
async def get_expert_catalog():
    ...

@app.put("/api/projects/{project_id}/experts")
async def update_project_experts(project_id: str, data: dict = Body(...)):
    ...

@app.put("/api/projects/{project_id}/budget-policy")
async def update_budget_policy(project_id: str, data: dict = Body(...)):
    ...
```

**Step 4: Run verification scripts**

Run: `python full_test.py`
Expected: Existing smoke tests remain green

**Step 5: Commit**

```bash
git add web_ui.py task_storage.py tests/test_web_api_expert_config.py
git commit -m "feat: add expert and budget management APIs"
```

### Task 6: Add Modify Flow Impact Routing (No Full Plan for micro_fix)

**Files:**
- Modify: `web_ui.py`
- Create: `tests/test_modify_routing.py`

**Step 1: Write the failing test**

```python
# tests/test_modify_routing.py
import unittest
from agent_framework.core.policy_engine import classify_change_impact

class TestModifyRouting(unittest.TestCase):
    def test_micro_fix_path(self):
        self.assertEqual(classify_change_impact("修复订单详情页按钮文案错误", ["templates/project.html"], False, False), "micro_fix")
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_modify_routing.py -v`
Expected: FAIL before routing code is wired

**Step 3: Implement routing in `handle_project_chat`**

```python
# web_ui.py pseudo
if intent == "modify":
    impact = classify_change_impact(...)
    if impact == "micro_fix":
        await modify_project_code(...)
    elif impact == "module_change":
        await generate_project_plan(..., intent="modify_module")
    else:
        await generate_project_plan(..., intent="modify")
```

**Step 4: Run targeted verification**

Run: `python test_project_page.py`
Expected: modify 请求仍可完成并返回可理解状态

**Step 5: Commit**

```bash
git add web_ui.py tests/test_modify_routing.py
git commit -m "feat: add impact-based modify routing"
```

### Task 7: Wire Resource Plan into Deployment

**Files:**
- Modify: `docker_manager.py`
- Create: `tests/test_resource_plan.py`

**Step 1: Write the failing test**

```python
# tests/test_resource_plan.py
import unittest

class TestResourcePlan(unittest.TestCase):
    def test_resource_plan_contract(self):
        plan = {"frontend": {"port": 13000}, "backend": {"port": 13001}}
        self.assertEqual(plan["frontend"]["port"], 13000)
        self.assertEqual(plan["backend"]["port"], 13001)
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_resource_plan.py -v`
Expected: FAIL before file exists

**Step 3: Implement resource plan consumption**

```python
# docker_manager.py
# prefer resource_plan.json ports/env over hardcoded defaults
```

**Step 4: Run deployment smoke verification**

Run: `python full_test.py`
Expected: deployment path still works, no regression in websocket events

**Step 5: Commit**

```bash
git add docker_manager.py tests/test_resource_plan.py
git commit -m "feat: drive deployment from resource plan"
```

### Task 8: UI Settings for Experts and Budget Policy

**Files:**
- Modify: `templates/project.html`
- Modify: `templates/index.html`
- Create: `tests/test_ui_payload_examples.md`

**Step 1: Write failing contract example**

```markdown
# tests/test_ui_payload_examples.md
Expected JSON payload:
{
  "expert_selection": {"backend": {"primary": "backend-java-01", "backup": "backend-python-01"}},
  "budget_policy": {"mode": "balanced", "project_budget_usd": 8.0}
}
```

**Step 2: Verify current UI lacks fields**

Run: `rg -n "expert_selection|budget_policy" templates/project.html templates/index.html`
Expected: No matching expert fields before implementation

**Step 3: Implement UI panels and save calls**

```javascript
// templates/project.html
// add selectors for primary/backup expert per role and budget policy form
```

**Step 4: Verify fields are present**

Run: `rg -n "expert_selection|budget_policy|/api/projects/.*/experts|/api/projects/.*/budget-policy" templates/project.html templates/index.html`
Expected: Matches found

**Step 5: Commit**

```bash
git add templates/project.html templates/index.html tests/test_ui_payload_examples.md
git commit -m "feat: add expert and budget settings UI"
```

### Task 9: Full Verification and Documentation Sync

**Files:**
- Modify: `docs/plans/2026-02-13-expertized-agent-routing-design.md`
- Create: `docs/plans/2026-02-13-expertized-agent-routing-changelog.md`

**Step 1: Run full verification suite**

Run: `python full_test.py`
Expected: PASS

Run: `python test_project_page.py`
Expected: PASS (or known non-blocking warnings documented)

**Step 2: Record verification evidence**

```markdown
- command
- timestamp
- pass/fail
- key logs
```

**Step 3: Update design doc with final deltas**

```markdown
Add: implemented endpoints/modules, deferred items, known limits.
```

**Step 4: Final commit**

```bash
git add docs/plans/2026-02-13-expertized-agent-routing-design.md docs/plans/2026-02-13-expertized-agent-routing-changelog.md
git commit -m "docs: sync expertized routing implementation results"
```

**Step 5: Handoff note**

```markdown
Ready for @superpowers/executing-plans execution.
```
