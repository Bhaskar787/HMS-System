from rest_framework import serializers

from .models import Dhis2FacilityConfig, HmisExport, HmisIndicatorMapping


class Dhis2FacilityConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = Dhis2FacilityConfig
        fields = ("id", "org_unit_code", "org_unit_name", "data_set_code", "is_active", "updated_at")
        read_only_fields = ("id", "updated_at")


class HmisIndicatorMappingSerializer(serializers.ModelSerializer):
    class Meta:
        model = HmisIndicatorMapping
        fields = (
            "id",
            "indicator_key",
            "data_element_code",
            "category_option_combo",
            "display_name",
            "is_active",
            "updated_at",
        )
        read_only_fields = ("id", "updated_at")


class HmisIndicatorMappingUpdateSerializer(serializers.Serializer):
    data_element_code = serializers.CharField(max_length=64)
    category_option_combo = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    display_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(required=False, default=True)


class HmisExportCreateSerializer(serializers.Serializer):
    period = serializers.CharField(max_length=20)
    period_start = serializers.DateField()
    period_end = serializers.DateField()


class HmisExportSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = HmisExport
        fields = (
            "id",
            "export_number",
            "fiscal_year",
            "period",
            "period_start",
            "period_end",
            "org_unit_code",
            "data_set_code",
            "counts_json",
            "payload_json",
            "created_at",
            "recorded_by_name",
        )

    def get_recorded_by_name(self, obj) -> str:
        if obj.created_by_id is None:
            return ""
        profile = getattr(obj.created_by, "staff_profile", None)
        return profile.full_name if profile else obj.created_by.username


class CensusReportSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    opd_visits = serializers.IntegerField()
    er_visits = serializers.IntegerField()
    er_currently_open = serializers.IntegerField()
    ipd_admissions = serializers.IntegerField()
    ipd_discharges = serializers.IntegerField()
    ipd_discharges_by_kind = serializers.DictField(child=serializers.IntegerField())
    ipd_deaths = serializers.IntegerField()
    ipd_current_admitted = serializers.IntegerField()
    beds_occupied = serializers.IntegerField()
    beds_total_active = serializers.IntegerField()
    ot_operations = serializers.IntegerField()
    ot_completed = serializers.IntegerField()
    icu_units_active = serializers.IntegerField()
    icu_current_patients = serializers.IntegerField()


class CollectionsReportSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    by_method = serializers.ListField(child=serializers.DictField())
    totals = serializers.DictField()
    shift_summary = serializers.DictField()
    shifts = serializers.ListField(child=serializers.DictField())
    refunds = serializers.ListField(child=serializers.DictField())
    deposits = serializers.ListField(child=serializers.DictField())


class UnbilledReportSerializer(serializers.Serializer):
    older_than_hours = serializers.IntegerField()
    summary = serializers.DictField()
    items = serializers.ListField(child=serializers.DictField())


class DiagnosticsReportSerializer(serializers.Serializer):
    summary = serializers.DictField()
    pending_lab = serializers.ListField(child=serializers.DictField())
    critical_notifications = serializers.ListField(child=serializers.DictField())
    microbiology_backlog = serializers.ListField(child=serializers.DictField())


class StockAlertsReportSerializer(serializers.Serializer):
    summary = serializers.DictField()
    expiry_buckets = serializers.DictField()
    reorder_alerts = serializers.ListField(child=serializers.DictField())


class HmisConfigEnvelopeSerializer(serializers.Serializer):
    configured = serializers.BooleanField()
    config = Dhis2FacilityConfigSerializer(allow_null=True)
    available_metrics = serializers.ListField(child=serializers.DictField())


class CustomReportRunInputSerializer(serializers.Serializer):
    data_source = serializers.CharField(max_length=30)
    columns = serializers.ListField(child=serializers.CharField(max_length=64), required=False, default=list)
    filters = serializers.DictField(required=False, default=dict)
    sort_by = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    sort_dir = serializers.ChoiceField(choices=["asc", "desc"], required=False, default="asc")


class CustomReportResultSerializer(serializers.Serializer):
    data_source = serializers.CharField()
    label = serializers.CharField()
    columns = serializers.ListField(child=serializers.DictField())
    rows = serializers.ListField(child=serializers.DictField())
    total_rows = serializers.IntegerField()


class SavedReportTemplateSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(max_length=120)
    data_source = serializers.CharField(max_length=30)
    columns = serializers.ListField(child=serializers.CharField(max_length=64), source="columns_json", required=False, default=list)
    filters = serializers.DictField(source="filters_json", required=False, default=dict)
    sort_by = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    sort_dir = serializers.ChoiceField(choices=["asc", "desc"], required=False, default="asc")
    is_shared = serializers.BooleanField(required=False, default=True)
    created_at = serializers.DateTimeField(read_only=True)


class ReportDigestScheduleSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(max_length=120)
    template_id = serializers.UUIDField(required=False, allow_null=True)
    report_key = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    frequency = serializers.ChoiceField(
        choices=[("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly")], default="daily"
    )
    send_hour_nepal = serializers.IntegerField(min_value=0, max_value=23, default=7)
    recipients = serializers.ListField(child=serializers.EmailField(), source="recipients_json")
    is_active = serializers.BooleanField(required=False, default=True)
    last_sent_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class ReportDigestRunSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    schedule_id = serializers.UUIDField(read_only=True)
    schedule_name = serializers.CharField(source="schedule.name", read_only=True)
    status = serializers.CharField(read_only=True)
    recipient_count = serializers.IntegerField(read_only=True)
    subject = serializers.CharField(read_only=True)
    body_preview = serializers.CharField(read_only=True)
    error_message = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
