"""Load, merge and validate YAML-based expert/llm catalogs."""

from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from .catalog_defaults import get_default_catalog


GLOBAL_CATALOG_PATH = Path.home() / ".agents" / "catalog" / "catalog.yaml"
PROJECT_CATALOG_RELATIVE_PATH = Path("config") / "catalog" / "catalog.yaml"


class CatalogValidationError(ValueError):
    """Raised when a catalog payload is invalid."""


class CatalogLoader:
    """Manage global/project catalog files and effective merged catalog."""

    REQUIRED_EXPERT_FIELDS = {
        "name",
        "role",
        "personality",
        "specialties",
        "working_style",
        "persona_prompt",
        "llm_profile_id",
    }

    def __init__(
        self,
        global_catalog_path: Optional[Path | str] = None,
        project_catalog_path: Optional[Path | str] = None,
    ):
        self.global_catalog_path = Path(global_catalog_path) if global_catalog_path else GLOBAL_CATALOG_PATH
        self.project_catalog_path = Path(project_catalog_path) if project_catalog_path else None

    @staticmethod
    def resolve_project_catalog_path(project_root: Optional[Path | str]) -> Path:
        """Resolve `<project_root>/config/catalog/catalog.yaml`."""
        root = Path(project_root) if project_root else Path.cwd()
        return root / PROJECT_CATALOG_RELATIVE_PATH

    def ensure_global_catalog(self) -> Path:
        """Create global catalog file with defaults if missing."""
        path = self.global_catalog_path
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            self.write_catalog(path, get_default_catalog())
        return path

    def load_catalog(self, path: Optional[Path | str]) -> Dict[str, Any]:
        if not path:
            return {}
        resolved = Path(path)
        if not resolved.exists():
            return {}
        with open(resolved, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            raise CatalogValidationError(f"catalog must be mapping: {resolved}")
        return data

    def write_catalog(self, path: Path | str, catalog: Dict[str, Any], validate: bool = True) -> Path:
        if validate:
            self.validate_catalog(catalog)
        resolved = Path(path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        with open(resolved, "w", encoding="utf-8") as f:
            yaml.safe_dump(catalog, f, allow_unicode=True, sort_keys=False)
        return resolved

    def merge_catalogs(self, global_catalog: Dict[str, Any], project_catalog: Dict[str, Any]) -> Dict[str, Any]:
        global_catalog = deepcopy(global_catalog or {})
        project_catalog = deepcopy(project_catalog or {})

        merged = {
            "version": project_catalog.get("version", global_catalog.get("version", 1)),
            "llm_profiles": {},
            "experts": {},
            "routes": {},
            "budget_policy": {},
        }

        for section in ("llm_profiles", "experts", "routes"):
            base = global_catalog.get(section, {}) or {}
            override = project_catalog.get(section, {}) or {}
            if not isinstance(base, dict) or not isinstance(override, dict):
                raise CatalogValidationError(f"{section} must be mapping")
            merged[section] = {**base, **override}

        budget_global = global_catalog.get("budget_policy", {}) or {}
        budget_project = project_catalog.get("budget_policy", {}) or {}
        if not isinstance(budget_global, dict) or not isinstance(budget_project, dict):
            raise CatalogValidationError("budget_policy must be mapping")
        merged["budget_policy"] = budget_project or budget_global

        return merged

    def load_effective_catalog(self, project_catalog_path: Optional[Path | str] = None) -> Dict[str, Any]:
        self.ensure_global_catalog()
        global_catalog = self.load_catalog(self.global_catalog_path)
        project_path = Path(project_catalog_path) if project_catalog_path else self.project_catalog_path
        project_catalog = self.load_catalog(project_path)

        merged = self.merge_catalogs(global_catalog, project_catalog)
        self.validate_catalog(merged)
        return merged

    def validate_catalog(self, catalog: Dict[str, Any]) -> None:
        if not isinstance(catalog, dict):
            raise CatalogValidationError("catalog must be a mapping")

        llm_profiles = catalog.get("llm_profiles") or {}
        experts = catalog.get("experts") or {}
        routes = catalog.get("routes") or {}

        if not isinstance(llm_profiles, dict) or not llm_profiles:
            raise CatalogValidationError("llm_profiles must be non-empty mapping")
        if not isinstance(experts, dict) or not experts:
            raise CatalogValidationError("experts must be non-empty mapping")
        if not isinstance(routes, dict) or not routes:
            raise CatalogValidationError("routes must be non-empty mapping")

        for expert_id, expert in experts.items():
            if not isinstance(expert, dict):
                raise CatalogValidationError(f"expert {expert_id} must be mapping")
            missing = self.REQUIRED_EXPERT_FIELDS - set(expert.keys())
            if missing:
                raise CatalogValidationError(f"expert {expert_id} missing fields: {sorted(missing)}")
            profile_id = expert.get("llm_profile_id")
            if profile_id not in llm_profiles:
                raise CatalogValidationError(
                    f"expert {expert_id} references missing llm_profile_id: {profile_id}"
                )
            avatar = expert.get("avatar")
            if avatar is not None and not isinstance(avatar, str):
                raise CatalogValidationError(f"expert {expert_id} avatar must be string")
            specialties = expert.get("specialties")
            if not isinstance(specialties, list) or not specialties:
                raise CatalogValidationError(f"expert {expert_id} specialties must be non-empty list")

        for role, route in routes.items():
            if not isinstance(route, dict):
                raise CatalogValidationError(f"route {role} must be mapping")
            primary = route.get("primary")
            backup = route.get("backup")
            if primary and primary not in experts:
                raise CatalogValidationError(f"route {role}.primary references missing expert: {primary}")
            if backup and backup not in experts:
                raise CatalogValidationError(f"route {role}.backup references missing expert: {backup}")
            if not primary:
                raise CatalogValidationError(f"route {role}.primary is required")

        budget = catalog.get("budget_policy") or {}
        if not isinstance(budget, dict):
            raise CatalogValidationError("budget_policy must be mapping")

    def write_global_catalog(self, catalog: Dict[str, Any]) -> Path:
        return self.write_catalog(self.global_catalog_path, catalog)

    def write_project_catalog(self, catalog: Dict[str, Any], project_catalog_path: Optional[Path | str] = None) -> Path:
        target = Path(project_catalog_path) if project_catalog_path else self.project_catalog_path
        if not target:
            raise CatalogValidationError("project catalog path is required")
        if not isinstance(catalog, dict):
            raise CatalogValidationError("project catalog must be mapping")

        # Project catalog is an overlay. Validate against merged effective catalog,
        # then persist the overlay itself to keep overrides minimal and reusable.
        self.ensure_global_catalog()
        global_catalog = self.load_catalog(self.global_catalog_path)
        merged = self.merge_catalogs(global_catalog, catalog)
        self.validate_catalog(merged)
        return self.write_catalog(target, catalog, validate=False)

    @staticmethod
    def is_avatar_path_valid(avatar: Optional[str]) -> bool:
        if not avatar:
            return True
        if avatar.startswith("/static/"):
            return True
        return avatar.startswith("http://") or avatar.startswith("https://")
