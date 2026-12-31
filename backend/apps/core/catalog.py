"""Functional modules from the architecture report (sections 3.5 and 4).

Each row is a switchable unit of the hospital. Phase is the first go-live that
ships the module (section 10.1). P1 modules are on by default; later phases
start off so a hospital can turn them on when ready.
"""

# code, name, domain, phase, always_on
MODULES = [
    ("registration", "Registration & MPI", "patient_access", "P1", False),
    ("appointments", "Appointments & scheduling", "patient_access", "P1", False),
    ("queue", "Queue & token display", "patient_access", "P1", False),
    ("portal", "Patient portal & app", "patient_access", "P3", False),
    ("call_centre", "Call centre & enquiries", "patient_access", "P1", False),
    ("feedback", "Feedback & grievances", "patient_access", "P3", False),
    ("emr", "OPD & EMR", "clinical", "P1", False),
    ("emergency", "Emergency & triage", "clinical", "P2", False),
    ("ipd", "IPD / ADT & beds", "clinical", "P2", False),
    ("nursing", "Nursing & MAR", "clinical", "P2", False),
    ("ot", "OT & anaesthesia", "clinical", "P2", False),
    ("icu", "ICU / HDU", "clinical", "P2", False),
    ("laboratory", "Laboratory (LIS)", "diagnostics", "P1", False),
    ("microbiology", "Microbiology & histopath", "diagnostics", "P1", False),
    ("radiology", "Radiology (RIS)", "diagnostics", "P3", False),
    ("pacs", "PACS integration", "diagnostics", "P3", False),
    ("blood_bank", "Blood bank", "diagnostics", "P3", False),
    ("analyzers", "Analyzer interfaces", "diagnostics", "P1", False),
    ("pharmacy", "OP / IP pharmacy", "pharmacy_supply", "P1", False),
    ("stores", "Central store & procurement", "pharmacy_supply", "P1", False),
    ("narcotics", "Narcotics register", "pharmacy_supply", "P1", False),
    ("billing", "OP / IP billing", "revenue", "P1", False),
    ("deposits", "Deposits & refunds", "revenue", "P2", False),
    ("claims", "Insurance · HIB · SSF", "revenue", "P2", False),
    ("cashier", "Cashier & day-end", "revenue", "P1", False),
    ("finance", "Accounts & GL", "finance_people", "P2", False),
    ("hr", "HR, rosters & payroll", "finance_people", "P3", False),
    ("cssd", "CSSD sterilisation", "support", "P3", False),
    ("dietary", "Dietary & kitchen", "support", "P3", False),
    ("housekeeping", "Housekeeping & laundry", "support", "P3", False),
    ("ambulance", "Ambulance & transport", "support", "P3", False),
    ("biomedical", "Biomedical assets", "support", "P3", False),
    ("mrd", "Medical records (MRD)", "support", "P3", False),
    ("reports", "MIS & statutory reports", "governance", "P1", False),
    ("admin", "Masters, users & facility setup", "governance", "P1", True),
    ("outbox", "Transactional outbox & events", "governance", "P4", False),
    ("edge", "Edge node & downtime sync", "governance", "P4", False),
    ("fhir", "FHIR R4 interoperability", "governance", "P4", False),
    ("ai_pilots", "Governed AI pilots", "governance", "P4", False),
]

DOMAINS = [
    "patient_access",
    "clinical",
    "diagnostics",
    "pharmacy_supply",
    "revenue",
    "finance_people",
    "support",
    "governance",
]


def module_by_code(code):
    for row in MODULES:
        if row[0] == code:
            return row
    return None
