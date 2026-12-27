"""Generate documentation from the checked-in OpenAPI contract and Django metadata.

Run from backend with the configured Django environment. No database queries are made.
"""
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
DOCS = BACKEND / "developerdocs"
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from apps.identity.rbac_catalog import ROLES, permissions_for_role

METHODS = {"get", "post", "put", "patch", "delete"}


def access(path, method):
    p = path.removeprefix("/api/v1/")
    if p == "/api/schema/":
        return "Schema endpoint"
    if p.startswith("health/"):
        return "Public"
    if p in ("auth/login/", "auth/password/setup/"):
        return "Public, credential validation and throttling"
    if p in ("auth/refresh/", "auth/logout/"):
        return "Valid refresh credential; audience and session checks"
    if p.startswith("auth/"):
        return "Staff JWT; password-change restrictions apply"
    if p.startswith("facilities/"):
        return "System superuser"
    if p.startswith("clinical-setup/"):
        return ("Doctor ownership and appointments.read" if "my-sessions" in p else
                "admin.write or appointments.manage_own_setup with doctor ownership")
    if p.startswith("portal/"):
        if any(p.startswith("portal/" + n) for n in ("capabilities/", "register/", "login/", "link/", "otp/")):
            return "Public or challenge holder; facility, module and OTP checks"
        if p.startswith("portal/recovery/"):
            return "Staff JWT, registration.write and portal.recover_account, facility-wide"
        return "Patient JWT, verified ownership, configured facility and portal module"
    if p.startswith("patients/"):
        return "registration.read" if method == "get" else "registration.write"
    if p.startswith("scheduling/"):
        if p.endswith(("start-consultation/", "complete/")):
            return "emr.write and own practitioner"
        return "appointments.read" if method == "get" else "appointments.write"
    if p.startswith("staff/accounts/"):
        return "admin.write and delegated staff scope"
    if p.startswith("rbac/check/"):
        return "Staff JWT; own effective access"
    if p.startswith("roles/") and method == "put":
        return "System superuser; global role definition"
    if p.startswith(("staff/accounts/", "role-assignments/", "departments/create/", "modules/")) and method != "get":
        return "admin.write and applicable delegation or facility-wide checks"
    return "admin.read; additional scope and superuser checks where applicable"


def api_reference():
    schema = json.loads((DOCS / "reference/openapi.json").read_text())
    lines = ["# API operation index", "",
             "Generated from [OpenAPI](openapi.json). Paths below are absolute.",
             "The contract supplies field types and response schemas. Authorization summaries",
             "are a guide to the backend checks, which also enforce active assignments,",
             "module switches and scope. See [security](../security.md) and [portal authorization](../portal-authorization.md).", "",
             "| Method | Path | Access | Responses |", "|---|---|---|---|"]
    details = []
    for path, ops in sorted(schema["paths"].items()):
        for method, op in ops.items():
            if method not in METHODS:
                continue
            codes = ", ".join(op.get("responses", {}))
            lines.append(f"| {method.upper()} | `{path}` | {access(path, method)} | {codes} |")
            body = op.get("requestBody", {}).get("content", {})
            params = op.get("parameters", [])
            details.append(f"### {method.upper()} `{path}`\n")
            if body:
                ref = next(iter(body.values())).get("schema", {}).get("$ref", "")
                details.append(f"Request schema: `{ref.rsplit('/', 1)[-1] or 'inline'}`.\n")
            if params:
                details.append("Parameters: " + ", ".join(
                    f"`{p.get('name', '?')}` ({p.get('in', '?')}{', required' if p.get('required') else ''})"
                    for p in params if isinstance(p, dict)) + ".\n")
            for code, response in op.get("responses", {}).items():
                shape = response.get("content", {}).get("application/json", {}).get("schema", {})
                ref = shape.get("$ref", "") if isinstance(shape, dict) else ""
                details.append(f"- {code}: `{ref.rsplit('/', 1)[-1] or 'inline / empty'}`")
            details.append("")
    (DOCS / "reference/api-operations.md").write_text("\n".join(lines + ["", "## Response and request schemas", ""] + details))


def matrix():
    lines = ["# Default role permission matrix", "",
             "Generated from `identity/rbac_catalog.py`, including implied read and extra grants.",
             "This is the seed catalog. Live customized grants and effective scope may differ.",
             "Use the RBAC matrix API to inspect current grants.", "",
             "| Role | Permission codes |", "|---|---|"]
    for role in ROLES:
        lines.append(f"| {role} | " + ", ".join(f"`{p}`" for p in sorted(permissions_for_role(role))) + " |")
    (DOCS / "reference/default-role-permissions.md").write_text("\n".join(lines) + "\n")


def models():
    import django
    django.setup()
    from django.apps import apps
    from django.db.models import ForeignKey, OneToOneField

    labels = {"core", "identity", "patients", "scheduling", "portal"}
    models_list = sorted((m for m in apps.get_models() if m._meta.app_label in labels),
                         key=lambda m: m._meta.label_lower)
    lines = ["# Model relationship reference", "",
             "Generated from Django model metadata without querying the database.",
             "Only concrete HMS models are listed. Django framework tables and implicit",
             "many-to-many tables are omitted. See migrations for historical changes.", "",
             "| Model | Primary key | Outgoing relations and deletion behavior |", "|---|---|---|"]
    mermaid = ["erDiagram"]
    for model in models_list:
        label = model._meta.label
        relations = []
        for field in model._meta.fields:
            if isinstance(field, (ForeignKey, OneToOneField)):
                target = field.remote_field.model._meta.label
                delete = field.remote_field.on_delete.__name__
                relations.append(f"`{field.name}` → {target} ({delete}{', nullable' if field.null else ''})")
                if field.remote_field.model._meta.app_label in labels:
                    a = target.replace(".", "_").upper()
                    b = label.replace(".", "_").upper()
                    end = "o|" if field.one_to_one else "o{"
                    left = 'o|' if field.null else '||'
                    mermaid.append(f'  {a} {left}--{end} {b} : "{field.name}"')
        lines.append(f"| {label} | `{model._meta.pk.name}` | " + "<br>".join(relations or ["None"]) + " |")
    (DOCS / "reference/model-relationships.md").write_text("\n".join(lines) + "\n")
    (DOCS / "diagrams/model-relationships.mmd").write_text("\n".join(mermaid) + "\n")


if __name__ == "__main__":
    api_reference()
    matrix()
    models()
