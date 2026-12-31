import re

from rest_framework import serializers

from .models import CODE_PATTERN, LabParameter, LabReferenceRule, LabTest

RETIREMENT_REASONS = ("superseded", "configured_in_error", "service_discontinued")


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if hasattr(data, "keys") and set(data) - set(self.fields):
            raise serializers.ValidationError({"non_field_errors": ["Unsupported field in request."]})
        return super().to_internal_value(data)


class CodeField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=32, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not value.isascii() or not re.fullmatch(CODE_PATTERN, value.upper()):
            raise serializers.ValidationError("Use letters, digits, underscores or hyphens.")
        return value.upper()


class RevisionInput(StrictSerializer):
    expected_revision = serializers.IntegerField(min_value=1)


class CategoryInput(StrictSerializer):
    code = CodeField()
    name = serializers.CharField(max_length=120)


class UnitInput(StrictSerializer):
    code = CodeField()
    symbol = serializers.CharField(max_length=40)
    standard_code = serializers.CharField(max_length=64, allow_blank=True, default="")


class CategoryEditInput(RevisionInput):
    name = serializers.CharField(max_length=120)


class UnitEditInput(RevisionInput):
    symbol = serializers.CharField(max_length=40)
    standard_code = serializers.CharField(max_length=64, allow_blank=True, default="")


class CategoryData(CategoryInput):
    id = serializers.UUIDField(read_only=True)
    revision = serializers.IntegerField(read_only=True)


class UnitData(UnitInput):
    id = serializers.UUIDField(read_only=True)
    revision = serializers.IntegerField(read_only=True)


class PanelMemberData(StrictSerializer):
    member_version_id = serializers.UUIDField()
    position = serializers.IntegerField(min_value=0, max_value=10000)
    required = serializers.BooleanField(default=True)


class ParameterData(StrictSerializer):
    code = CodeField()
    name = serializers.CharField(max_length=120)
    position = serializers.IntegerField(min_value=0, max_value=10000)
    required = serializers.BooleanField(default=True)
    value_type = serializers.ChoiceField(choices=LabParameter.ValueType.choices)
    unit_id = serializers.UUIDField(allow_null=True, default=None)
    precision = serializers.IntegerField(min_value=0, max_value=8, allow_null=True, default=None)
    allowed_values = serializers.ListField(child=CodeField(), max_length=100, default=list)


class SpecimenRequirementData(StrictSerializer):
    code = CodeField()
    specimen_type = CodeField()
    container_type = CodeField()
    sharing_group = CodeField(allow_blank=True, default="")
    method = CodeField(allow_blank=True, default="")
    instructions = serializers.CharField(max_length=1000, allow_blank=True, default="")
    required = serializers.BooleanField(default=True)


class ReferenceInput(StrictSerializer):
    parameter_code = CodeField()
    specimen_code = CodeField()
    unit_id = serializers.UUIDField(default=None, allow_null=True)
    kind = serializers.ChoiceField(choices=LabReferenceRule.Kind.choices)
    method = CodeField(allow_blank=True, default="")
    effective_from = serializers.DateField()
    effective_until = serializers.DateField(default=None, allow_null=True)
    lower = serializers.DecimalField(max_digits=20, decimal_places=8, default=None, allow_null=True)
    upper = serializers.DecimalField(max_digits=20, decimal_places=8, default=None, allow_null=True)
    lower_inclusive = serializers.BooleanField(default=True)
    upper_inclusive = serializers.BooleanField(default=True)
    coded_values = serializers.ListField(child=CodeField(), max_length=100, default=list)
    provenance = serializers.CharField(max_length=250)


class ReferenceData(ReferenceInput):
    parameter_code = serializers.CharField(source="parameter.code")
    specimen_code = serializers.CharField(source="specimen.code")
    approved_at = serializers.DateTimeField(allow_null=True)
    approved_by_id = serializers.IntegerField(allow_null=True)


class DefinitionInput(StrictSerializer):
    """A complete draft snapshot, always replaced as a unit when edited."""
    name = serializers.CharField(max_length=160)
    category_id = serializers.UUIDField()
    department_id = serializers.IntegerField(min_value=1)
    method = CodeField(allow_blank=True, default="")
    instructions = serializers.CharField(max_length=1000, allow_blank=True, default="")
    members = PanelMemberData(many=True, max_length=100, default=list)
    parameters = ParameterData(many=True, max_length=100, default=list)
    specimen_requirements = SpecimenRequirementData(many=True, max_length=30, default=list)
    reference_rules = ReferenceInput(many=True, max_length=200, default=list)


class DraftEditInput(DefinitionInput, RevisionInput):
    pass


class TestInput(StrictSerializer):
    code = CodeField()
    kind = serializers.ChoiceField(choices=LabTest.Kind.choices)
    specialty = serializers.ChoiceField(choices=LabTest.Specialty.choices, allow_blank=True, default="")
    draft = DefinitionInput()


class PublicationInput(RevisionInput):
    effective_from = serializers.DateField()
    effective_until = serializers.DateField(allow_null=True, default=None)


class RetirementInput(RevisionInput):
    effective_until = serializers.DateField()
    reason = serializers.ChoiceField(choices=RETIREMENT_REASONS)


class VersionSummary(serializers.Serializer):
    id = serializers.UUIDField()
    test_id = serializers.UUIDField()
    code = serializers.CharField(source="test.code")
    kind = serializers.ChoiceField(source="test.kind", choices=LabTest.Kind.choices)
    specialty = serializers.CharField(source="test.specialty")
    name = serializers.CharField()
    number = serializers.IntegerField()
    revision = serializers.IntegerField()
    category_id = serializers.UUIDField()
    department_id = serializers.IntegerField()
    effective_from = serializers.DateField(allow_null=True)
    effective_until = serializers.DateField(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)
    published_by_id = serializers.IntegerField(allow_null=True)
    retired_at = serializers.DateTimeField(allow_null=True)
    retired_by_id = serializers.IntegerField(allow_null=True)
    retirement_reason = serializers.CharField(allow_blank=True)


class PublishedParameterData(ParameterData):
    id = serializers.UUIDField(read_only=True)


class VersionData(VersionSummary):
    method = serializers.CharField(allow_blank=True)
    instructions = serializers.CharField(allow_blank=True)
    members = PanelMemberData(many=True)
    parameters = PublishedParameterData(many=True)
    specimen_requirements = SpecimenRequirementData(many=True)
    reference_rules = ReferenceData(many=True)


class CatalogueQuery(StrictSerializer):
    code = CodeField(required=False)
    category_id = serializers.UUIDField(required=False)
    scope = serializers.ChoiceField(choices=("current", "history", "drafts"), default="current")


class ReadinessData(serializers.Serializer):
    state = serializers.ChoiceField(choices=("module_disabled", "configuration_available", "catalogue_approved"))
    operationally_approved = serializers.BooleanField()
    clinical_operations_available = serializers.BooleanField()


class CatalogueErrorData(serializers.Serializer):
    detail = serializers.CharField()
