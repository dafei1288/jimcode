"""Project lead routing logic for task-to-expert assignment."""

from __future__ import annotations

from typing import Dict, Iterable, Optional


class ProjectLead:
    """Select primary/backup expert IDs based on failure history."""

    def route_task(
        self,
        task_type: str,
        route_cfg: Optional[Dict],
        failed_agents: Optional[Iterable[str]] = None,
    ) -> Optional[str]:
        role_cfg = (route_cfg or {}).get(task_type, {})
        failed = set(failed_agents or [])

        primary = role_cfg.get("primary")
        backup = role_cfg.get("backup")

        if primary and primary not in failed:
            return primary
        if backup and backup not in failed:
            return backup
        return primary or backup
