# UI Catalog Contract

Expected independent settings sections on project page:

- `System LLM`
- `LLM Profiles（Catalog）`
- `Experts（Catalog）`
- `Project Routing + Budget（Catalog）`

Expected field keywords:

- `llm_profile_id`
- `avatar`
- `/api/catalog/effective`
- `/api/projects/{project_id}/catalog`

Quick check command:

```bash
rg -n "System LLM|LLM Profiles|Experts（Catalog）|Project Routing \\+ Budget|llm_profile_id|avatar|/api/catalog/" templates/project.html
```
