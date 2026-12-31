"""Module-owned RBAC manifests (architecture report sections 3.5 & 7.3).

Each catalogued module owns:
- role_levels: default coarse grant ("read" | "write" | "approve") per predefined role
- extra_actions: module-specific fine-grained actions beyond read/write/approve
- extra_grants: default fine-grained actions granted per role
- permission_names: human-readable labels shown in RBAC administration
"""

from dataclasses import dataclass, field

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

ACTION_RANK = {"read": 1, "write": 2, "approve": 3}

CATALOGUE_ACTIONS = ("catalog_read", "catalog_configure", "catalog_approve")
ORDER_ACTIONS = ("order_place", "clinical_read", "order_cancel_request", "worklist_read", "order_disposition")
SPECIMEN_ACTIONS = ("collect", "specimen_disposition")
BENCH_ACTIONS = (
    "result_enter",
    "worklist_assign",
    "result_verify",
    "result_authorize",
    "critical_notify",
    "critical_ack",
    "report_prepare",
    "report_internal_read",
)
REPORT_LIFECYCLE_ACTIONS = ("report_issue", "report_disclose", "report_amend", "report_history")
ANALYZER_ACTIONS = ("configure", "approve_profile", "review")


def implied_actions(action: str) -> tuple[str, ...]:
    """Write and approve both include read. Approve does not include write."""
    if action == "approve":
        return ("read", "approve")
    if action == "write":
        return ("read", "write")
    return ("read",)


@dataclass(frozen=True)
class ModuleRBACManifest:
    module: str
    role_levels: dict[str, str] = field(default_factory=dict)
    extra_actions: tuple[str, ...] = ()
    extra_grants: dict[str, tuple[str, ...]] = field(default_factory=dict)
    permission_names: dict[str, str] = field(default_factory=dict)


MODULE_MANIFEST_LIST: tuple[ModuleRBACManifest, ...] = (
    ModuleRBACManifest(
        module="registration",
        role_levels={
            "Front office": "write",
            "Doctor": "read",
            "Nurse": "read",
            "Lab technologist": "read",
            "Pathologist": "read",
            "Radiologist": "read",
            "Pharmacist": "read",
            "Cashier / billing": "read",
            "Insurance officer": "read",
            "Hospital administrator": "write",
        },
        extra_actions=(
            "grant_patient_access",
            "revoke_patient_access",
            "review_duplicates",
            "merge_patient",
            "reverse_patient_merge",
            "read_merge_history",
            "correct_patient",
            "correct_patient_identifier",
            "read_correction_history",
            "correct_patient_contact",
            "manage_consent",
        ),
        extra_grants={
            "Front office": ("manage_consent", "review_duplicates"),
            "Hospital administrator": (
                "review_duplicates",
                "merge_patient",
                "read_merge_history",
                "correct_patient",
                "correct_patient_identifier",
                "read_correction_history",
                "correct_patient_contact",
                "grant_patient_access",
                "revoke_patient_access",
            ),
        },
        permission_names={
            "registration.correct_patient": "Correct sensitive patient identity",
            "registration.correct_patient_identifier": "Correct patient identifiers",
            "registration.read_correction_history": "Read patient correction history",
            "registration.correct_patient_contact": "Correct patient contacts",
            "registration.manage_consent": "Manage patient consent",
        },
    ),
    ModuleRBACManifest(
        module="appointments",
        role_levels={
            "Front office": "write",
            "Doctor": "read",
            "Nurse": "read",
            "Cashier / billing": "read",
            "Hospital administrator": "read",
        },
        extra_actions=(
            "manage_own_setup",
            "manage_schedule_lifecycle",
            "manage_own_schedule_lifecycle",
        ),
        extra_grants={
            "Doctor": ("manage_own_setup", "manage_own_schedule_lifecycle"),
            "Hospital administrator": ("manage_schedule_lifecycle",),
        },
        permission_names={
            "appointments.manage_own_setup": "Manage own practitioner setup",
            "appointments.manage_schedule_lifecycle": "Manage clinical schedule lifecycle",
            "appointments.manage_own_schedule_lifecycle": "Manage own schedule lifecycle",
        },
    ),
    ModuleRBACManifest(
        module="queue",
        role_levels={
            "Front office": "write",
            "Doctor": "read",
            "Nurse": "read",
            "Cashier / billing": "read",
            "Hospital administrator": "read",
        },
    ),
    ModuleRBACManifest(
        module="portal",
        role_levels={
            "Front office": "read",
            "Hospital administrator": "write",
        },
        extra_actions=("manage_account_status", "recover_account"),
        extra_grants={
            "Hospital administrator": ("manage_account_status",),
        },
        permission_names={
            "portal.manage_account_status": "Manage patient portal account status",
            "portal.recover_account": "Authorize in-person patient portal recovery",
        },
    ),
    ModuleRBACManifest(
        module="call_centre",
        role_levels={
            "Front office": "write",
            "Hospital administrator": "read",
        },
        # Taking calls and booking are the desk's daily work, so "write" covers both.
        # Booking also needs appointments.write.
    ),
    ModuleRBACManifest(
        module="feedback",
        role_levels={
            "Front office": "write",
            "Hospital administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="emr",
        role_levels={
            "Doctor": "write",
            "Nurse": "read",
            "Lab technologist": "read",
            "Pathologist": "read",
            "Radiologist": "read",
            "Pharmacist": "read",
            "Insurance officer": "read",
        },
    ),
    ModuleRBACManifest(
        module="emergency",
        role_levels={"Doctor": "write", "Nurse": "write"},
        extra_actions=("register", "configure", "mlc_read", "mlc_write"),
        extra_grants={
            "Front office": ("register",),
            "Nurse": ("register",),
            "Doctor": ("register", "mlc_read", "mlc_write"),
            "Hospital administrator": ("configure",),
        },
        permission_names={
            "emergency.register": "Register patients in the emergency department",
            "emergency.configure": "Configure emergency beds, department and target times",
            "emergency.mlc_read": "Read restricted medico-legal case records",
            "emergency.mlc_write": "Write and lock restricted medico-legal case records",
        },
    ),
    ModuleRBACManifest(
        module="ipd",
        role_levels={"Doctor": "write", "Nurse": "write"},
        extra_actions=("admit", "configure", "clear_settlement", "gate_pass"),
        extra_grants={
            "Front office": ("admit", "gate_pass"),
            "Doctor": ("admit",),
            "Nurse": ("admit", "gate_pass"),
            "Hospital administrator": ("configure", "clear_settlement"),
        },
        permission_names={
            "ipd.admit": "Admit patients, reserve beds and record attendant, consent and estimate",
            "ipd.configure": "Configure wards, beds, bed charging and the discharge checklist",
            "ipd.clear_settlement": "Let a patient leave with an unsettled bill (exception)",
            "ipd.gate_pass": "Issue gate passes",
        },
    ),
    ModuleRBACManifest(
        module="nursing",
        role_levels={"Doctor": "read", "Nurse": "write", "Pharmacist": "read"},
    ),
    ModuleRBACManifest(
        module="ot",
        role_levels={"Doctor": "write", "Nurse": "read"},
        extra_actions=("book", "record", "recall", "configure"),
        extra_grants={
            "Doctor": ("book", "record", "recall"),
            "Nurse": ("book", "record", "recall"),
            "Hospital administrator": ("recall", "configure"),
        },
        permission_names={
            "ot.book": "Book, postpone and cancel operations",
            "ot.record": "Record consent, safety checklists, implants and recovery",
            "ot.recall": "Find patients by implant batch or serial number",
            "ot.configure": "Configure theatres, procedures, checklists and theatre time",
        },
    ),
    ModuleRBACManifest(
        module="icu",
        role_levels={"Doctor": "write", "Nurse": "write"},
        extra_actions=("configure",),
        extra_grants={"Hospital administrator": ("configure",)},
        permission_names={"icu.configure": "Mark wards as ICU or HDU"},
    ),
    ModuleRBACManifest(
        module="laboratory",
        role_levels={
            "Doctor": "read",
            "Nurse": "write",  # sample collection only (report 7.3 note)
            "Lab technologist": "write",
            "Pathologist": "approve",
            "Insurance officer": "read",
        },
        extra_actions=(
            *CATALOGUE_ACTIONS,
            *ORDER_ACTIONS,
            *SPECIMEN_ACTIONS,
            *BENCH_ACTIONS,
            *REPORT_LIFECYCLE_ACTIONS,
        ),
        extra_grants={
            "Hospital administrator": ("catalog_read", "catalog_configure"),
            "Doctor": ("catalog_read", "order_place", "clinical_read", "order_cancel_request", "critical_ack"),
            "Nurse": ("catalog_read", "collect"),
            "Lab technologist": (
                "catalog_read",
                "worklist_read",
                "order_disposition",
                "specimen_disposition",
                "result_enter",
                "result_verify",
                "critical_notify",
            ),
            "Pathologist": (
                "catalog_read",
                "catalog_approve",
                "worklist_read",
                "order_disposition",
                "specimen_disposition",
                "worklist_assign",
                "result_authorize",
                "critical_notify",
                "report_prepare",
                "report_internal_read",
                *REPORT_LIFECYCLE_ACTIONS,
            ),
        },
        permission_names={
            "laboratory.result_enter": "Enter manual laboratory results",
            "laboratory.worklist_assign": "Assign laboratory bench work",
            "laboratory.result_verify": "Independently verify laboratory results",
            "laboratory.result_authorize": "Clinically authorize laboratory results",
            "laboratory.critical_notify": "Record critical laboratory communication",
            "laboratory.report_prepare": "Prepare and render internal synthetic laboratory reports",
            "laboratory.report_internal_read": "Review scoped internal synthetic laboratory reports",
            "laboratory.report_issue": "Issue eligible synthetic laboratory reports",
            "laboratory.report_disclose": "Authorize exact-version synthetic laboratory report disclosure",
            "laboratory.report_amend": "Register amendments and withdraw synthetic laboratory reports",
            "laboratory.report_history": "Read protected synthetic laboratory report lifecycle history",
            "laboratory.critical_ack": "Acknowledge assigned critical laboratory notifications",
            "laboratory.specimen_disposition": "Receive and assess laboratory specimens",
            "laboratory.collect": "Collect laboratory specimens",
            "laboratory.order_place": "Place laboratory orders",
            "laboratory.clinical_read": "Read own laboratory orders",
            "laboratory.order_cancel_request": "Request laboratory order cancellation",
            "laboratory.worklist_read": "Read laboratory order worklist",
            "laboratory.order_disposition": "Dispose of early laboratory orders",
            "laboratory.catalog_read": "Read laboratory catalogue",
            "laboratory.catalog_configure": "Configure laboratory catalogue",
            "laboratory.catalog_approve": "Approve laboratory catalogue",
        },
    ),
    ModuleRBACManifest(
        module="microbiology",
        role_levels={
            "Doctor": "read",
            "Lab technologist": "write",
            "Pathologist": "approve",
        },
        extra_actions=("configure", "antibiogram"),
        extra_grants={
            "Doctor": ("antibiogram",),
            "Lab technologist": ("antibiogram",),
            "Pathologist": ("configure", "antibiogram"),
            "Hospital administrator": ("configure", "antibiogram"),
        },
        permission_names={
            "microbiology.configure": "Maintain the hospital's organism and antibiotic lists",
            "microbiology.antibiogram": "Read antibiogram counts",
        },
    ),
    ModuleRBACManifest(
        module="radiology",
        role_levels={
            "Doctor": "read",
            "Nurse": "read",
            "Radiologist": "approve",
            "Insurance officer": "read",
            "Hospital administrator": "write",
        },
        extra_actions=("order", "perform", "configure"),
        extra_grants={
            "Doctor": ("order",),
            "Radiologist": ("order", "perform"),
            "Hospital administrator": ("configure",),
        },
        permission_names={
            "radiology.order": "Place and cancel imaging orders",
            "radiology.perform": "Schedule, update MPPS, log radiation dose, and draft radiology reports",
            "radiology.configure": "Configure imaging modalities, procedures, and report templates",
        },
    ),
    ModuleRBACManifest(
        module="pacs",
        role_levels={"Doctor": "read", "Radiologist": "write", "Hospital administrator": "write"},
        extra_actions=("configure",),
        extra_grants={"Radiologist": ("configure",), "Hospital administrator": ("configure",)},
        permission_names={"pacs.configure": "Configure facility PACS viewer and DICOMweb integration"},
    ),
    ModuleRBACManifest(
        module="blood_bank",
        role_levels={
            "Doctor": "read",
            "Nurse": "read",
            "Lab technologist": "write",
            "Pathologist": "approve",
            "Hospital administrator": "read",
        },
        extra_actions=("request", "transfuse", "configure"),
        extra_grants={
            "Doctor": ("request", "transfuse"),
            "Nurse": ("transfuse",),
            "Pathologist": ("configure",),
            "Hospital administrator": ("configure",),
        },
        permission_names={
            "blood_bank.request": "Place and cancel patient blood component requests",
            "blood_bank.transfuse": "Record bedside transfusion monitoring and haemovigilance reactions",
            "blood_bank.configure": "Configure facility blood bank eligibility and crossmatch settings",
        },
    ),
    ModuleRBACManifest(
        module="analyzers",
        role_levels={
            "Lab technologist": "write",
            "Pathologist": "read",
        },
        extra_actions=ANALYZER_ACTIONS,
        extra_grants={
            "Hospital administrator": ("configure",),
            "Pathologist": ("approve_profile", "review"),
            "Lab technologist": ("review",),
        },
        permission_names={
            "analyzers.review": "Review scoped synthetic analyzer messages and validation",
            "analyzers.configure": "Configure synthetic analyzer devices and credentials",
            "analyzers.approve_profile": "Independently approve a synthetic analyzer profile",
        },
    ),
    ModuleRBACManifest(
        module="pharmacy",
        role_levels={
            "Doctor": "read",
            "Nurse": "read",
            "Pharmacist": "write",
            "Storekeeper / purchase": "read",
            "Insurance officer": "read",
        },
        extra_actions=("override_safety", "configure_safety", "record_allergy"),
        extra_grants={
            "Pharmacist": ("override_safety", "configure_safety", "record_allergy"),
            "Doctor": ("record_allergy",),
            "Nurse": ("record_allergy",),
        },
        permission_names={
            "pharmacy.override_safety": "Dispense despite a safety alert, with a reason",
            "pharmacy.configure_safety": "Enter and retire medicine safety rules",
            "pharmacy.record_allergy": "Record patient allergies",
        },
    ),
    ModuleRBACManifest(
        module="stores",
        role_levels={
            "Nurse": "read",
            "Lab technologist": "read",
            "Pharmacist": "write",
            "Storekeeper / purchase": "write",
            "Accounts manager": "read",
            "Hospital administrator": "approve",
        },
    ),
    ModuleRBACManifest(
        module="narcotics",
        role_levels={
            "Pharmacist": "write",
            "Storekeeper / purchase": "read",
            "Hospital administrator": "read",
        },
        extra_actions=("witness", "adjust"),
        extra_grants={
            # One pharmacist per shift is common, so a nurse or doctor may be the second person.
            "Pharmacist": ("witness",),
            "Nurse": ("witness",),
            "Doctor": ("witness",),
            "Hospital administrator": ("adjust",),
        },
        permission_names={
            "narcotics.witness": "Witness controlled drug entries as the second person",
            "narcotics.adjust": "Correct controlled drug stock, with a witness",
        },
    ),
    ModuleRBACManifest(
        module="billing",
        role_levels={
            "Front office": "write",
            "Pharmacist": "write",
            "Cashier / billing": "write",
            "Insurance officer": "read",
            "Accounts manager": "approve",
            "Hospital administrator": "approve",
        },
        extra_actions=("configure", "credit_note"),
        extra_grants={
            "Accounts manager": ("configure", "credit_note"),
            "Hospital administrator": ("configure", "credit_note"),
        },
        permission_names={
            "billing.approve": "Approve discounts, refunds and credit, and cancel waiting charges",
            "billing.configure": "Set prices, taxes, payers and billing rules",
            "billing.credit_note": "Correct a finalised invoice with a credit note",
        },
    ),
    ModuleRBACManifest(
        module="deposits",
        role_levels={
            "Cashier / billing": "write",
            "Accounts manager": "approve",
            "Hospital administrator": "approve",
        },
    ),
    ModuleRBACManifest(
        module="claims",
        role_levels={
            "Front office": "read",
            "Cashier / billing": "write",
            "Insurance officer": "write",
            "Accounts manager": "read",
            "Hospital administrator": "approve",
        },
        extra_actions=("configure",),
        extra_grants={
            "Accounts manager": ("configure",),
            "Hospital administrator": ("configure",),
        },
        permission_names={
            "claims.configure": "Configure insurance schemes, co-pay rules and required documents",
        },
    ),
    ModuleRBACManifest(
        module="cashier",
        role_levels={
            "Front office": "write",
            "Cashier / billing": "write",
            "Accounts manager": "read",
            "Hospital administrator": "read",
        },
        extra_actions=("oversee",),
        extra_grants={"Accounts manager": ("oversee",), "Hospital administrator": ("oversee",)},
        permission_names={"cashier.oversee": "See every cashier's shift, close one left open and receive handovers"},
    ),
    ModuleRBACManifest(
        module="finance",
        role_levels={
            "Accounts manager": "write",
            "Hospital administrator": "read",
        },
        extra_actions=("configure", "close_period", "approve_payout"),
        extra_grants={
            "Accounts manager": ("configure", "close_period", "approve_payout"),
            "Hospital administrator": ("configure", "close_period", "approve_payout"),
        },
        permission_names={
            "finance.configure": "Configure chart of accounts, fiscal periods, posting and doctor share rules",
            "finance.close_period": "Close accounting fiscal periods",
            "finance.approve_payout": "Approve doctor revenue share payout statements",
        },
    ),
    ModuleRBACManifest(
        module="hr",
        role_levels={
            "Hospital administrator": "write",
            "Accounts manager": "read",
        },
        extra_actions=("configure", "roster", "attendance_ingest", "payroll_run", "payroll_approve"),
        extra_grants={
            "Hospital administrator": ("configure", "roster", "attendance_ingest", "payroll_run", "payroll_approve"),
            "Accounts manager": ("payroll_run", "payroll_approve"),
            "IT administrator": ("attendance_ingest",),
        },
        permission_names={
            "hr.configure": "Configure shift templates, payroll settings, and pay structures",
            "hr.roster": "Manage duty rosters and view attendance logs",
            "hr.attendance_ingest": "Ingest biometric and device attendance punches",
            "hr.payroll_run": "Create and calculate payroll runs",
            "hr.payroll_approve": "Approve and finalise payroll runs",
        },
    ),
    ModuleRBACManifest(
        module="cssd",
        role_levels={
            "Nurse": "read",
            "Hospital administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="dietary",
        role_levels={
            "Nurse": "write",
            "Hospital administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="housekeeping",
        role_levels={"Nurse": "read", "Hospital administrator": "write"},
    ),
    ModuleRBACManifest(
        module="ambulance",
        role_levels={
            "Front office": "write",
            "Hospital administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="biomedical",
        role_levels={
            "Nurse": "read",
            "Hospital administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="mrd",
        role_levels={
            "Doctor": "read",
            "Nurse": "read",
            "Hospital administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="reports",
        role_levels={
            "Front office": "read",
            "Doctor": "read",
            "Nurse": "read",
            "Lab technologist": "read",
            "Pathologist": "read",
            "Radiologist": "read",
            "Pharmacist": "read",
            "Storekeeper / purchase": "read",
            "Cashier / billing": "read",
            "Insurance officer": "read",
            "Accounts manager": "read",
            "Hospital administrator": "read",
        },
        extra_actions=("export", "configure"),
        extra_grants={
            "Accounts manager": ("export",),
            "Hospital administrator": ("export", "configure"),
        },
        permission_names={
            "reports.export": "Generate and download MoHP HMIS / DHIS2 exports",
            "reports.configure": "Configure DHIS2 orgUnit codes and HMIS indicator mappings",
        },
    ),
    ModuleRBACManifest(
        module="admin",
        role_levels={
            "Hospital administrator": "write",
            "IT administrator": "write",
        },
    ),
    ModuleRBACManifest(
        module="outbox",
        role_levels={
            "IT administrator": "write",
            "Hospital administrator": "read",
        },
        extra_actions=("replay", "configure"),
        extra_grants={
            "IT administrator": ("replay", "configure"),
            "Hospital administrator": ("replay",),
        },
        permission_names={
            "outbox.replay": "Replay failed or dead-letter outbox events",
            "outbox.configure": "Configure webhook subscriptions and delivery targets",
        },
    ),
    ModuleRBACManifest(
        module="edge",
        role_levels={
            "IT administrator": "write",
            "Hospital administrator": "approve",
            "Doctor": "approve",
            "Nurse": "write",
            "Lab technologist": "write",
            "Pharmacist": "write",
        },
        extra_actions=("configure", "reconcile"),
        extra_grants={
            "IT administrator": ("configure",),
            "Hospital administrator": ("configure", "reconcile"),
            "Doctor": ("reconcile",),
        },
        permission_names={
            "edge.configure": "Register edge nodes and manage ZPL label templates",
            "edge.reconcile": "Review and commit offline downtime back-entries",
        },
    ),
    ModuleRBACManifest(
        module="fhir",
        role_levels={
            "Doctor": "read",
            "Nurse": "read",
            "Lab technologist": "read",
            "Pathologist": "read",
            "Pharmacist": "read",
            "Insurance officer": "read",
            "Hospital administrator": "read",
            "IT administrator": "read",
        },
    ),
    ModuleRBACManifest(
        module="ai_pilots",
        role_levels={
            "Front office": "read",
            "Doctor": "write",
            "Nurse": "read",
            "Pharmacist": "read",
            "Storekeeper / purchase": "read",
            "Cashier / billing": "write",
            "Insurance officer": "write",
            "Hospital administrator": "approve",
            "IT administrator": "read",
        },
        extra_actions=("configure", "review", "manage_consent"),
        extra_grants={
            "Hospital administrator": ("configure", "review", "manage_consent"),
            "IT administrator": ("configure",),
            "Doctor": ("review", "manage_consent"),
            "Nurse": ("manage_consent",),
            "Insurance officer": ("review",),
            "Cashier / billing": ("review",),
        },
        permission_names={
            "ai_pilots.configure": "Configure facility AI pilot opt-in and adapters",
            "ai_pilots.review": "Accept, edit, or reject AI draft suggestions",
            "ai_pilots.manage_consent": "Record or withdraw per-patient AI opt-in consent",
        },
    ),
)

MODULE_MANIFESTS: dict[str, ModuleRBACManifest] = {
    manifest.module: manifest for manifest in MODULE_MANIFEST_LIST
}


def build_role_matrix() -> dict[str, dict[str, str]]:
    matrix: dict[str, dict[str, str]] = {role: {} for role in ROLES}
    for manifest in MODULE_MANIFEST_LIST:
        for role, level in manifest.role_levels.items():
            matrix.setdefault(role, {})[manifest.module] = level
    return matrix


def build_extra_role_permissions() -> dict[str, set[str]]:
    grants: dict[str, set[str]] = {}
    for manifest in MODULE_MANIFEST_LIST:
        for role, actions in manifest.extra_grants.items():
            grants.setdefault(role, set()).update(f"{manifest.module}.{action}" for action in actions)
    return grants


def build_extra_permission_pairs() -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for manifest in MODULE_MANIFEST_LIST:
        for action in manifest.extra_actions:
            pairs.add((manifest.module, action))
    return pairs


def build_permission_names() -> dict[str, str]:
    names: dict[str, str] = {}
    for manifest in MODULE_MANIFEST_LIST:
        names.update(manifest.permission_names)
    return names


def build_actions() -> tuple[str, ...]:
    seen = []
    for manifest in MODULE_MANIFEST_LIST:
        for action in manifest.extra_actions:
            if action not in seen:
                seen.append(action)
    for base in ("read", "write", "approve"):
        if base not in seen:
            seen.append(base)
    return tuple(seen)
