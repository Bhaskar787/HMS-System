from rest_framework import serializers

from apps.identity.models import PractitionerProfile
from apps.laboratory.models import LabTest
from apps.laboratory.result_serializers import BenchDetailData, BenchItemData, ResultData
from apps.laboratory.serializers import RevisionInput, StrictSerializer

from .models import Antibiotic, CultureFinding, Organism, Susceptibility


class EntryInput(StrictSerializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=160)


class EntryActiveInput(StrictSerializer):
    is_active = serializers.BooleanField()


class OrganismData(serializers.ModelSerializer):
    class Meta:
        model = Organism
        fields = ("id", "code", "name", "is_active")


class AntibioticData(serializers.ModelSerializer):
    class Meta:
        model = Antibiotic
        fields = ("id", "code", "name", "is_active")


class SetupData(serializers.Serializer):
    organisms = OrganismData(many=True)
    antibiotics = AntibioticData(many=True)


class PractitionerData(serializers.ModelSerializer):
    name = serializers.CharField(source="staff.full_name")

    class Meta:
        model = PractitionerProfile
        fields = ("id", "name")


class PeopleData(serializers.Serializer):
    my_practitioner_id = serializers.IntegerField(allow_null=True)
    technologists = PractitionerData(many=True)
    pathologists = PractitionerData(many=True)


class SusceptibilityInput(StrictSerializer):
    antibiotic_id = serializers.UUIDField()
    result = serializers.ChoiceField(choices=Susceptibility.Result.choices)


class IsolateInput(StrictSerializer):
    organism_id = serializers.UUIDField()
    quantity = serializers.CharField(max_length=120, allow_blank=True, default="")
    susceptibilities = SusceptibilityInput(many=True, max_length=60, default=list)


class FindingInput(RevisionInput):
    amendment_reason = serializers.CharField(max_length=500, allow_blank=True, default="")


class CultureInput(FindingInput):
    stage = serializers.ChoiceField(choices=CultureFinding.Stage.choices)
    growth = serializers.ChoiceField(choices=CultureFinding.Growth.choices)
    comment = serializers.CharField(max_length=1000, allow_blank=True, default="")
    isolates = IsolateInput(many=True, max_length=10, default=list)


class BlockInput(StrictSerializer):
    number = serializers.CharField(max_length=40)
    slides = serializers.CharField(max_length=200, allow_blank=True, default="")


class HistologyInput(FindingInput):
    gross = serializers.CharField(max_length=10000)
    microscopy = serializers.CharField(max_length=10000)
    diagnosis = serializers.CharField(max_length=5000)
    reported_by_id = serializers.IntegerField(min_value=1)
    blocks = BlockInput(many=True, min_length=1, max_length=100)


class WorkQuery(StrictSerializer):
    specialty = serializers.ChoiceField(choices=LabTest.Specialty.choices, required=False)
    show = serializers.ChoiceField(choices=[("open", "Waiting for a final result"), ("all", "All")], default="open")


class WorkItemData(BenchItemData):
    test_name = serializers.CharField(source="test_version.name")
    stage = serializers.CharField(allow_null=True)


class WorkDetailData(BenchDetailData):
    test_name = serializers.CharField(source="test_version.name")


class SusceptibilityData(serializers.Serializer):
    antibiotic_id = serializers.UUIDField()
    antibiotic = serializers.CharField()
    result = serializers.CharField()


class IsolateData(serializers.Serializer):
    organism_id = serializers.UUIDField()
    organism = serializers.CharField()
    quantity = serializers.CharField()
    susceptibilities = SusceptibilityData(many=True)


class BlockData(serializers.Serializer):
    number = serializers.CharField()
    slides = serializers.CharField()


class FindingData(serializers.Serializer):
    """Culture and histopathology fields; only those of the given kind are present."""

    kind = serializers.CharField()
    stage = serializers.CharField()
    amendment_reason = serializers.CharField()
    growth = serializers.CharField(required=False)
    comment = serializers.CharField(required=False)
    isolates = IsolateData(many=True, required=False)
    gross = serializers.CharField(required=False)
    microscopy = serializers.CharField(required=False)
    diagnosis = serializers.CharField(required=False)
    reported_by_id = serializers.IntegerField(required=False)
    reported_by = serializers.CharField(required=False)
    blocks = BlockData(many=True, required=False)


class SpecialistReportData(FindingData):
    follow_up = serializers.CharField()


class SpecialistResultData(ResultData):
    entered_by = serializers.SerializerMethodField()
    finding = serializers.SerializerMethodField()

    class Meta(ResultData.Meta):
        fields = (*ResultData.Meta.fields, "follow_up", "entered_by", "finding")

    def get_entered_by(self, row) -> str:
        return row.entered_by.staff_profile.full_name

    def get_finding(self, row) -> FindingData(allow_null=True):
        from .selectors import finding_data, finding_for
        return finding_data(finding_for(row))


class ItemData(serializers.Serializer):
    item = WorkDetailData()
    results = SpecialistResultData(many=True)


class AntibiogramQuery(StrictSerializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    first_isolate_only = serializers.BooleanField(default=False)

    def validate(self, data):
        if data["date_from"] > data["date_to"]:
            raise serializers.ValidationError("The start date must not be after the end date.")
        return data


class AntibioticCountData(serializers.Serializer):
    antibiotic = serializers.CharField()
    tested = serializers.IntegerField()
    S = serializers.IntegerField()
    I = serializers.IntegerField()  # noqa: E741
    R = serializers.IntegerField()


class OrganismCountData(serializers.Serializer):
    organism = serializers.CharField()
    isolates = serializers.IntegerField()
    patients = serializers.IntegerField()
    antibiotics = AntibioticCountData(many=True)


class AntibiogramData(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    first_isolate_only = serializers.BooleanField()
    final_cultures = serializers.IntegerField()
    cultures_with_growth = serializers.IntegerField()
    isolates = serializers.IntegerField()
    patients = serializers.IntegerField()
    denominator = serializers.CharField()
    organisms = OrganismCountData(many=True)
