from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    DoseLog,
    ImagingAddendum,
    ImagingOrder,
    ImagingProcedure,
    ImagingReport,
    ImagingReportVersion,
    Modality,
    PacsConfig,
    PacsStudyLink,
    ReportTemplate,
)
from .selectors import build_pacs_viewer_url


class ModalitySerializer(serializers.ModelSerializer):
    department_id = serializers.IntegerField(allow_null=True, required=False)

    class Meta:
        model = Modality
        fields = ("id", "code", "name", "modality_type", "ae_title", "room", "department_id", "is_active")


class ModalityInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=24)
    name = serializers.CharField(max_length=160)
    modality_type = serializers.ChoiceField(choices=Modality.Type.choices, default=Modality.Type.XRAY)
    ae_title = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    room = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    department_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    is_active = serializers.BooleanField(required=False, default=True)


class ReportTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReportTemplate
        fields = ("id", "code", "name", "modality_type", "sections", "body_template", "is_active")


class ReportTemplateInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=160)
    modality_type = serializers.ChoiceField(choices=Modality.Type.choices, required=False, allow_blank=True, default="")
    sections = serializers.ListField(child=serializers.CharField(max_length=80), required=False, default=list)
    body_template = serializers.CharField(required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(required=False, default=True)


class ImagingProcedureSerializer(serializers.ModelSerializer):
    modality_code = serializers.CharField(source="modality.code", read_only=True)
    modality_name = serializers.CharField(source="modality.name", read_only=True)
    modality_type = serializers.CharField(source="modality.modality_type", read_only=True)
    service_code = serializers.SerializerMethodField()

    class Meta:
        model = ImagingProcedure
        fields = (
            "id",
            "code",
            "name",
            "modality_id",
            "modality_code",
            "modality_name",
            "modality_type",
            "requires_contrast",
            "prep_notes",
            "default_template_id",
            "service_code",
            "is_active",
        )

    @extend_schema_field(serializers.CharField())
    def get_service_code(self, obj) -> str:
        return f"RAD-{obj.code}"


class ImagingProcedureInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=200)
    modality_id = serializers.UUIDField()
    requires_contrast = serializers.BooleanField(required=False, default=False)
    prep_notes = serializers.CharField(required=False, allow_blank=True, default="")
    default_template_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    is_active = serializers.BooleanField(required=False, default=True)


class DoseLogSerializer(serializers.ModelSerializer):
    modality_code = serializers.CharField(source="modality.code", read_only=True)
    recorded_by_username = serializers.CharField(source="recorded_by.username", read_only=True)

    class Meta:
        model = DoseLog
        fields = (
            "id",
            "modality_code",
            "kvp",
            "mas",
            "ctdi_vol",
            "dlp",
            "dap",
            "notes",
            "recorded_by_username",
            "recorded_at",
        )


class DoseLogInputSerializer(serializers.Serializer):
    kvp = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True)
    mas = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True)
    ctdi_vol = serializers.DecimalField(max_digits=10, decimal_places=3, required=False, allow_null=True)
    dlp = serializers.DecimalField(max_digits=10, decimal_places=3, required=False, allow_null=True)
    dap = serializers.DecimalField(max_digits=10, decimal_places=3, required=False, allow_null=True)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ImagingReportVersionSerializer(serializers.ModelSerializer):
    created_by_username = serializers.SerializerMethodField()

    class Meta:
        model = ImagingReportVersion
        fields = (
            "id",
            "version_number",
            "template_id",
            "findings",
            "impression",
            "structured_data",
            "is_critical_finding",
            "critical_communicated_to",
            "created_by_username",
            "created_at",
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_created_by_username(self, obj) -> str | None:
        return obj.created_by.username if obj.created_by_id else None


class ImagingAddendumSerializer(serializers.ModelSerializer):
    signed_by_username = serializers.CharField(source="signed_by.username", read_only=True)

    class Meta:
        model = ImagingAddendum
        fields = ("id", "addendum_number", "reason", "text", "signed_by_username", "signed_at")


class ImagingReportSerializer(serializers.ModelSerializer):
    drafted_by_username = serializers.SerializerMethodField()
    authorised_by_username = serializers.SerializerMethodField()
    versions = ImagingReportVersionSerializer(many=True, read_only=True)
    addenda = ImagingAddendumSerializer(many=True, read_only=True)

    class Meta:
        model = ImagingReport
        fields = (
            "id",
            "status",
            "current_version",
            "drafted_by_username",
            "authorised_by_username",
            "authorised_at",
            "versions",
            "addenda",
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_drafted_by_username(self, obj) -> str | None:
        return obj.drafted_by.username if obj.drafted_by_id else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_authorised_by_username(self, obj) -> str | None:
        return obj.authorised_by.username if obj.authorised_by_id else None


class PacsStudyLinkSerializer(serializers.ModelSerializer):
    viewer_url = serializers.SerializerMethodField()

    class Meta:
        model = PacsStudyLink
        fields = ("id", "order_id", "study_instance_uid", "series_count", "instance_count", "notes", "viewer_url", "created_at")

    @extend_schema_field(serializers.CharField())
    def get_viewer_url(self, obj) -> str:
        return build_pacs_viewer_url(obj.facility, obj.study_instance_uid, obj.order.accession_number)


class ImagingOrderSerializer(serializers.ModelSerializer):
    patient_id = serializers.UUIDField(read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    procedure_code = serializers.CharField(source="procedure.code", read_only=True)
    procedure_name = serializers.CharField(source="procedure.name", read_only=True)
    requires_contrast = serializers.BooleanField(source="procedure.requires_contrast", read_only=True)
    modality_code = serializers.CharField(source="modality.code", read_only=True)
    modality_type = serializers.CharField(source="modality.modality_type", read_only=True)
    ordering_practitioner_name = serializers.SerializerMethodField()
    report = ImagingReportSerializer(read_only=True)
    dose_logs = DoseLogSerializer(many=True, read_only=True)
    pacs_links = PacsStudyLinkSerializer(many=True, read_only=True)

    class Meta:
        model = ImagingOrder
        fields = (
            "id",
            "accession_number",
            "patient_id",
            "patient_uhid",
            "patient_name",
            "encounter_id",
            "admission_id",
            "department_id",
            "procedure_id",
            "procedure_code",
            "procedure_name",
            "requires_contrast",
            "modality_id",
            "modality_code",
            "modality_type",
            "ordering_practitioner_name",
            "priority",
            "clinical_indication",
            "pregnancy_status",
            "contrast_allergy_screen",
            "contrast_notes",
            "status",
            "scheduled_at",
            "started_at",
            "completed_at",
            "cancelled_at",
            "cancel_reason",
            "created_at",
            "report",
            "dose_logs",
            "pacs_links",
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_ordering_practitioner_name(self, obj) -> str | None:
        return obj.ordering_practitioner.staff.full_name if obj.ordering_practitioner_id else None


class PlaceOrderInputSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    procedure_id = serializers.UUIDField()
    encounter_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    admission_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    department_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    ordering_practitioner_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    priority = serializers.ChoiceField(choices=ImagingOrder.Priority.choices, default=ImagingOrder.Priority.ROUTINE)
    clinical_indication = serializers.CharField()
    pregnancy_status = serializers.ChoiceField(
        choices=ImagingOrder.PregnancyStatus.choices, default=ImagingOrder.PregnancyStatus.UNKNOWN
    )
    contrast_allergy_screen = serializers.ChoiceField(
        choices=ImagingOrder.ContrastScreen.choices, default=ImagingOrder.ContrastScreen.NOT_REQUIRED
    )
    contrast_notes = serializers.CharField(required=False, allow_blank=True, default="")
    scheduled_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class ScheduleOrderInputSerializer(serializers.Serializer):
    scheduled_at = serializers.DateTimeField()
    modality_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class CancelOrderInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class MppsInputSerializer(serializers.Serializer):
    mpps_status = serializers.ChoiceField(choices=(("IN PROGRESS", "In progress"), ("COMPLETED", "Completed"), ("DISCONTINUED", "Discontinued")))
    study_instance_uid = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    dose = DoseLogInputSerializer(required=False, allow_null=True, default=None)


class ReportDraftInputSerializer(serializers.Serializer):
    template_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    findings = serializers.CharField()
    impression = serializers.CharField()
    structured_data = serializers.JSONField(required=False, default=dict)
    is_critical_finding = serializers.BooleanField(required=False, default=False)
    critical_communicated_to = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class RadiologyAddendumInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)
    text = serializers.CharField()


class MwlItemSerializer(serializers.Serializer):
    order_id = serializers.UUIDField()
    AccessionNumber = serializers.CharField()
    PatientID = serializers.CharField()
    PatientName = serializers.CharField()
    PatientSex = serializers.CharField()
    PatientBirthDate = serializers.CharField()
    Modality = serializers.CharField()
    ScheduledStationAETitle = serializers.CharField()
    ScheduledProcedureStepStartDateTime = serializers.CharField()
    ScheduledProcedureStepDescription = serializers.CharField()
    RequestedProcedureID = serializers.CharField()
    Priority = serializers.CharField()
    OrderStatus = serializers.CharField()


class PacsConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = PacsConfig
        fields = ("viewer_url_template", "ae_title", "dicomweb_base_url", "is_active")


class PacsStudyLinkInputSerializer(serializers.Serializer):
    order_id = serializers.UUIDField()
    study_instance_uid = serializers.CharField(max_length=128)
    series_count = serializers.IntegerField(min_value=0, required=False, default=0)
    instance_count = serializers.IntegerField(min_value=0, required=False, default=0)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
