"""Resolve expert -> llm profile and build client instances."""

from __future__ import annotations

import os
from functools import lru_cache
import logging
from typing import Dict, Optional

from .llm_client import AnthropicClient, MockLLMClient, OpenAIClient, ThirdPartyLLMClient

logger = logging.getLogger(__name__)


def resolve_expert_profile(catalog: Dict, expert_id: str) -> Optional[Dict]:
    """Return llm profile dict for an expert id."""
    experts = (catalog or {}).get("experts", {}) or {}
    profiles = (catalog or {}).get("llm_profiles", {}) or {}
    expert = experts.get(expert_id)
    if not expert:
        return None
    profile_id = expert.get("llm_profile_id")
    if not profile_id:
        return None
    profile = profiles.get(profile_id)
    if not profile:
        return None

    payload = dict(profile)
    payload["id"] = profile_id
    return payload


@lru_cache(maxsize=64)
def _client_cache_keyed(
    llm_type: str,
    api_key: str,
    base_url: str,
    model: str,
):
    """Internal cached client factory keyed by normalized tuple."""
    try:
        if llm_type == "openai":
            if not api_key:
                return MockLLMClient()
            return OpenAIClient(api_key=api_key or None, base_url=base_url or None)
        if llm_type == "anthropic":
            if not api_key:
                return MockLLMClient()
            return AnthropicClient(api_key=api_key or None, base_url=base_url or None)
        if llm_type in {"third_party", "ollama"}:
            return ThirdPartyLLMClient(
                api_key=api_key or None,
                base_url=base_url or None,
                model=model or "default-model",
            )
        return MockLLMClient()
    except Exception as exc:  # pragma: no cover - defensive fallback
        logger.warning(
            "Failed to initialize %s client from profile, fallback to MockLLMClient: %s",
            llm_type,
            exc,
        )
        return MockLLMClient()


def build_client_from_profile(profile: Optional[Dict]):
    """Build a concrete llm client from profile payload."""
    if not profile:
        return MockLLMClient()

    llm_type = str(profile.get("llm_type", "mock") or "mock").lower()
    api_key = str(profile.get("api_key", "") or "")
    base_url = str(profile.get("base_url", "") or "")
    model = str(profile.get("model", "") or "")

    # Prefer explicit key; otherwise read provider-specific env key for runtime usage.
    if not api_key:
        if llm_type == "openai":
            api_key = str(os.getenv("OPENAI_API_KEY", "") or "")
        elif llm_type == "anthropic":
            api_key = str(os.getenv("ANTHROPIC_API_KEY", "") or "")
        elif llm_type in {"third_party", "ollama"}:
            api_key = str(os.getenv("LLM_API_KEY", "") or "")

    return _client_cache_keyed(llm_type, api_key, base_url, model)


def apply_profile_to_agent(agent, profile: Optional[Dict]) -> None:
    """Apply profile model params and client to an existing agent."""
    if not profile:
        return

    agent.llm = build_client_from_profile(profile)

    model = profile.get("model")
    if model:
        agent.config.model = str(model)

    if "temperature" in profile and profile.get("temperature") is not None:
        try:
            agent.config.temperature = float(profile.get("temperature"))
        except (TypeError, ValueError):
            pass

    if "max_tokens" in profile and profile.get("max_tokens") is not None:
        try:
            agent.config.max_tokens = int(profile.get("max_tokens"))
        except (TypeError, ValueError):
            pass
