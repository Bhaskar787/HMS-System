"""Named OpenAPI enums, resolved after Django loads its app registry."""
from importlib import import_module


def choices_for(module, model, field):
    def choices():
        return getattr(getattr(import_module(module), model), field).choices
    return choices


ENUMS = {
    "EmergencyVisitStatus": choices_for("apps.emergency.models", "EmergencyVisit", "Status"),
    "EmergencyDispositionKind": choices_for("apps.emergency.models", "Disposition", "Kind"),
    "AdmissionRequestStatus": choices_for("apps.emergency.models", "AdmissionRequest", "Status"),
    "AdmissionStatus": choices_for("apps.ipd.models", "Admission", "Status"),
    "AdmissionSource": choices_for("apps.ipd.models", "Admission", "Source"),
    "WardBedStatus": choices_for("apps.ipd.models", "Bed", "Status"),
    "BedChargeUnit": choices_for("apps.ipd.models", "BedChargeRule", "Unit"),
    "AdmissionOutcome": choices_for("apps.ipd.models", "Discharge", "Kind"),
    "DoseOutcome": choices_for("apps.ipd.models", "DoseRecord", "Outcome"),
    "FluidKind": choices_for("apps.ipd.models", "FluidEntry", "Kind"),
    "MedicationOrderStatus": choices_for("apps.ipd.models", "MedicationOrder", "Status"),
    "EncounterStatus": choices_for("apps.emr.models", "Encounter", "Status"),
    "AnalyzerInstrumentStatus": choices_for("apps.laboratory.models", "LabInstrument", "Status"),
    "LaboratoryReportWithdrawalReason": ("synthetic_safety_hold", "synthetic_identity_hold"),
    "LaboratoryReportArtifactStatus": choices_for("apps.laboratory.models", "LabReportArtifact", "Status"),
    "LaboratoryReportAvailableAction": ("generate", "download"),
    "LaboratoryReportBlocker": (
        "version_invalidated", "version_ineligible", "artifact_pending", "artifact_failed", "artifact_missing",
    ),
    "LaboratoryReviewBlocker": lambda: import_module("apps.laboratory.review_selectors").BLOCKER_CODES,
    "LaboratoryCriticalChannel": ("synthetic_in_app",),
    "LaboratoryCriticalAssessment": choices_for("apps.laboratory.models", "LabCriticalNotification", "Assessment"),
    "LaboratoryCriticalBasis": choices_for("apps.laboratory.models", "LabCriticalNotification", "Basis"),
    "LaboratoryCriticalEventKind": choices_for("apps.laboratory.models", "LabCriticalEvent", "Kind"),
    "LaboratoryResultState": choices_for("apps.laboratory.models", "LabResultSet", "State"),
    "LaboratoryReviewAction": choices_for("apps.laboratory.models", "LabReviewDecision", "Action"),
    "LaboratoryReviewReturnReason": choices_for("apps.laboratory.models", "LabReviewDecision", "Reason"),
    "LaboratorySpecimenRejectionReason": choices_for("apps.laboratory.models", "LabSpecimenEvent", "RejectionReason"),
    "LaboratorySpecimenInvalidationReason": choices_for("apps.laboratory.models", "LabSpecimenEvent", "InvalidationReason"),
    "LaboratorySpecimenStatus": choices_for("apps.laboratory.models", "LabSpecimen", "Status"),
    "LaboratorySpecimenEventKind": choices_for("apps.laboratory.models", "LabSpecimenEvent", "Kind"),
    "LaboratorySpecimenReprintReason": choices_for("apps.laboratory.models", "LabSpecimenEvent", "ReprintReason"),
    "LaboratoryOrderPriority": choices_for("apps.laboratory.models", "LabOrder", "Priority"),
    "LaboratoryOrderStatus": choices_for("apps.laboratory.models", "LabOrder", "Status"),
    "LaboratoryOrderSource": choices_for("apps.laboratory.models", "LabOrder", "Source"),
    "LaboratoryOrderItemKind": choices_for("apps.laboratory.models", "LabOrderedTest", "Kind"),
    "LaboratoryOrderCancellationReason": choices_for("apps.laboratory.models", "LabOrder", "CancellationReason"),
    "LaboratoryTestKind": choices_for("apps.laboratory.models", "LabTest", "Kind"),
    "LaboratoryRuleKind": choices_for("apps.laboratory.models", "LabReferenceRule", "Kind"),
    "PatientAccessPurpose": choices_for("apps.patients.models", "PatientDepartmentAccessRequest", "Purpose"),
    "PatientAccessDecisionAction": ("approve", "reject"),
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
