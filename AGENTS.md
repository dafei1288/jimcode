# Repository Guidelines

## Project Structure & Module Organization
- `agent_framework/` houses the core framework: `core/` (agent base classes, LLM clients, task manager, tools) and `agents/` (planner/developer/judge implementations). The orchestration entry is `agent_framework/workflow.py`.
- `web_ui.py` is the FastAPI Web UI entrypoint; `templates/` and `static/` contain the UI assets.
- `task_storage.py` manages persisted task state; `data/` stores the SQLite DB (default `data/tasks.db`).
- `output/` contains generated projects and should be treated as build/artifact output.
- Test and diagnostic scripts live at repo root (e.g., `full_test.py`, `test_project_page.py`, `web_test.py`).

## Build, Test, and Development Commands
- `pip install -r requirements.txt` installs runtime dependencies.
- `python web_ui.py` starts the Web UI (FastAPI + WebSocket). It defaults to `http://localhost:9215`.
- `python demo.py` runs the CLI demo workflow (requires API keys if you enable OpenAI/third‑party modes).
- `python full_test.py` runs an end-to-end Web UI/API/WebSocket smoke test.
- `python test_project_page.py` exercises the project page WebSocket flow; update `BASE_URL`/`WS_URL` if your server isn’t on port 9626.

## Coding Style & Naming Conventions
- Python code follows a PEP 8‑like style: 4‑space indentation, `snake_case` functions/variables, `CamelCase` classes, and `UPPER_CASE` constants.
- Keep imports grouped (stdlib, third‑party, local). Add new dependencies to `requirements.txt`.
- No formatter or linter config is present; keep changes consistent with nearby files.

## Testing Guidelines
- Tests are primarily executable scripts, not a pytest suite. Prefer running the specific script for the behavior you changed.
- WebSocket tests assume a running server; start `web_ui.py` first and verify the expected port in each script.

## Commit & Pull Request Guidelines
- This checkout has no `.git` history, so no existing commit conventions are available. Use short, imperative subjects (e.g., “Fix WebSocket reconnect flow”).
- PRs should include: a concise summary, test commands run, and screenshots for Web UI changes. Link any related issue or task ID.

## Security & Configuration Tips
- API keys (e.g., `OPENAI_API_KEY`) must be provided via environment variables; don’t hard‑code secrets.
- If you rely on Docker features in `docker_manager.py`, ensure Docker Desktop is running before testing.
