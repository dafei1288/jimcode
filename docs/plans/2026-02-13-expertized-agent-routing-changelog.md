# Expertized Routing Implementation Changelog

- Date: 2026-02-13
- Scope: Task 1-9 implementation sync
- Status: Completed (current branch/worktree)

## Implemented

- Added core modules:
  - `agent_framework/core/expert_registry.py`
  - `agent_framework/core/policy_engine.py`
  - `agent_framework/core/project_lead.py`
  - `agent_framework/core/audit_governor.py`
- Wired workflow:
  - project-level expert route initialization
  - Project Lead routing in `_assign_agent`
  - Audit Governor budget action hook in token usage path
- Added Web APIs:
  - `GET /api/expert-catalog`
  - `PUT /api/projects/{project_id}/experts`
  - `PUT /api/projects/{project_id}/budget-policy`
- Added modify impact routing:
  - `micro_fix` -> direct modify + deploy
  - `module_change` -> `modify_module` plan path
  - `system_change` -> `modify` plan path
- Added deployment resource-plan consumption:
  - `docker_manager` reads `resource_plan.json`
  - prefers planned host port if available
  - injects planned env vars into container runtime
- Added UI settings:
  - `templates/project.html` settings modal now includes `expert_selection` + `budget_policy`
  - `templates/index.html` generation form now includes `expert_selection` + `budget_policy`
- Added tests/scripts:
  - `tests/test_expert_registry.py`
  - `tests/test_policy_engine.py`
  - `tests/test_project_lead.py`
  - `tests/test_audit_governor.py`
  - `tests/test_web_api_expert_config.py`
  - `tests/test_modify_routing.py`
  - `tests/test_resource_plan.py`
  - `tests/test_ui_payload_examples.md`
  - `full_test.py`
  - `test_project_page.py`

## Verification Evidence

Timestamp baseline: `2026-02-13 17:16:20 +08:00`

- Command: `python -m unittest discover -s tests -p "test_*.py" -v`
  - Result: PASS
  - Key log: `Ran 9 tests ... OK`
- Command: `python -m py_compile agent_framework/workflow.py docker_manager.py task_storage.py web_ui.py full_test.py test_project_page.py agent_framework/core/expert_registry.py agent_framework/core/policy_engine.py agent_framework/core/project_lead.py agent_framework/core/audit_governor.py`
  - Result: PASS
  - Key log: no compile errors
- Command: `python full_test.py`
  - Result: PASS
  - Key log: `ALL SMOKE CHECKS PASSED`
- Command: `python test_project_page.py`
  - Result: PASS
  - Key log: `PROJECT PAGE WS FLOW PASSED`

## Deferred / Known Limits

- `resource_plan` on docker-compose path is not force-applied yet (compose file still authoritative).
- `resource_plan.container_port` is parsed but not force-rewriting existing app startup command.
- Audit cost currently uses configured estimate (`usd_per_1k_tokens`) rather than model-specific live pricing.
