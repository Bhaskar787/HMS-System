from rest_framework import serializers

from .models import LabReportPublication
from .publication_selectors import BLOCKERS
from .serializers import StrictSerializer

Reason = LabReportPublication.Reason
STATES = ("prepared", "amendment_registered", "issued", "withdrawn", "invalidated", "superseded")
ACTIONS = ("issue", "disclose", "amend", "withdraw")
WITHDRAW_REASONS = (Reason.SAFETY, Reason.IDENTITY)


class PublicationVersionInput(StrictSerializer):
    expected_version = serializers.IntegerField(min_value=1)
    expected_sequence = serializers.IntegerField(min_value=0)


class ReportIssueInput(PublicationVersionInput):
    reason = serializers.ChoiceField(choices=(Reason.ISSUE,))


class ReportDiscloseInput(PublicationVersionInput):
    reason = serializers.ChoiceField(choices=(Reason.DISCLOSE,))


class ReportAmendInput(PublicationVersionInput):
    version_id = serializers.UUIDField()
    reason = serializers.ChoiceField(choices=(Reason.CORRECTION,))


class ReportWithdrawalPreviewInput(PublicationVersionInput):
    reason = serializers.ChoiceField(choices=WITHDRAW_REASONS)


class ReportWithdrawalInput(ReportWithdrawalPreviewInput):
    confirmation = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)
    confirmed = serializers.BooleanField()

    def validate_confirmed(self, value):
        if value is not True:
            raise serializers.ValidationError("Explicit withdrawal confirmation is required.")
        return value


class ReportWithdrawalPreviewData(ReportWithdrawalPreviewInput):
    confirmation = serializers.CharField(max_length=128)


class ReportPublicationData(serializers.ModelSerializer):
    report_id = serializers.UUIDField()
    version_id = serializers.UUIDField()
    previous_version_id = serializers.UUIDField(allow_null=True)
    artifact_id = serializers.UUIDField(allow_null=True)
    specimen_event_id = serializers.UUIDField(allow_null=True)
    actor_id = serializers.IntegerField()

    class Meta:
        model = LabReportPublication
        fields = ("id", "report_id", "version_id", "previous_version_id", "artifact_id", "specimen_event_id",
                  "actor_id", "sequence", "action", "reason", "created_at")


class ReportLifecycleData(serializers.Serializer):
    state = serializers.ChoiceField(choices=STATES)
    sequence = serializers.IntegerField()
    last_issued_version_id = serializers.UUIDField(allow_null=True)
    disclosure_authorized = serializers.BooleanField()
    available_actions = serializers.ListField(child=serializers.ChoiceField(choices=ACTIONS))
    blocking_reasons = serializers.ListField(child=serializers.ChoiceField(choices=BLOCKERS))
