"""Role-permission catalog aggregated from per-module RBAC manifests."""

from .rbac_manifests import (
    ACTION_RANK,
    ANALYZER_ACTIONS,
    BENCH_ACTIONS,
    CATALOGUE_ACTIONS,
    MODULE_MANIFESTS,
    ORDER_ACTIONS,
    REPORT_LIFECYCLE_ACTIONS,
    ROLES,
    SPECIMEN_ACTIONS,
    build_actions,
    build_extra_permission_pairs,
    build_extra_role_permissions,
    build_permission_names,
    build_role_matrix,
    implied_actions,
)

ROLE_MATRIX = build_role_matrix()
EXTRA_ROLE_PERMISSIONS = build_extra_role_permissions()
EXTRA_PERMISSION_PAIRS = build_extra_permission_pairs()
PERMISSION_NAMES = build_permission_names()
ACTIONS = build_actions()


def permission_code(module: str, action: str) -> str:
    return f"{module}.{action}"


def permissions_for_role(role: str) -> set[str]:
    granted = set()
    for manifest in MODULE_MANIFESTS.values():
        for action in manifest.extra_grants.get(role, ()):
            granted.add(permission_code(manifest.module, action))
        level = manifest.role_levels.get(role)
        if level:
            for implied in implied_actions(level):
                granted.add(permission_code(manifest.module, implied))
    return granted


def all_permission_codes() -> list[tuple[str, str]]:
    """(module, action) pairs declared across all module RBAC manifests."""
    pairs = set(EXTRA_PERMISSION_PAIRS)
    for manifest in MODULE_MANIFESTS.values():
        for level in manifest.role_levels.values():
            for implied in implied_actions(level):
                pairs.add((manifest.module, implied))
    return sorted(pairs)
