"""Custom drag-and-drop report builder and scheduled email digest engine."""
import csv
import io
import re
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from apps.claims.models import InsuranceClaim
from apps.core.audit import record_security_event
from apps.finance.models import JournalEntry

from . import selectors, services
from .models import ReportDigestRun, ReportDigestSchedule, SavedReportTemplate

NEPAL_TZ = ZoneInfo("Asia/Kathmandu")

CATALOG = {
    "census": {
        "label": "Operational census",
        "columns": [
            {"key": "metric", "label": "Metric", "type": "text"},
            {"key": "category", "label": "Category", "type": "text"},
            {"key": "value", "label": "Value", "type": "number"},
            {"key": "period", "label": "Period", "type": "text"},
        ],
    },
    "collections": {
        "label": "Cashier collections",
        "columns": [
            {"key": "method", "label": "Payment method", "type": "text"},
            {"key": "received", "label": "Received (NPR)", "type": "currency"},
            {"key": "returned", "label": "Refunded (NPR)", "type": "currency"},
            {"key": "net", "label": "Net collected (NPR)", "type": "currency"},
        ],
    },
    "unbilled": {
        "label": "Unbilled services audit",
        "columns": [
            {"key": "patient_uhid", "label": "UHID", "type": "text"},
            {"key": "patient_name", "label": "Patient", "type": "text"},
            {"key": "service_code", "label": "Service code", "type": "text"},
            {"key": "description", "label": "Description", "type": "text"},
            {"key": "source_module", "label": "Module", "type": "text"},
            {"key": "quantity", "label": "Qty", "type": "number"},
            {"key": "estimated_total", "label": "Estimated NPR", "type": "currency"},
            {"key": "age_hours", "label": "Age (hours)", "type": "number"},
            {"key": "after_discharge_or_closure", "label": "Post-closure", "type": "boolean"},
        ],
    },
    "diagnostics": {
        "label": "Pending diagnostics",
        "columns": [
            {"key": "accession", "label": "Accession", "type": "text"},
            {"key": "patient_uhid", "label": "UHID", "type": "text"},
            {"key": "patient_name", "label": "Patient", "type": "text"},
            {"key": "test_name", "label": "Test / Study", "type": "text"},
            {"key": "priority", "label": "Priority", "type": "text"},
            {"key": "order_status", "label": "Status", "type": "text"},
            {"key": "requested_at", "label": "Requested at", "type": "datetime"},
        ],
    },
    "stock_alerts": {
        "label": "Stock expiry & reorder alerts",
        "columns": [
            {"key": "alert_kind", "label": "Alert type", "type": "text"},
            {"key": "store_code", "label": "Store", "type": "text"},
            {"key": "sku", "label": "SKU", "type": "text"},
            {"key": "name", "label": "Item", "type": "text"},
            {"key": "batch_no", "label": "Batch", "type": "text"},
            {"key": "expiry_date", "label": "Expiry date", "type": "date"},
            {"key": "qty_on_hand", "label": "On hand", "type": "number"},
            {"key": "reorder_level", "label": "Reorder level", "type": "number"},
        ],
    },
    "claims": {
        "label": "Insurance claims",
        "columns": [
            {"key": "number", "label": "Claim #", "type": "text"},
            {"key": "patient_uhid", "label": "UHID", "type": "text"},
            {"key": "patient_name", "label": "Patient", "type": "text"},
            {"key": "scheme_code", "label": "Scheme", "type": "text"},
            {"key": "status", "label": "Status", "type": "text"},
            {"key": "gross_amount", "label": "Gross (NPR)", "type": "currency"},
            {"key": "claimed_amount", "label": "Claimed (NPR)", "type": "currency"},
            {"key": "approved_amount", "label": "Approved (NPR)", "type": "currency"},
            {"key": "remitted_amount", "label": "Remitted (NPR)", "type": "currency"},
        ],
    },
    "finance": {
        "label": "Finance GL journals",
        "columns": [
            {"key": "number", "label": "Journal #", "type": "text"},
            {"key": "entry_date", "label": "Date", "type": "date"},
            {"key": "status", "label": "Status", "type": "text"},
            {"key": "source_module", "label": "Source", "type": "text"},
            {"key": "description", "label": "Description", "type": "text"},
            {"key": "total_debit", "label": "Debit (NPR)", "type": "currency"},
            {"key": "total_credit", "label": "Credit (NPR)", "type": "currency"},
        ],
    },
}


def catalog_payload() -> list[dict]:
    return [
        {"key": key, "label": spec["label"], "columns": spec["columns"]}
        for key, spec in CATALOG.items()
    ]


def _parse_iso_date(raw, fallback: date) -> date:
    if not raw:
        return fallback
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise services.ReportsError("Use YYYY-MM-DD dates in report filters.") from exc


def validate_columns(data_source: str, columns: list[str]) -> list[dict]:
    spec = CATALOG.get(data_source)
    if spec is None:
        raise services.ReportsError(f"Unsupported report data source '{data_source}'.")
    by_key = {col["key"]: col for col in spec["columns"]}
    if not columns:
        return list(spec["columns"])
    selected = []
    seen = set()
    for key in columns:
        if key not in by_key:
            raise services.ReportsError(f"Column '{key}' is not valid for '{data_source}'.")
        if key not in seen:
            selected.append(by_key[key])
            seen.add(key)
    return selected


def _fetch_rows(facility, data_source: str, filters: dict, *, visible_patient_ids=None) -> list[dict]:
    today = timezone.localdate()
    start = _parse_iso_date(filters.get("date_from"), today - timedelta(days=30))
    end = _parse_iso_date(filters.get("date_to"), today)
    if end < start:
        raise services.ReportsError("date_to cannot be before date_from.")

    if data_source == "census":
        data = selectors.daily_census(facility, start, end)
        period = f"{data['date_from']}..{data['date_to']}"
        metrics = [
            ("opd_visits", "Visits", "OPD visits"),
            ("er_visits", "Visits", "Emergency visits"),
            ("er_currently_open", "Live", "Emergency currently open"),
            ("ipd_admissions", "Inpatient", "IPD admissions"),
            ("ipd_discharges", "Inpatient", "IPD discharges"),
            ("ipd_deaths", "Inpatient", "Inpatient deaths"),
            ("ipd_current_admitted", "Live", "Currently admitted"),
            ("beds_occupied", "Beds", "Occupied beds"),
            ("beds_total_active", "Beds", "Active beds"),
            ("ot_operations", "Theatre", "OT operations"),
            ("ot_completed", "Theatre", "OT completed"),
            ("icu_current_patients", "ICU", "ICU current patients"),
        ]
        return [{"metric": label, "category": cat, "value": data[k], "period": period} for k, cat, label in metrics]

    if data_source == "collections":
        return selectors.collections_summary(facility, start, end)["by_method"]

    if data_source == "unbilled":
        older = int(filters.get("older_than_hours") or 0)
        return selectors.unbilled_services_audit(
            facility, older_than_hours=older, visible_patient_ids=visible_patient_ids
        )["items"]

    if data_source == "diagnostics":
        return selectors.pending_diagnostics(
            facility, start_date=start, end_date=end, visible_patient_ids=visible_patient_ids
        )["pending_lab"]

    if data_source == "stock_alerts":
        data = selectors.stock_alerts(facility)
        rows = []
        for bucket in ("expired", "days_0_30", "days_31_60", "days_61_90"):
            for item in data["expiry_buckets"][bucket]:
                rows.append({
                    "alert_kind": bucket,
                    "store_code": item.get("store_code", ""),
                    "sku": item.get("sku", ""),
                    "name": item.get("item_name", ""),
                    "batch_no": item.get("batch_no", ""),
                    "expiry_date": item.get("expiry_date") or "",
                    "qty_on_hand": item.get("qty_on_hand", "0"),
                    "reorder_level": item.get("reorder_level", "0"),
                })
        for alert in data["reorder_alerts"]:
            rows.append({
                "alert_kind": "reorder_below_min",
                "store_code": "ALL",
                "sku": alert.get("sku", ""),
                "name": alert.get("name", ""),
                "batch_no": "",
                "expiry_date": "",
                "qty_on_hand": alert.get("qty_on_hand", "0"),
                "reorder_level": alert.get("reorder_level", "0"),
            })
        return rows

    if data_source == "claims":
        qs = InsuranceClaim.objects.filter(
            facility=facility, created_at__date__gte=start, created_at__date__lte=end
        ).select_related("patient", "policy__scheme").order_by("-created_at")
        if visible_patient_ids is not None:
            qs = qs.filter(patient_id__in=visible_patient_ids)
        if filters.get("status"):
            qs = qs.filter(status=str(filters["status"]).strip())
        return [
            {
                "number": c.number or str(c.pk)[:8],
                "patient_uhid": c.patient.uhid,
                "patient_name": c.patient.name,
                "scheme_code": c.policy.scheme.code,
                "status": c.status,
                "gross_amount": str(c.gross_amount),
                "claimed_amount": str(c.claimed_amount),
                "approved_amount": str(c.approved_amount),
                "remitted_amount": str(c.remitted_amount),
            }
            for c in qs[:300]
        ]

    if data_source == "finance":
        qs = JournalEntry.objects.filter(
            facility=facility, entry_date__gte=start, entry_date__lte=end
        ).order_by("-entry_date", "-created_at")
        if filters.get("status"):
            qs = qs.filter(status=str(filters["status"]).strip())
        return [
            {
                "number": j.number or str(j.pk)[:8],
                "entry_date": j.entry_date.isoformat(),
                "status": j.status,
                "source_module": j.source_module or "manual",
                "description": j.description,
                "total_debit": str(j.total_debit),
                "total_credit": str(j.total_credit),
            }
            for j in qs[:300]
        ]

    raise services.ReportsError(f"Unsupported report data source '{data_source}'.")


def run_custom_report(
    *,
    facility,
    data_source: str,
    columns: list[str] | None = None,
    filters: dict | None = None,
    sort_by: str = "",
    sort_dir: str = "asc",
    visible_patient_ids=None,
    limit: int = 200,
) -> dict:
    selected = validate_columns(data_source, list(columns or []))
    col_keys = [c["key"] for c in selected]
    clean_filters = dict(filters or {})
    rows = _fetch_rows(facility, data_source, clean_filters, visible_patient_ids=visible_patient_ids)

    search = str(clean_filters.get("search") or "").strip().lower()
    if search:
        rows = [
            row for row in rows
            if any(search in str(row.get(k, "")).lower() for k in col_keys)
        ]

    if sort_by:
        if sort_by not in {c["key"] for c in CATALOG[data_source]["columns"]}:
            raise services.ReportsError(f"Invalid sort column '{sort_by}'.")
        reverse = sort_dir == "desc"
        rows = sorted(rows, key=lambda r: str(r.get(sort_by, "")), reverse=reverse)

    total_rows = len(rows)
    projected = [{k: row.get(k) for k in col_keys} for row in rows[: max(1, min(limit, 500))]]
    return {
        "data_source": data_source,
        "label": CATALOG[data_source]["label"],
        "columns": selected,
        "rows": projected,
        "total_rows": total_rows,
    }


def _csv_cell(value) -> str:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "@", "\t", "\r")) or (
        text.startswith("-") and not re.match(r"^-\d+(\.\d+)?$", text)
    ):
        return "'" + text
    return text


def custom_report_to_csv(result: dict) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    cols = result["columns"]
    writer.writerow([c["label"] for c in cols])
    for row in result["rows"]:
        writer.writerow([_csv_cell(row.get(c["key"])) for c in cols])
    return buf.getvalue()


def validate_recipients(recipients: list[str]) -> list[str]:
    clean = []
    seen = set()
    for raw in recipients:
        addr = str(raw or "").strip()
        if not addr:
            continue
        try:
            validate_email(addr)
        except ValidationError as exc:
            raise services.ReportsError(f"Invalid recipient email '{addr}'.") from exc
        low = addr.lower()
        if low not in seen:
            clean.append(addr)
            seen.add(low)
    if not clean:
        raise services.ReportsError("Enter at least one recipient email address.")
    return clean


@transaction.atomic
def save_report_template(
    *,
    facility,
    user,
    name: str,
    data_source: str,
    columns: list[str],
    filters: dict | None = None,
    sort_by: str = "",
    sort_dir: str = "asc",
    is_shared: bool = True,
    template_id=None,
    request=None,
) -> SavedReportTemplate:
    clean_name = (name or "").strip()
    if not clean_name:
        raise services.ReportsError("Template name is required.")
    selected = validate_columns(data_source, columns)
    if sort_by and sort_by not in {c["key"] for c in CATALOG[data_source]["columns"]}:
        raise services.ReportsError(f"Invalid sort column '{sort_by}'.")
    if sort_dir not in ("asc", "desc"):
        raise services.ReportsError("sort_dir must be 'asc' or 'desc'.")

    defaults = {
        "tenant": facility.tenant,
        "facility": facility,
        "name": clean_name,
        "data_source": data_source,
        "columns_json": [c["key"] for c in selected],
        "filters_json": dict(filters or {}),
        "sort_by": sort_by,
        "sort_dir": sort_dir,
        "is_shared": bool(is_shared),
        "updated_by": user,
    }
    if template_id:
        row = SavedReportTemplate.objects.select_for_update().get(pk=template_id, facility=facility)
        for k, v in defaults.items():
            if k not in ("tenant", "facility"):
                setattr(row, k, v)
        row.save()
    else:
        row = SavedReportTemplate.objects.create(**defaults, created_by=user)

    record_security_event(
        request=request, actor=user, facility=facility, action="reports.template.saved",
        result="success", resource_type="report_template", resource_id=row.pk, metadata={"name": row.name},
    )
    return row


@transaction.atomic
def save_digest_schedule(
    *,
    facility,
    user,
    name: str,
    frequency: str,
    send_hour_nepal: int,
    recipients: list[str],
    template_id=None,
    report_key: str = "",
    is_active: bool = True,
    schedule_id=None,
    request=None,
) -> ReportDigestSchedule:
    clean_name = (name or "").strip()
    if not clean_name:
        raise services.ReportsError("Schedule name is required.")
    clean_recipients = validate_recipients(recipients)
    template = None
    clean_key = (report_key or "").strip()
    if template_id:
        template = SavedReportTemplate.objects.get(pk=template_id, facility=facility)
    elif clean_key not in CATALOG:
        raise services.ReportsError("Choose a saved template or valid built-in report key.")

    hour = int(send_hour_nepal)
    if not 0 <= hour <= 23:
        raise services.ReportsError("send_hour_nepal must be between 0 and 23.")

    if schedule_id:
        row = ReportDigestSchedule.objects.select_for_update().get(pk=schedule_id, facility=facility)
        row.name = clean_name
        row.template = template
        row.report_key = clean_key
        row.frequency = frequency
        row.send_hour_nepal = hour
        row.recipients_json = clean_recipients
        row.is_active = bool(is_active)
        row.updated_by = user
        row.save()
    else:
        row = ReportDigestSchedule.objects.create(
            tenant=facility.tenant,
            facility=facility,
            name=clean_name,
            template=template,
            report_key=clean_key,
            frequency=frequency,
            send_hour_nepal=hour,
            recipients_json=clean_recipients,
            is_active=bool(is_active),
            created_by=user,
        )
    record_security_event(
        request=request, actor=user, facility=facility, action="reports.digest.configured",
        result="success", resource_type="report_digest", resource_id=row.pk, metadata={"name": row.name},
    )
    return row


@transaction.atomic
def send_digest(*, facility, schedule_id, actor=None, request=None) -> ReportDigestRun:
    schedule = ReportDigestSchedule.objects.select_for_update(of=("self",)).select_related("template").get(
        pk=schedule_id, facility=facility
    )
    recipients = validate_recipients(schedule.recipients_json)
    if schedule.template_id:
        tpl = schedule.template
        result = run_custom_report(
            facility=facility,
            data_source=tpl.data_source,
            columns=tpl.columns_json,
            filters=tpl.filters_json,
            sort_by=tpl.sort_by,
            sort_dir=tpl.sort_dir,
        )
    else:
        result = run_custom_report(facility=facility, data_source=schedule.report_key)

    csv_text = custom_report_to_csv(result)
    now_nepal = timezone.now().astimezone(NEPAL_TZ)
    subject = f"[{facility.code}] {schedule.name} ({result['label']}) - {now_nepal.strftime('%Y-%m-%d')}"
    lines = [
        f"Facility: {facility.name} ({facility.code})",
        f"Report: {result['label']}",
        f"Rows: {result['total_rows']}",
        "",
        "Sample rows:",
    ]
    for row in result["rows"][:10]:
        lines.append(" | ".join(f"{c['label']}: {row.get(c['key'], '')}" for c in result["columns"]))
    body = "\n".join(lines)

    status_val = ReportDigestRun.Status.SENT
    err_msg = ""
    try:
        email = EmailMultiAlternatives(
            subject=subject,
            body=body,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "hms@localhost"),
            to=recipients,
        )
        email.attach("digest.csv", csv_text, "text/csv")
        email.send(fail_silently=False)
    except Exception as exc:  # pragma: no cover - SMTP transport failure path
        status_val = ReportDigestRun.Status.FAILED
        err_msg = str(exc)[:250]

    run = ReportDigestRun.objects.create(
        tenant=facility.tenant,
        facility=facility,
        schedule=schedule,
        status=status_val,
        recipient_count=len(recipients),
        subject=subject[:200],
        body_preview=body[:1000],
        error_message=err_msg,
        created_by=actor,
    )
    if status_val == ReportDigestRun.Status.SENT:
        schedule.last_sent_at = timezone.now()
        schedule.save(update_fields=["last_sent_at", "updated_at"])
    record_security_event(
        request=request, actor=actor, facility=facility, action="reports.digest.sent",
        result="success" if status_val == ReportDigestRun.Status.SENT else "failure",
        resource_type="report_digest", resource_id=schedule.pk, metadata={"recipients": len(recipients)},
    )
    return run
