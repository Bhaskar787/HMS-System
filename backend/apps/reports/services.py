import csv
import io
from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.core.services import next_number
from apps.stores.services import current_bs_fiscal_year

from .models import Dhis2FacilityConfig, HmisExport, HmisIndicatorMapping
from .selectors import hmis_metric_counts


class ReportsError(ValidationError):
    def __str__(self):
        return " ".join(self.messages)


@transaction.atomic
def save_dhis2_config(*, facility, org_unit_code: str, org_unit_name: str = "", data_set_code: str = "",
                      is_active: bool = True, user, request=None) -> Dhis2FacilityConfig:
    code = (org_unit_code or "").strip()
    if not code:
        raise ReportsError("DHIS2 organisation unit code is required.")
    config, _ = Dhis2FacilityConfig.objects.update_or_create(
        facility=facility,
        defaults={
            "tenant": facility.tenant,
            "org_unit_code": code,
            "org_unit_name": (org_unit_name or "").strip(),
            "data_set_code": (data_set_code or "").strip(),
            "is_active": is_active,
            "created_by": user,
        },
    )
    record_security_event(
        request=request, actor=user, facility=facility, action="reports.dhis2_config.saved",
        result="success", resource_type="dhis2_config", resource_id=config.pk, metadata={"org_unit_code": code},
    )
    return config


@transaction.atomic
def save_indicator_mapping(*, facility, indicator_key: str, data_element_code: str,
                           category_option_combo: str = "", display_name: str = "",
                           is_active: bool = True, mapping_id=None, user, request=None) -> HmisIndicatorMapping:
    de_code = (data_element_code or "").strip()
    if not de_code:
        raise ReportsError("DHIS2 dataElement code is required.")
    if mapping_id is not None:
        mapping = HmisIndicatorMapping.objects.select_for_update().filter(pk=mapping_id, facility=facility).first()
        if mapping is None:
            raise ReportsError("Indicator mapping not found.")
        mapping.data_element_code = de_code
        mapping.category_option_combo = (category_option_combo or "").strip()
        if display_name.strip():
            mapping.display_name = display_name.strip()
        mapping.is_active = is_active
        mapping.save()
    else:
        if indicator_key not in HmisIndicatorMapping.MetricKey.values:
            raise ReportsError("Select a valid hospital metric key.")
        label = (display_name or dict(HmisIndicatorMapping.MetricKey.choices)[indicator_key]).strip()
        mapping, _ = HmisIndicatorMapping.objects.update_or_create(
            facility=facility,
            indicator_key=indicator_key,
            defaults={
                "tenant": facility.tenant,
                "data_element_code": de_code,
                "category_option_combo": (category_option_combo or "").strip(),
                "display_name": label,
                "is_active": is_active,
                "created_by": user,
            },
        )
    record_security_event(
        request=request, actor=user, facility=facility, action="reports.hmis_mapping.saved",
        result="success", resource_type="hmis_mapping", resource_id=mapping.pk,
        metadata={"indicator_key": mapping.indicator_key, "data_element_code": de_code},
    )
    return mapping


@transaction.atomic
def generate_hmis_export(*, facility, period: str, period_start: date, period_end: date, user, request=None) -> HmisExport:
    period_s = (period or "").strip()
    if not period_s:
        raise ReportsError("Reporting period is required (e.g. 208304 or 2026-12).")
    if period_end < period_start:
        raise ReportsError("Period end date cannot be before period start date.")
    config = Dhis2FacilityConfig.objects.filter(facility=facility, is_active=True).first()
    if config is None:
        raise ReportsError("Configure the facility's DHIS2 orgUnit code before generating an HMIS export.")
    mappings = list(HmisIndicatorMapping.objects.filter(facility=facility, is_active=True).order_by("indicator_key"))
    counts = hmis_metric_counts(facility, period_start, period_end)
    data_values = []
    for mapping in mappings:
        entry = {
            "dataElement": mapping.data_element_code,
            "value": counts.get(mapping.indicator_key, 0),
        }
        if mapping.category_option_combo:
            entry["categoryOptionCombo"] = mapping.category_option_combo
        data_values.append(entry)
    payload = {
        "dataSet": config.data_set_code or None,
        "completeDate": timezone.localdate().isoformat(),
        "period": period_s,
        "orgUnit": config.org_unit_code,
        "dataValues": data_values,
    }
    fy = current_bs_fiscal_year(period_start)
    seq = next_number(facility.code, "HMIS", fy)
    export_number = f"HMIS/{fy}/{seq:05d}"
    row = HmisExport.objects.create(
        facility=facility,
        export_number=export_number,
        fiscal_year=fy,
        period=period_s,
        period_start=period_start,
        period_end=period_end,
        org_unit_code=config.org_unit_code,
        data_set_code=config.data_set_code,
        counts_json=counts,
        payload_json=payload,
        created_by=user,
    )
    record_security_event(
        request=request, actor=user, facility=facility, action="reports.hmis_export.generated",
        result="success", resource_type="hmis_export", resource_id=row.pk,
        metadata={"export_number": export_number, "period": period_s, "indicators": len(data_values)},
    )
    return row


def export_to_csv(export: HmisExport) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["export_number", "period", "org_unit", "data_set", "data_element", "category_option_combo", "value"])
    data_values = export.payload_json.get("dataValues", [])
    if data_values:
        for item in data_values:
            writer.writerow([
                export.export_number,
                export.period,
                export.org_unit_code,
                export.data_set_code,
                item.get("dataElement", ""),
                item.get("categoryOptionCombo", ""),
                item.get("value", 0),
            ])
    else:
        for key, value in export.counts_json.items():
            writer.writerow([export.export_number, export.period, export.org_unit_code, export.data_set_code, key, "", value])
    return buf.getvalue()
