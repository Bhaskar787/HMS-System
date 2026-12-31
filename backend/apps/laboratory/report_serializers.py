from rest_framework import serializers

from apps.microbiology.serializers import SpecialistReportData

from .models import LabReportArtifact
from .publication_serializers import ReportLifecycleData
from .serializers import StrictSerializer

ARTIFACT_STATES = LabReportArtifact.Status.choices


class ReportQuery(StrictSerializer):
    accession = serializers.CharField(max_length=40, required=False)
    report_number = serializers.CharField(max_length=40, required=False)
    performing_department_id = serializers.IntegerField(min_value=1, required=False)
    prepared_from = serializers.DateField(required=False)
    prepared_through = serializers.DateField(required=False)
    ready = serializers.BooleanField(required=False)
    artifact_status = serializers.ChoiceField(choices=ARTIFACT_STATES, required=False)

    def validate(self, data):
        if {"prepared_from", "prepared_through"} <= data.keys() and data["prepared_from"] > data["prepared_through"]:
            raise serializers.ValidationError("Select a valid preparation date interval.")
        return data


class ReportReadinessData(serializers.Serializer):
    expected_order_revision = serializers.IntegerField()
    can_prepare = serializers.BooleanField()
    blockers = serializers.ListField(child=serializers.ChoiceField(choices=(
        "order_not_in_progress", "missing_eligible_results", "already_prepared",
    )))


class ReportPrepareInput(StrictSerializer):
    expected_order_revision = serializers.IntegerField(min_value=1)


class ReportGenerateInput(StrictSerializer):
    expected_version = serializers.IntegerField(min_value=1)
    expected_attempt = serializers.IntegerField(min_value=0)


class ReportIdentityData(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    accession = serializers.CharField(source="order.accession")
    performing_department_id = serializers.IntegerField(source="order.performing_department_id")
    latest_version = serializers.IntegerField()
    prepared_at = serializers.DateTimeField()
    ready = serializers.BooleanField()
    artifact_status = serializers.ChoiceField(choices=ARTIFACT_STATES)


class ReportArtifactData(serializers.Serializer):
    id = serializers.UUIDField()
    attempt = serializers.IntegerField()
    status = serializers.ChoiceField(choices=ARTIFACT_STATES)
    requested_by_id = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField(allow_null=True)
    size = serializers.IntegerField(allow_null=True)
    failure_code = serializers.CharField(allow_blank=True)
    lease_until = serializers.DateTimeField()


class ReportVersionData(serializers.Serializer):
    id = serializers.UUIDField()
    report_id = serializers.UUIDField()
    number = serializers.IntegerField()
    template = serializers.CharField()
    sealed_at = serializers.DateTimeField()
    eligible = serializers.BooleanField()
    invalidated_by_id = serializers.UUIDField(allow_null=True)
    artifact = ReportArtifactData(allow_null=True)
    available_actions = serializers.ListField(child=serializers.ChoiceField(choices=("generate", "download")))
    blocking_reasons = serializers.ListField(child=serializers.ChoiceField(choices=(
        "version_invalidated", "version_ineligible", "artifact_pending", "artifact_failed", "artifact_missing",
    )))


class ReportHeaderData(serializers.Serializer):
    facility = serializers.CharField()
    facility_code = serializers.CharField()
    patient = serializers.CharField()
    uhid = serializers.CharField()
    department = serializers.CharField()
    accession = serializers.CharField()
    report = serializers.CharField()
    version = serializers.IntegerField()
    ordered_by = serializers.CharField()
    prepared_at = serializers.DateTimeField()
    template = serializers.CharField()


class ReportPinnedReferenceData(serializers.Serializer):
    id = serializers.UUIDField()
    label = serializers.CharField()
    lower = serializers.CharField(allow_null=True)
    upper = serializers.CharField(allow_null=True)
    lower_inclusive = serializers.BooleanField()
    upper_inclusive = serializers.BooleanField()
    codes = serializers.ListField(child=serializers.CharField())


class ReportObservationData(serializers.Serializer):
    id = serializers.UUIDField()
    parameter_id = serializers.UUIDField()
    parameter = serializers.CharField()
    type = serializers.ChoiceField(choices=("decimal", "coded", "text"))
    value = serializers.CharField()
    unit = serializers.CharField()
    unit_id = serializers.UUIDField(allow_null=True)
    assignment_ids = serializers.ListField(child=serializers.UUIDField())
    reference = ReportPinnedReferenceData(allow_null=True)
    recorded_by = serializers.CharField()
    critical_id = serializers.UUIDField(allow_null=True)
    critical_status = serializers.CharField(allow_null=True)
    flag = serializers.CharField()


class ReportSpecimenData(serializers.Serializer):
    assignment_id = serializers.UUIDField()
    specimen_id = serializers.UUIDField()
    requirement_id = serializers.UUIDField()
    type = serializers.CharField()
    collected = serializers.DateTimeField()
    received = serializers.DateTimeField(allow_null=True)


class ReportResultData(serializers.Serializer):
    test = serializers.CharField()
    category = serializers.CharField()
    panel = serializers.CharField(allow_null=True)
    catalogue_version_id = serializers.UUIDField()
    catalogue_version = serializers.IntegerField()
    result_set_id = serializers.UUIDField()
    verification_id = serializers.UUIDField()
    authorization_id = serializers.UUIDField()
    result_number = serializers.IntegerField()
    sealed_revision = serializers.IntegerField()
    entered_by = serializers.CharField()
    submitted_at = serializers.DateTimeField()
    verified_by = serializers.CharField()
    verified_at = serializers.DateTimeField()
    authorized_by = serializers.CharField()
    authorized_at = serializers.DateTimeField()
    samples = ReportSpecimenData(many=True)
    observations = ReportObservationData(many=True)
    specialist = SpecialistReportData(required=False, help_text="Culture and histopathology tests only.")


class ReportCurrentCriticalData(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.CharField()


class ReportDetailData(ReportVersionData):
    lifecycle = ReportLifecycleData()
    snapshot = ReportHeaderData(allow_null=True)
    results = ReportResultData(many=True)
    unresolved_critical = ReportCurrentCriticalData(many=True)
