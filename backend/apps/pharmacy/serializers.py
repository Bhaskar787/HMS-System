from decimal import Decimal

from rest_framework import serializers

from .models import InteractionRule, PaediatricDoseRule, PatientAllergy, SubstanceGroup


def quantity(**extra):
    return serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"), **extra)


class WitnessInput(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)


class DispenseLineInput(serializers.Serializer):
    prescription_item_id = serializers.IntegerField()
    item_id = serializers.UUIDField()
    quantity = quantity(help_text="In the stock item's issue unit")
    prescribed_units_each = serializers.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Prescribed quantity covered by one issue unit: 1 for a tablet, 100 for a 100 ml bottle",
    )
    batch_id = serializers.UUIDField(required=False, allow_null=True, help_text="Leave empty for first-expired-first-out")
    dose_amount = serializers.DecimalField(max_digits=10, decimal_places=3, min_value=Decimal("0"), required=False, allow_null=True)
    is_substitution = serializers.BooleanField(default=False)
    substitution_reason = serializers.CharField(max_length=250, required=False, allow_blank=True)
    batch_override_reason = serializers.CharField(max_length=250, required=False, allow_blank=True)
    controlled_mismatch_reason = serializers.CharField(max_length=250, required=False, allow_blank=True)

    def validate(self, data):
        for name in ("quantity", "prescribed_units_each"):
            if data[name] <= 0:
                raise serializers.ValidationError({name: "Enter more than zero."})
        return data


class DispenseCheckInput(serializers.Serializer):
    store_id = serializers.UUIDField()
    lines = DispenseLineInput(many=True, allow_empty=False, max_length=20)


class OverrideInput(serializers.Serializer):
    key = serializers.CharField(max_length=160)
    reason = serializers.CharField(max_length=250)


class DispenseInput(DispenseCheckInput):
    request_id = serializers.UUIDField()
    overrides = OverrideInput(many=True, required=False, default=list)
    witness = WitnessInput(required=False, allow_null=True)


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(max_length=250)


class ReturnInput(ReasonInput):
    request_id = serializers.UUIDField()
    quantity = quantity()
    is_resaleable = serializers.BooleanField()
    dispense_again = serializers.BooleanField(default=False)
    witness = WitnessInput(required=False, allow_null=True)


class WorklistQuery(serializers.Serializer):
    uhid = serializers.CharField(max_length=20, required=False, allow_blank=True)
    state = serializers.ChoiceField(choices=["outstanding", "all"], default="outstanding")
    days = serializers.IntegerField(min_value=1, max_value=365, default=7)


class UhidQuery(serializers.Serializer):
    uhid = serializers.CharField(max_length=20)


class CatalogueQuery(serializers.Serializer):
    store_id = serializers.UUIDField()
    q = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class StoreQuery(serializers.Serializer):
    store_id = serializers.UUIDField(required=False)


class RegisterQuery(serializers.Serializer):
    store_id = serializers.UUIDField()
    item_id = serializers.UUIDField()


class CountInput(serializers.Serializer):
    store_id = serializers.UUIDField()
    item_id = serializers.UUIDField()
    counted_quantity = quantity()
    note = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")
    witness = WitnessInput()


class ControlledAdjustmentInput(ReasonInput):
    store_id = serializers.UUIDField()
    item_id = serializers.UUIDField()
    batch_id = serializers.UUIDField()
    qty_delta = serializers.DecimalField(max_digits=12, decimal_places=2)
    witness = WitnessInput()


class AllergyInput(serializers.ModelSerializer):
    uhid = serializers.CharField(max_length=20)

    class Meta:
        model = PatientAllergy
        fields = ("uhid", "none_known", "substance", "reaction", "severity")

    def validate(self, data):
        data.setdefault("none_known", False)
        if data["none_known"]:
            data.update(substance="", reaction="", severity=PatientAllergy.Severity.UNKNOWN)
        else:
            _require_words(data, "substance")
        return data


def _require_words(data, *names):
    from .safety import normalize
    for name in names:
        if not normalize(data.get(name, "")):
            raise serializers.ValidationError({name: "Enter a name."})


class FactSerializer(serializers.ModelSerializer):
    """Shared read fields of facility-entered facts."""
    created_by = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        fields = ("id", "created_by", "created_at")
        read_only_fields = ("id", "created_at")


class AllergySerializer(FactSerializer):
    class Meta(FactSerializer.Meta):
        model = PatientAllergy
        fields = (*FactSerializer.Meta.fields, "none_known", "substance", "reaction", "severity")


class SubstanceGroupSerializer(FactSerializer):
    class Meta(FactSerializer.Meta):
        model = SubstanceGroup
        fields = (*FactSerializer.Meta.fields, "group_name", "substance")

    def validate(self, data):
        _require_words(data, "group_name", "substance")
        return data


class InteractionRuleSerializer(FactSerializer):
    class Meta(FactSerializer.Meta):
        model = InteractionRule
        fields = (*FactSerializer.Meta.fields, "substance_a", "substance_b", "message", "source")

    def validate(self, data):
        from .safety import normalize
        _require_words(data, "substance_a", "substance_b")
        if normalize(data["substance_a"]) == normalize(data["substance_b"]):
            raise serializers.ValidationError({"substance_b": "Enter two different medicines or groups."})
        return data


class PaediatricDoseRuleSerializer(FactSerializer):
    class Meta(FactSerializer.Meta):
        model = PaediatricDoseRule
        fields = (*FactSerializer.Meta.fields, "substance", "under_age_years", "unit", "per_kg", "max_single_dose",
                  "max_daily_dose", "source")
        extra_kwargs = {
            "under_age_years": {"min_value": 1, "max_value": 18},
            "max_single_dose": {"min_value": 0}, "max_daily_dose": {"min_value": 0},
        }

    def validate(self, data):
        _require_words(data, "substance")
        if data.get("max_single_dose") is None and data.get("max_daily_dose") is None:
            raise serializers.ValidationError({"max_single_dose": "Enter a limit for one dose, for one day, or both."})
        return data
