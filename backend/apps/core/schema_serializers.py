"""Response shapes used by function-based API views."""
from rest_framework import serializers


def response_shape(class_name, **fields):
    return type(class_name, (serializers.Serializer,), {
        "__module__": __name__,
        **{key: value for key, value in fields.items()},
    })


def string(nullable=False):
    return serializers.CharField(allow_null=nullable)


def number(nullable=False):
    return serializers.IntegerField(allow_null=nullable)


def strings():
    return serializers.ListField(child=serializers.CharField())


HealthResponse = response_shape("HealthResponse", status=string(), service=string())
RoleName = response_shape("RoleName", name=string())
RoleChange = response_shape("RoleChange", role=string(), changed_by=string(), scope=string(),
    permissions_before=serializers.JSONField(), permissions_after=serializers.JSONField(),
    changed_at=serializers.DateTimeField())
SecurityEvent = response_shape("SecurityEvent", id=number(), facility=string(), actor=string(True),
    action=string(), resource_type=string(), resource_id=string(), result=string(),
    remote_addr=string(True), metadata=serializers.JSONField(), created_at=serializers.DateTimeField())
StaffRole = response_shape("StaffRole", name=string(), department=string(True), status=string())
StaffProfileResponse = response_shape("StaffProfileResponse", staff_code=string(), username=string(),
    email=string(), full_name=string(), designation=string(), phone=string(),
    department=string(True), department_name=string(True), status=string(), is_active=serializers.BooleanField())
StaffAccountResponse = response_shape("StaffAccountResponse", **{
    **{k: v for k, v in StaffProfileResponse._declared_fields.items()},
    "can_manage": serializers.BooleanField(), "must_change_password": serializers.BooleanField(),
    "account_state": string(), "delivery_status": string(True), "delivery_id": string(True), "delivery_purpose": string(True),
    "resend_available_at": string(True),
    "lifecycle_actions": serializers.ListField(child=serializers.ChoiceField(choices=("suspend", "reactivate", "depart"))),
    "roles": StaffRole(many=True),
})
SetupLink = response_shape("SetupLink", staff_code=string(), username=string(), setup_token=string(), expires_in=number())
StaffDelivery = response_shape("StaffDelivery", staff_code=string(), username=string(),
    delivery_id=string(), delivery_status=string())
StaffStatus = response_shape("StaffStatus", staff_code=string(), is_active=serializers.BooleanField(), status=string())
PractitionerReadiness = response_shape("PractitionerReadiness", staff_code=string(), full_name=string(),
    designation=string(), department_code=string(True), department_name=string(True), practitioner_id=number(True),
    specialty=string(), council=string(), registration_no=string(), valid_until=string(True),
    active_schedule_count=number(), upcoming_slot_count=number(), setup_state=string())
ClinicalSchedule = response_shape("ClinicalSchedule", id=number(), staff_code=string(), practitioner_name=string(),
    department_code=string(), department_name=string(), weekday=number(), weekday_name=string(),
    start_time=string(), end_time=string(), slot_minutes=number(), valid_from=string(), valid_to=string(True),
    is_active=serializers.BooleanField(), upcoming_slot_count=number(), next_slot_date=string(True), next_slot_time=string(True),
    lifecycle_actions=serializers.ListField(child=serializers.CharField()))
class ClinicalScheduleSaved(ClinicalSchedule):
    slots_created = serializers.IntegerField()
    already_existed = serializers.BooleanField()


NamedOption = response_shape("NamedOption", id=number(), name=string(), name_local=string())
CategoryOption = response_shape("CategoryOption", id=number(), code=string(), name=string())
DistrictOption = response_shape("DistrictOption", id=number(), name=string(), name_local=string(), province_id=number())
LocalOption = response_shape("LocalOption", id=number(), name=string(), name_local=string(), kind=string(), district_id=number())
RegistrationOptions = response_shape("RegistrationOptions", categories=CategoryOption(many=True),
    provinces=NamedOption(many=True), districts=DistrictOption(many=True), local_levels=LocalOption(many=True))
TicketHistoryDoctor = response_shape("TicketHistoryDoctor", id=number(), name=string())
TicketHistoryOptions = response_shape("TicketHistoryOptions", departments=CategoryOption(many=True),
    practitioners=TicketHistoryDoctor(many=True))
