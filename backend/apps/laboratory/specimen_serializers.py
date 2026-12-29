from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import LabOrder, LabSpecimen, LabSpecimenAssignment, LabSpecimenEvent
from .serializers import CodeField, RevisionInput, StrictSerializer
from .specimen_models import BARCODE_PATTERN
from .specimen_label import render_label


class CollectionQuery(StrictSerializer):
    order_id = serializers.UUIDField(required=False)


class SpecimenAssignmentInput(StrictSerializer):
    ordered_test_id = serializers.UUIDField()
    requirement_id = serializers.UUIDField()


class CollectInput(RevisionInput):
    confirmed_uhid = serializers.CharField(max_length=20)
    confirmed_patient_name = serializers.CharField(max_length=200)
    specimen_type = CodeField()
    container_type = CodeField()
    assignments = SpecimenAssignmentInput(many=True, min_length=1, max_length=250)


class BarcodeLookupInput(StrictSerializer):
    barcode = serializers.RegexField(BARCODE_PATTERN, min_length=24, max_length=24)
    scope = serializers.ChoiceField(choices=("collection", "receiving"), default="collection")


class ReprintInput(RevisionInput):
    reason = serializers.ChoiceField(choices=LabSpecimenEvent.ReprintReason.choices)


class RequirementSlotData(serializers.Serializer):
    ordered_test_id = serializers.UUIDField()
    requirement_id = serializers.UUIDField()
    test_version_id = serializers.UUIDField()
    test_code = serializers.CharField()
    requirement_code = serializers.CharField()
    specimen_type = serializers.CharField()
    container_type = serializers.CharField()
    sharing_group = serializers.CharField(allow_blank=True)
    required = serializers.BooleanField()
    replaces_assignment_id = serializers.UUIDField(allow_null=True)


class CollectionTaskData(serializers.Serializer):
    id = serializers.UUIDField()
    accession = serializers.CharField()
    status = serializers.ChoiceField(choices=LabOrder.Status.choices)
    revision = serializers.IntegerField()
    patient_name = serializers.CharField(source="patient.name")
    patient_uhid = serializers.CharField(source="patient.uhid")
    requesting_department_id = serializers.IntegerField()
    performing_department_id = serializers.IntegerField()
    requirements = serializers.SerializerMethodField()

    @extend_schema_field(RequirementSlotData(many=True))
    def get_requirements(self, order):
        rows = []
        for item in order.items.all():
            latest = {assignment.requirement_id: assignment for assignment in item.specimen_assignments.all()}
            for requirement in item.test_version.specimen_requirements.all():
                previous = latest.get(requirement.pk)
                if previous is None or (previous.deactivated_by_id and previous.recollection_requested):
                    rows.append({
                        "ordered_test_id": item.pk, "requirement_id": requirement.pk, "test_version_id": item.test_version_id,
                        "test_code": item.test_version.test.code, "requirement_code": requirement.code,
                        "specimen_type": requirement.specimen_type, "container_type": requirement.container_type,
                        "sharing_group": requirement.sharing_group, "required": requirement.required,
                        "replaces_assignment_id": previous.pk if previous else None,
                    })
        return RequirementSlotData(rows, many=True).data


class AssignmentData(serializers.ModelSerializer):
    ordered_test_id = serializers.UUIDField()
    requirement_id = serializers.UUIDField()
    replaces_id = serializers.UUIDField(allow_null=True)
    requirement_code = serializers.CharField(source="requirement.code")
    expected_specimen_type = serializers.CharField(source="requirement.specimen_type")
    expected_container_type = serializers.CharField(source="requirement.container_type")
    deactivated_by_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = LabSpecimenAssignment
        fields = ("id", "ordered_test_id", "requirement_id", "replaces_id", "deactivated_by_id",
                  "requirement_code", "expected_specimen_type", "expected_container_type")


class SpecimenData(serializers.ModelSerializer):
    order_id = serializers.UUIDField()
    accession = serializers.CharField(source="order.accession")
    assignments = AssignmentData(many=True)
    order_revision = serializers.IntegerField(source="order.revision")
    receiving_eligible = serializers.SerializerMethodField()

    @extend_schema_field(serializers.BooleanField)
    def get_receiving_eligible(self, specimen):
        return bool(self.context.get("receiving") and specimen.status == LabSpecimen.Status.COLLECTED
                    and specimen.order.status == LabOrder.Status.IN_PROGRESS)

    class Meta:
        model = LabSpecimen
        fields = ("id", "order_id", "accession", "order_revision", "collection_department", "collector",
                  "collected_at", "specimen_type", "container_type", "barcode", "status", "revision", "assignments", "receiving_eligible")


class SpecimenEventData(serializers.ModelSerializer):
    class Meta:
        model = LabSpecimenEvent
        fields = ("id", "actor", "kind", "reason", "occurred_at", "sequence", "location", "previous_status", "new_status")


class CollectionData(serializers.Serializer):
    specimen = SpecimenData()
    event = SpecimenEventData()


class LabelCommandData(serializers.Serializer):
    specimen_revision = serializers.IntegerField(source="specimen.revision")
    event = SpecimenEventData()
    facility = serializers.CharField(source="specimen.order.facility.code")
    accession = serializers.CharField(source="specimen.order.accession")
    barcode = serializers.CharField(source="specimen.barcode")
    specimen_type = serializers.CharField(source="specimen.specimen_type")
    collected_at = serializers.DateTimeField(source="specimen.collected_at")
    synthetic = serializers.BooleanField(default=True)
    symbology = serializers.CharField(default="code39")
    svg = serializers.SerializerMethodField()

    @extend_schema_field(serializers.CharField)
    def get_svg(self, data):
        return render_label(data["specimen"])


class ReceivingQuery(StrictSerializer):
    status = serializers.ChoiceField(choices=LabSpecimen.Status.choices, required=False)


class SpecimenRejectInput(RevisionInput):
    reason = serializers.ChoiceField(choices=LabSpecimenEvent.RejectionReason.choices)


class SpecimenInvalidateInput(RevisionInput):
    reason = serializers.ChoiceField(choices=LabSpecimenEvent.InvalidationReason.choices)
