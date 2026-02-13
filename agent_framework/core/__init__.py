# Multi-Agent Framework Core

from .code_generation import (
    DynamicCodeGenerator,
    CodeExample,
    validate_generated_code,
    FASTAPI_EXAMPLES,
    NODEJS_EXAMPLES,
    DOCKERFILE_EXAMPLES,
    REQUIREMENTS_EXAMPLES,
    NETWORKING_RULES,
)
from .self_healing import (
    SelfHealingAgent,
    CodeVerifier,
    VerificationResult,
    FixResult,
)
from .expert_registry import ExpertRegistry
from .policy_engine import classify_change_impact
from .project_lead import ProjectLead
from .audit_governor import AuditGovernor
from .catalog_loader import (
    CatalogLoader,
    CatalogValidationError,
    GLOBAL_CATALOG_PATH,
    PROJECT_CATALOG_RELATIVE_PATH,
)
from .catalog_defaults import get_default_catalog
from .llm_profile_resolver import (
    resolve_expert_profile,
    build_client_from_profile,
    apply_profile_to_agent,
)

__all__ = [
    'DynamicCodeGenerator',
    'CodeExample',
    'validate_generated_code',
    'FASTAPI_EXAMPLES',
    'NODEJS_EXAMPLES',
    'DOCKERFILE_EXAMPLES',
    'REQUIREMENTS_EXAMPLES',
    'NETWORKING_RULES',
    'SelfHealingAgent',
    'CodeVerifier',
    'VerificationResult',
    'FixResult',
    'ExpertRegistry',
    'classify_change_impact',
    'ProjectLead',
    'AuditGovernor',
    'CatalogLoader',
    'CatalogValidationError',
    'GLOBAL_CATALOG_PATH',
    'PROJECT_CATALOG_RELATIVE_PATH',
    'get_default_catalog',
    'resolve_expert_profile',
    'build_client_from_profile',
    'apply_profile_to_agent',
]
