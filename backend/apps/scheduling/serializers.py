from rest_framework import serializers

from apps.core.models import Department
from apps.identity.models import PractitionerProfile

from .models import Appointment, Slot


class PractitionerChoiceSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="staff.full_name")
    designation = serializers.CharField(source="staff.designation")
    department_id = serializers.IntegerField(source="staff.department_id", allow_null=True)
    department_name = serializers.CharField(source="staff.department.name", allow_null=True)

    class Meta:
        model = PractitionerProfile
        fields = ("id", "name", "designation", "specialty", "department_id", "department_name")


class SchedulingDepartmentSerializer(serializers.ModelSerializer):
    practitioner_count = serializers.IntegerField()

    class Meta:
        model = Department
        fields = ("id", "code", "name", "practitioner_count")


class HistoricalPractitionerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    department_id = serializers.IntegerField()


class AppointmentFilterOptionsSerializer(serializers.Serializer):
    departments = SchedulingDepartmentSerializer(many=True)
    practitioners = HistoricalPractitionerSerializer(many=True)


class SlotSerializer(serializers.ModelSerializer):
    """One free slot, shown to the receptionist or patient."""

    practitioner_id = serializers.IntegerField(read_only=True)
    department_id = serializers.IntegerField(read_only=True)
    practitioner_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)

    class Meta:
        model = Slot
        fields = ["id", "practitioner_id", "practitioner_name", "department_id", "department_name", "start_at", "end_at"]


class AppointmentSerializer(serializers.ModelSerializer):
    """An appointment as the API returns it."""

    can_check_in = serializers.SerializerMethodField()
    can_treat = serializers.SerializerMethodField()
    can_mark_no_show = serializers.SerializerMethodField()
    patient_id = serializers.UUIDField(read_only=True)
    practitioner_id = serializers.IntegerField(read_only=True)
    start_at = serializers.DateTimeField(source="slot.start_at", read_only=True)
    end_at = serializers.DateTimeField(source="slot.end_at", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    practitioner_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True)
    department_name = serializers.CharField(source="slot.department.name", read_only=True)

    def get_can_check_in(self, obj) -> bool:
        from .services import check_in_window_open
        return check_in_window_open(obj)

    def get_can_treat(self, obj) -> bool:
        view = self.context.get("view")
        return bool(view and view.can_treat_appointment(obj))

    def get_can_mark_no_show(self, obj) -> bool:
        from .services import can_mark_no_show
        return can_mark_no_show(obj)

    class Meta:
        model = Appointment
        fields = [
            "id", "patient_id", "slot", "practitioner_id", "appointment_date", "can_treat", "can_check_in",
            "start_at", "end_at", "session_ends_at", "can_mark_no_show", "patient_name", "patient_uhid", "practitioner_name", "department_name",
            "status", "channel", "hold_expires_at",
            "checked_in_at", "cancelled_at", "cancel_reason", "rescheduled_from", "created_at",
        ]
        read_only_fields = fields


class BookSerializer(serializers.Serializer):
    """What the client sends to book."""

    patient_id = serializers.UUIDField()
    slot_id = serializers.IntegerField(min_value=1)
    channel = serializers.ChoiceField(choices=(Appointment.Channel.COUNTER, Appointment.Channel.PHONE,
        Appointment.Channel.WALK_IN), default=Appointment.Channel.COUNTER)


class RescheduleSerializer(serializers.Serializer):
    """The new slot to move the appointment to."""

    slot_id = serializers.IntegerField(min_value=1)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class FreeSlotQuerySerializer(serializers.Serializer):
    """Query string for the free-slot search: ?practitioner_id=1&date=2026-12-13"""

    practitioner_id = serializers.IntegerField(min_value=1)
    date = serializers.DateField()


class AppointmentFilterSerializer(serializers.Serializer):
    order = serializers.ChoiceField(choices=["newest", "time"], default="newest", required=False)
    hide_cancelled = serializers.BooleanField(
        default=False, required=False,
        help_text="Leave out cancelled, expired and rescheduled visits. Ignored when a status is chosen.")
    date = serializers.DateField(required=False)
    practitioner_id = serializers.IntegerField(min_value=1, required=False)
    department_code = serializers.CharField(required=False, allow_blank=True, max_length=20)
    status = serializers.ChoiceField(choices=Appointment.Status.choices, required=False)
    patient_q = serializers.CharField(required=False, allow_blank=True, max_length=200)


class FreeSlotRangeQuerySerializer(serializers.Serializer):
    practitioner_id = serializers.IntegerField(min_value=1)
    date_from = serializers.DateField()
    days = serializers.IntegerField(min_value=1, max_value=31, default=14)
