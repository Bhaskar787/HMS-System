from rest_framework import serializers

from .models import Appointment, Slot


class SlotSerializer(serializers.ModelSerializer):
    """One free slot, shown to the receptionist or patient."""

    practitioner_id = serializers.IntegerField(read_only=True)
    department_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Slot
        fields = ["id", "practitioner_id", "department_id", "start_at", "end_at"]


class AppointmentSerializer(serializers.ModelSerializer):
    """An appointment as the API returns it."""

    patient_id = serializers.UUIDField(read_only=True)
    practitioner_id = serializers.IntegerField(read_only=True)
    start_at = serializers.DateTimeField(source="slot.start_at", read_only=True)
    end_at = serializers.DateTimeField(source="slot.end_at", read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "id", "patient_id", "slot", "practitioner_id", "appointment_date",
            "start_at", "end_at", "status", "channel", "hold_expires_at",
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