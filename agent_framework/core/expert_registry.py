"""Expert registry and role resolution helpers."""

from __future__ import annotations

from copy import deepcopy
from typing import Dict, List, Optional

from .catalog_loader import CatalogLoader


class ExpertRegistry:
    """Resolve project-level expert routing with catalog-backed defaults."""

    def __init__(
        self,
        project_catalog_path: Optional[str] = None,
        loader: Optional[CatalogLoader] = None,
        effective_catalog: Optional[Dict] = None,
    ):
        self.loader = loader or CatalogLoader()
        self.project_catalog_path = project_catalog_path
        if effective_catalog is not None:
            # Hard switch: runtime source-of-truth is catalog, so fail fast on invalid payload.
            self.loader.validate_catalog(effective_catalog)
            self._catalog = deepcopy(effective_catalog)
        else:
            self._catalog = self.loader.load_effective_catalog(project_catalog_path)
        self._experts: Dict[str, Dict] = deepcopy(self._catalog.get("experts", {}))
        self._default_route: Dict[str, Dict[str, Optional[str]]] = deepcopy(self._catalog.get("routes", {}))

    def refresh(self, project_catalog_path: Optional[str] = None) -> None:
        """Reload experts/routes from effective catalog."""
        if project_catalog_path is not None:
            self.project_catalog_path = project_catalog_path
        self._catalog = self.loader.load_effective_catalog(self.project_catalog_path)
        self._experts = deepcopy(self._catalog.get("experts", {}))
        self._default_route = deepcopy(self._catalog.get("routes", {}))

    def get_effective_catalog(self) -> Dict:
        return deepcopy(self._catalog)

    def get_expert(self, expert_id: Optional[str]) -> Optional[Dict]:
        if not expert_id:
            return None
        expert = self._experts.get(expert_id)
        if expert:
            enriched = deepcopy(expert)
            enriched.setdefault("id", expert_id)
            return enriched
        return {"id": expert_id}

    def list_experts(self, role: Optional[str] = None, enabled_only: bool = False) -> List[Dict]:
        """Return experts for UI display and routing."""
        results: List[Dict] = []
        for expert_id, expert in self._experts.items():
            if role and expert.get("role") != role:
                continue
            if enabled_only and expert.get("enabled") is False:
                continue
            payload = deepcopy(expert)
            payload.setdefault("id", expert_id)
            results.append(payload)
        return results

    def get_default_route(self) -> Dict[str, Dict[str, Optional[str]]]:
        """Return role default primary/backup routing from catalog."""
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
