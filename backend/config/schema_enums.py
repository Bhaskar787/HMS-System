"""Named OpenAPI enums, resolved after Django loads its app registry."""
from importlib import import_module


def choices_for(module, model, field):
    def choices():
        return getattr(getattr(import_module(module), model), field).choices
    return choices


ENUMS = {
    "StaffStatus": choices_for("apps.identity.models", "StaffProfile", "Status"),
    "PatientStatus": choices_for("apps.patients.models", "Patient", "Status"),
    "AppointmentStatus": choices_for("apps.scheduling.models", "Appointment", "Status"),
    "AppointmentChannel": choices_for("apps.scheduling.models", "Appointment", "Channel"),
    "LocalLevelKind": choices_for("apps.core.models", "LocalLevel", "Kind"),
    "PatientIdentifierKind": choices_for("apps.patients.models", "PatientIdentifier", "Kind"),
    "PatientContactKind": choices_for("apps.patients.models", "PatientContact", "Kind"),
    "PatientAddressKind": choices_for("apps.patients.models", "PatientAddress", "Kind"),
    "PatientConsentKind": choices_for("apps.patients.models", "Consent", "Kind"),
}
