"""Role–permission matrix from architecture report section 7.3.

W = write (create and update), A = approve/authorise, R = read.
Read is implied by write or approve when seeding, so rows only list the
highest action. Extra modules (beyond the 12 matrix columns) follow the
same roles so every catalogued feature can be switched and authorised.
"""

ROLES = [
    "Front office",
    "Doctor",
    "Nurse",
    "Lab technologist",
    "Pathologist",
    "Radiologist",
    "Pharmacist",
    "Storekeeper / purchase",
    "Cashier / billing",
    "Insurance officer",
    "Accounts manager",
    "Hospital administrator",
    "IT administrator",
]

# Highest action per role for each module. Missing module = no access.
# Report 7.3 columns, plus remaining modules from 3.5.
ROLE_MATRIX = {
    "Front office": {
        "registration": "write",
        "appointments": "write",
        "queue": "write",
        "call_centre": "write",
        "billing": "write",
        "cashier": "write",
        "claims": "read",
        "reports": "read",
        "portal": "read",
        "feedback": "read",
    },
    "Doctor": {
        "registration": "read",
        "appointments": "read",
        "emr": "write",
        "nursing": "read",
        "laboratory": "read",
        "radiology": "read",
        "pharmacy": "read",
        "reports": "read",
        "emergency": "write",
        "ipd": "write",
        "ot": "write",
        "icu": "write",
        "mrd": "read",
        "queue": "read",
        "microbiology": "read",
        "pacs": "read",
        "blood_bank": "read",
    },
    "Nurse": {
        "registration": "read",
        "appointments": "read",
        "emr": "read",
        "nursing": "write",
        "laboratory": "write",  # sample collection only (report 7.3 note)
        "pharmacy": "read",
        "stores": "read",
        "reports": "read",
        "emergency": "write",
        "ipd": "write",
        "ot": "read",
        "icu": "write",
        "dietary": "write",
        "housekeeping": "read",
        "queue": "read",
        "mrd": "read",
    },
    "Lab technologist": {
        "registration": "read",
        "emr": "read",
        "laboratory": "write",
        "stores": "read",
        "reports": "read",
        "microbiology": "write",
        "analyzers": "write",
        "blood_bank": "write",
    },
    "Pathologist": {
        "registration": "read",
        "emr": "read",
        "laboratory": "approve",
        "reports": "read",
        "microbiology": "approve",
        "analyzers": "read",
        "blood_bank": "approve",
    },
    "Radiologist": {
        "registration": "read",
        "emr": "read",
        "radiology": "approve",
        "reports": "read",
        "pacs": "write",
    },
    "Pharmacist": {
        "registration": "read",
        "emr": "read",
        "nursing": "read",
        "pharmacy": "write",
        "stores": "write",
        "billing": "write",
        "reports": "read",
        "narcotics": "write",
    },
    "Storekeeper / purchase": {
        "pharmacy": "read",
        "stores": "write",
        "reports": "read",
        "narcotics": "read",
    },
    "Cashier / billing": {
        "registration": "read",
        "appointments": "read",
        "billing": "write",
        "claims": "write",
        "reports": "read",
        "cashier": "write",
        "deposits": "write",
        "queue": "read",
    },
    "Insurance officer": {
        "registration": "read",
        "emr": "read",
        "laboratory": "read",
        "radiology": "read",
        "pharmacy": "read",
        "billing": "read",
        "claims": "write",
        "reports": "read",
    },
    "Accounts manager": {
        "stores": "read",
        "billing": "approve",
        "claims": "read",
        "reports": "read",
        "cashier": "read",
        "deposits": "approve",
        "finance": "write",
    },
    "Hospital administrator": {
        "registration": "write",
        "appointments": "read",
        "queue": "read",
        "stores": "approve",
        "billing": "approve",
        "claims": "approve",
        "reports": "read",
        "admin": "write",
        "hr": "write",
        "finance": "read",
        "feedback": "write",
        "cssd": "write",
        "dietary": "read",
        "housekeeping": "write",
        "ambulance": "write",
        "biomedical": "write",
        "mrd": "write",
        "portal": "write",
        "call_centre": "read",
    },
    "IT administrator": {
        "admin": "write",
        # No clinical or financial records by default (report 7.3).
    },
}

# These grants are independent of clinical record and desk booking permissions.
EXTRA_ROLE_PERMISSIONS = {
    "Front office": {"registration.manage_consent", "registration.review_duplicates"},
    "Doctor": {"appointments.manage_own_setup", "appointments.manage_own_schedule_lifecycle"},
    "Hospital administrator": {"registration.review_duplicates", "registration.merge_patient", "registration.read_merge_history", "appointments.manage_schedule_lifecycle", "portal.manage_account_status", "registration.correct_patient", "registration.correct_patient_identifier",
                                "registration.read_correction_history", "registration.correct_patient_contact",
                                "registration.grant_patient_access", "registration.revoke_patient_access"},
}
EXTRA_PERMISSION_PAIRS = {("registration", "grant_patient_access"), ("registration", "revoke_patient_access"), ("registration", "review_duplicates"), ("registration", "merge_patient"),
                          ("registration", "reverse_patient_merge"), ("registration", "read_merge_history"),
                          ("registration", "correct_patient"), ("registration", "correct_patient_identifier"),
                          ("registration", "read_correction_history"), ("registration", "correct_patient_contact"), ("portal", "manage_account_status"), ("registration", "manage_consent"), ("appointments", "manage_own_setup"), ("portal", "recover_account"),
                          ("appointments", "manage_schedule_lifecycle"),
                          ("appointments", "manage_own_schedule_lifecycle")}

ACTIONS = ("review_duplicates", "merge_patient", "reverse_patient_merge", "read_merge_history", "manage_account_status", "manage_consent", "read", "write", "approve", "manage_own_setup", "recover_account",
           "manage_schedule_lifecycle", "manage_own_schedule_lifecycle")
ACTION_RANK = {"read": 1, "write": 2, "approve": 3}


def implied_actions(action: str):
    """Write and approve both include read. Approve does not include write."""
    if action == "approve":
        return ("read", "approve")
    if action == "write":
        return ("read", "write")
    return ("read",)


def permission_code(module: str, action: str) -> str:
    return f"{module}.{action}"


def permissions_for_role(role: str) -> set[str]:
    granted = set(EXTRA_ROLE_PERMISSIONS.get(role, set()))
    for module, action in ROLE_MATRIX.get(role, {}).items():
        for implied in implied_actions(action):
            granted.add(permission_code(module, implied))
    return granted


def all_permission_codes() -> list[tuple[str, str]]:
    """(module, action) pairs that appear in the matrix after implying read."""
    pairs = set(EXTRA_PERMISSION_PAIRS)
    for grants in ROLE_MATRIX.values():
        for module, action in grants.items():
            for implied in implied_actions(action):
                pairs.add((module, implied))
    return sorted(pairs)
