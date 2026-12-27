"""Named OpenAPI enums, resolved after Django loads its app registry."""
from importlib import import_module


def choices_for(module, model, field):
    def choices():
        return getattr(getattr(import_module(module), model), field).choices
    return choices


ENUMS = {
    "PatientAccessPurpose": choices_for("apps.patients.models", "PatientDepartmentAccessRequest", "Purpose"),
    "PatientAccessDecisionReason": lambda: import_module("apps.patients.access_services").DECISION_REASONS,
    "PatientAccessRevokeReason": lambda: import_module("apps.patients.access_services").REVOKE_REASONS,
    "LifecycleReason": lambda: import_module("apps.identity.lifecycle_services").REASONS,
    "StaffStatus": choices_for("apps.identity.models", "StaffProfile", "Status"),
    "PatientStatus": choices_for("apps.patients.models", "Patient", "Status"),
    "AppointmentStatus": choices_for("apps.scheduling.models", "Appointment", "Status"),
    "AppointmentChannel": choices_for("apps.scheduling.models", "Appointment", "Channel"),
    "WalkInTicketStatus": choices_for("apps.queue.models", "WalkInTicket", "Status"),
    "LocalLevelKind": choices_for("apps.core.models", "LocalLevel", "Kind"),
    "PatientIdentifierKind": choices_for("apps.patients.models", "PatientIdentifier", "Kind"),
    "PatientContactKind": choices_for("apps.patients.models", "PatientContact", "Kind"),
    "PatientAddressKind": choices_for("apps.patients.models", "PatientAddress", "Kind"),
    "PatientConsentKind": choices_for("apps.patients.models", "Consent", "Kind"),
}
