"""Expert registry and role resolution helpers."""

from __future__ import annotations

from copy import deepcopy
from typing import Dict, List, Optional


class ExpertRegistry:
    """Resolve project-level expert routing with built-in fallbacks."""

    def __init__(self):
        self._experts: Dict[str, Dict] = {
            "backend-01": {"id": "backend-01", "role": "backend"},
            "backend-02": {"id": "backend-02", "role": "backend"},
            "frontend-01": {"id": "frontend-01", "role": "frontend"},
            "frontend-02": {"id": "frontend-02", "role": "frontend"},
            "tester-01": {"id": "tester-01", "role": "test"},
            "devops-01": {"id": "devops-01", "role": "devops"},
            "frontend-react-01": {"id": "frontend-react-01", "role": "frontend"},
            "frontend-vue-01": {"id": "frontend-vue-01", "role": "frontend"},
            "backend-java-01": {"id": "backend-java-01", "role": "backend"},
            "backend-python-01": {"id": "backend-python-01", "role": "backend"},
        }
        self._default_route = {
            "backend": {"primary": "backend-01", "backup": "backend-02"},
            "frontend": {"primary": "frontend-01", "backup": "frontend-02"},
            "test": {"primary": "tester-01", "backup": None},
            "devops": {"primary": "devops-01", "backup": None},
        }

    def get_expert(self, expert_id: Optional[str]) -> Optional[Dict]:
        if not expert_id:
            return None
        expert = self._experts.get(expert_id)
        if expert:
            return deepcopy(expert)
        return {"id": expert_id}

    def list_experts(self) -> List[Dict]:
        """返回所有已注册专家。"""
        return [deepcopy(expert) for expert in self._experts.values()]

    def get_default_route(self) -> Dict[str, Dict[str, Optional[str]]]:
        """返回角色默认主备路由。"""
        return deepcopy(self._default_route)

    def resolve_role(self, role: str, project_config: Optional[Dict] = None) -> Dict[str, Optional[Dict]]:
        role_cfg = (project_config or {}).get("expert_selection", {}).get(role, {})
        default_cfg = self._default_route.get(role, {"primary": None, "backup": None})

        primary_id = role_cfg.get("primary") or default_cfg.get("primary")
        backup_id = role_cfg.get("backup") or default_cfg.get("backup")

        return {
            "primary": self.get_expert(primary_id),
            "backup": self.get_expert(backup_id),
        }
