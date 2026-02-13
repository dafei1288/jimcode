"""Policy helpers for impact-based routing."""

from __future__ import annotations

from typing import Iterable


def classify_change_impact(
    user_text: str,
    touched_files: Iterable[str] | None,
    has_api_change: bool,
    has_resource_change: bool,
) -> str:
    """Classify a modify request as micro_fix/module_change/system_change."""
    del user_text  # reserved for future NLP-driven policy checks

    touched = list(touched_files or [])
    if has_resource_change:
        return "system_change"
    if has_api_change or len(touched) > 3:
        return "module_change"
    return "micro_fix"
