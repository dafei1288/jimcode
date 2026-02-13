# Expert Catalog Hard-Switch Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace legacy expert/LLM coupling with a YAML catalog system (global defaults + project overrides), add persona-rich experts (including avatar), and drive routing/model selection from catalog only.

**Architecture:** Introduce a new catalog layer (`catalog_loader`) that reads and merges global/project YAML into an effective catalog, then refactor routing and model selection to consume this catalog. Split UI/API into independent management flows for LLM profiles, experts, and project routing/budget. Use hard switch (no legacy fallback path).

**Tech Stack:** Python 3.11, FastAPI/WebSocket, PyYAML, existing agent framework, unittest, current Web templates.

---

### Task 1: Add catalog loader and schema validation

**Files:**
- Create: `agent_framework/core/catalog_loader.py`
- Modify: `agent_framework/core/__init__.py`
- Create: `tests/test_catalog_loader.py`

**Step 1: Write the failing test**

```python
# tests/test_catalog_loader.py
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
            global_file.write_text("""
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
""", encoding="utf-8")
            project_file.write_text("""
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
""", encoding="utf-8")
            loader = CatalogLoader(global_file, project_file)
            merged = loader.load_effective_catalog()
            self.assertEqual(merged["experts"]["backend_evan"]["name"], "Evan-Pro")
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_catalog_loader.py -v`
Expected: FAIL with import error

**Step 3: Write minimal implementation**

- Implement YAML reading, dict merge, and required field validation.
- Implement hard validation for:
  - `experts.*.llm_profile_id` exists in `llm_profiles`
  - routes expert refs exist
  - required expert fields include `avatar` (optional but normalized)

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_catalog_loader.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/catalog_loader.py agent_framework/core/__init__.py tests/test_catalog_loader.py
git commit -m "feat: add YAML catalog loader with project-over-global merge"
```

### Task 2: Add built-in catalog templates and bootstrap generation

**Files:**
- Create: `config/catalog/catalog.yaml`
- Create: `agent_framework/core/catalog_defaults.py`
- Modify: `web_ui.py`
- Create: `tests/test_catalog_bootstrap.py`

**Step 1: Write the failing test**

- Test that missing global file auto-creates template with `claude_reasoner`, `ollama_qwen_coder`, and role coverage experts.

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_catalog_bootstrap.py -v`
Expected: FAIL

**Step 3: Write minimal implementation**

- Add default catalog template generator.
- Ensure startup path creates `~/.agents/catalog/catalog.yaml` if missing.

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_catalog_bootstrap.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add config/catalog/catalog.yaml agent_framework/core/catalog_defaults.py web_ui.py tests/test_catalog_bootstrap.py
git commit -m "feat: bootstrap global catalog template when missing"
```

### Task 3: Refactor ExpertRegistry to persona-rich experts

**Files:**
- Modify: `agent_framework/core/expert_registry.py`
- Modify: `agent_framework/workflow.py`
- Modify: `tests/test_expert_registry.py`

**Step 1: Write the failing test**

- Assert `list_experts()` contains `name/personality/specialties/working_style/avatar/llm_profile_id`.
- Assert each role has at least 1-2 experts in catalog-driven data.

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_expert_registry.py -v`
Expected: FAIL

**Step 3: Write minimal implementation**

- Replace hardcoded minimal expert map with catalog-driven data from `CatalogLoader`.
- Keep route resolution unchanged externally (`primary/backup`) but backed by catalog.

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_expert_registry.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/expert_registry.py agent_framework/workflow.py tests/test_expert_registry.py
git commit -m "feat: use persona-rich catalog experts in registry"
```

### Task 4: Bind expert to LLM profile at runtime

**Files:**
- Create: `agent_framework/core/llm_profile_resolver.py`
- Modify: `agent_framework/workflow.py`
- Modify: `web_ui.py`
- Create: `tests/test_llm_profile_binding.py`

**Step 1: Write the failing test**

- Assert selected backend expert with `llm_profile_id=ollama_qwen_coder` resolves to ollama profile config.

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_llm_profile_binding.py -v`
Expected: FAIL

**Step 3: Write minimal implementation**

- Add resolver from expert -> llm profile config.
- Before task execution, assign resolved client/profile to selected agent.
- Hard switch: do not use legacy expert/LLM coupling.

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_llm_profile_binding.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add agent_framework/core/llm_profile_resolver.py agent_framework/workflow.py web_ui.py tests/test_llm_profile_binding.py
git commit -m "feat: bind runtime agent model via expert llm profile"
```

### Task 5: Add catalog APIs (global/project/effective)

**Files:**
- Modify: `web_ui.py`
- Modify: `task_storage.py`
- Create: `tests/test_catalog_api.py`

**Step 1: Write the failing test**

- Assert API contract:
  - `GET /api/catalog/effective`
  - `GET/PUT /api/catalog/global`
  - `GET/PUT /api/projects/{project_id}/catalog`

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_catalog_api.py -v`
Expected: FAIL

**Step 3: Write minimal implementation**

- Add endpoints and file persistence.
- Keep `/experts` and `/budget-policy` as wrappers into project catalog node updates.

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_catalog_api.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add web_ui.py task_storage.py tests/test_catalog_api.py
git commit -m "feat: add global/project/effective catalog APIs"
```

### Task 6: Split UI into independent catalog sections

**Files:**
- Modify: `templates/project.html`
- Modify: `templates/index.html`
- Create: `tests/test_ui_catalog_contract.md`

**Step 1: Write failing contract check**

```markdown
Expected UI sections:
- LLM Profiles
- Experts (name/avatar/personality/specialties/working_style/llm_profile_id)
- Project Routing + Budget Policy
```

**Step 2: Verify current UI lacks split**

Run: `rg -n "LLM Profiles|Experts|Project Routing|llm_profile_id|avatar" templates/project.html templates/index.html`
Expected: missing or partial

**Step 3: Write minimal implementation**

- Move expert controls out of current LLM-only settings flow.
- Add avatar render in expert list/cards.
- Wire UI actions to new catalog APIs.

**Step 4: Verify fields are present**

Run: `rg -n "LLM Profiles|Experts|Project Routing|llm_profile_id|avatar|/api/catalog/" templates/project.html templates/index.html`
Expected: matches found

**Step 5: Commit**

```bash
git add templates/project.html templates/index.html tests/test_ui_catalog_contract.md
git commit -m "feat: split UI into llm profiles, experts, and routing"
```

### Task 7: Hard-switch runtime to catalog-only paths

**Files:**
- Modify: `web_ui.py`
- Modify: `agent_framework/workflow.py`
- Modify: `agent_framework/core/policy_engine.py`
- Create: `tests/test_hard_switch.py`

**Step 1: Write failing test**

- Assert workflow fails fast when catalog is invalid/missing required keys.
- Assert legacy ad-hoc expert fields are not used as source of truth.

**Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_hard_switch.py -v`
Expected: FAIL

**Step 3: Write minimal implementation**

- Replace legacy read path with catalog effective path in runtime init.
- Remove/disable compatibility shim logic.

**Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_hard_switch.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add web_ui.py agent_framework/workflow.py agent_framework/core/policy_engine.py tests/test_hard_switch.py
git commit -m "refactor: hard switch to catalog-only routing and profile selection"
```

### Task 8: Update docs and examples

**Files:**
- Modify: `README.md`
- Modify: `docs/plans/2026-02-13-expert-catalog-design.md`
- Create: `docs/plans/2026-02-13-expert-catalog-implementation-changelog.md`

**Step 1: Write failing docs checklist**

- Define expected docs sections:
  - catalog locations
  - merge precedence
  - avatar field
  - API list

**Step 2: Verify missing docs**

Run: `rg -n "catalog.yaml|llm_profiles|avatar|/api/catalog/effective" README.md docs/plans/2026-02-13-expert-catalog-design.md`
Expected: partial/missing

**Step 3: Write minimal implementation**

- Sync README and changelog with final API/schema/commands.

**Step 4: Verify docs contain required sections**

Run: `rg -n "catalog.yaml|llm_profiles|avatar|/api/catalog/effective|project-over-global" README.md docs/plans/2026-02-13-expert-catalog-design.md docs/plans/2026-02-13-expert-catalog-implementation-changelog.md`
Expected: matches found

**Step 5: Commit**

```bash
git add README.md docs/plans/2026-02-13-expert-catalog-design.md docs/plans/2026-02-13-expert-catalog-implementation-changelog.md
git commit -m "docs: add catalog hard-switch schema and API guidance"
```

### Task 9: Full verification

**Files:**
- Modify: `full_test.py`
- Modify: `test_project_page.py`
- Create: `tests/test_catalog_e2e.py`

**Step 1: Write failing e2e test**

- Validate end-to-end flow includes catalog API and expert avatar/model binding visibility.

**Step 2: Run failing check**

Run: `python -m unittest tests/test_catalog_e2e.py -v`
Expected: FAIL

**Step 3: Implement test updates**

- Extend smoke scripts to assert new catalog endpoints and effective payload shape.

**Step 4: Run full verification**

Run: `python -m unittest discover -s tests -p "test_*.py" -v`
Expected: PASS

Run: `python full_test.py`
Expected: PASS

Run: `python test_project_page.py`
Expected: PASS

**Step 5: Commit**

```bash
git add full_test.py test_project_page.py tests/test_catalog_e2e.py
git commit -m "test: verify catalog hard-switch e2e flow"
```

---

Ready for @superpowers/executing-plans execution.
