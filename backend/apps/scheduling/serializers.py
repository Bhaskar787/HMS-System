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

    patient_id = serializers.UUIDField(read_only=True)
    practitioner_id = serializers.IntegerField(read_only=True)
    start_at = serializers.DateTimeField(source="slot.start_at", read_only=True)
    end_at = serializers.DateTimeField(source="slot.end_at", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    practitioner_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True)
    department_name = serializers.CharField(source="slot.department.name", read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "id", "patient_id", "slot", "practitioner_id", "appointment_date",
            "start_at", "end_at", "patient_name", "patient_uhid", "practitioner_name", "department_name",
            "status", "channel", "hold_expires_at",
            "checked_in_at", "cancelled_at", "cancel_reason", "rescheduled_from", "created_at",
        ]
        read_only_fields = fields


class BookSerializer(serializers.Serializer):
    """What the client sends to book."""

    patient_id = serializers.UUIDField()
    slot_id = serializers.IntegerField(min_value=1)
    channel = serializers.ChoiceField(choices=Appointment.Channel.choices, default=Appointment.Channel.COUNTER)


class RescheduleSerializer(serializers.Serializer):
    """The new slot to move the appointment to."""

    slot_id = serializers.IntegerField(min_value=1)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class FreeSlotQuerySerializer(serializers.Serializer):
    """Query string for the free-slot search: ?practitioner_id=1&date=2026-12-13"""

    practitioner_id = serializers.IntegerField(min_value=1)
    date = serializers.DateField()
