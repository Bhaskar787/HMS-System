from datetime import date

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.billing.models import Invoice, Payer
from apps.billing.selectors import with_balances
from apps.emergency.views import EmergencyView, _any_of
from apps.identity.permissions import require_module
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients

from . import selectors, serializers as s, services
from .models import ClaimLine, InsuranceClaim, InsuranceScheme, PatientPolicy, PreAuthorisation, RemittanceAdvice


class ClaimsView(EmergencyView):
    default_access: tuple = ("claims.read",)

    def codes(self):
        return self.access.get(self.request.method) or self.default_access

    def get_permissions(self):
        return [require_module("claims")(), _any_of(*self.codes())()]

    def handle_exception(self, exc):
        if isinstance(exc, services.ClaimsConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.ClaimsError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, IntegrityError):
            return Response(
                {"detail": "A record with those identifiers already exists or changed concurrently."},
                status=status.HTTP_409_CONFLICT,
            )
        if isinstance(exc, ObjectDoesNotExist):
            exc = NotFound("Not found.")
        return super().handle_exception(exc)

    def patients(self):
        seen = Q(pk__in=[])
        for code in self.codes():
            seen |= Q(pk__in=authorized_patients(self.request, self.facility, (code,)).values("pk"))
        return Patient.objects.filter(seen)

    def seen(self, rows):
        return rows.filter(
            selectors.visible_patients_filter(self.request, self.facility, self.codes()),
            facility=self.facility,
        )


class PayerOptionsView(ClaimsView):
    @extend_schema(responses=s.ClaimsPayerOptionSerializer(many=True))
    def get(self, request):
        rows = Payer.objects.filter(facility=self.facility, is_active=True).order_by("name")
        return Response(s.ClaimsPayerOptionSerializer(rows, many=True).data)


class SchemeListView(ClaimsView):
    access = {"GET": ("claims.read", "claims.configure", "claims.approve"), "POST": ("claims.configure", "claims.approve")}

    @extend_schema(responses=s.InsuranceSchemeSerializer(many=True))
    def get(self, request):
        rows = InsuranceScheme.objects.filter(facility=self.facility).select_related("payer")
        return Response(s.InsuranceSchemeSerializer(rows, many=True).data)

    @extend_schema(request=s.InsuranceSchemeSerializer, responses={201: s.InsuranceSchemeSerializer})
    def post(self, request):
        data = self.valid(s.InsuranceSchemeSerializer)
        row = services.save_scheme(**data, **self.scope())
        return Response(s.InsuranceSchemeSerializer(row).data, status=status.HTTP_201_CREATED)


class SchemeDetailView(ClaimsView):
    access = {"PATCH": ("claims.configure", "claims.approve")}
    http_method_names = ["patch", "options"]

    @extend_schema(request=s.InsuranceSchemeSerializer, responses=s.InsuranceSchemeSerializer)
    def patch(self, request, pk):
        existing = InsuranceScheme.objects.filter(pk=pk, facility=self.facility).first()
        if existing is None:
            raise NotFound("Insurance scheme not found.")
        ser = s.InsuranceSchemeSerializer(existing, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        row = services.save_scheme(
            scheme_id=pk,
            payer_id=d.get("payer_id", existing.payer_id),
            code=d.get("code", existing.code),
            name=d.get("name", existing.name),
            scheme_type=d.get("scheme_type", existing.scheme_type),
            annual_cap=d.get("annual_cap", existing.annual_cap),
            copay_percent=d.get("copay_percent", existing.copay_percent),
            waiting_period_days=d.get("waiting_period_days", existing.waiting_period_days),
            requires_preauth=d.get("requires_preauth", existing.requires_preauth),
            required_documents=d.get("required_documents", existing.required_documents),
            is_active=d.get("is_active", existing.is_active),
            **self.scope(),
        )
        return Response(s.InsuranceSchemeSerializer(row).data)


class PolicyListView(ClaimsView):
    access = {"GET": ("claims.read",), "POST": ("claims.write",)}

    @extend_schema(
        parameters=[OpenApiParameter("patient_id", OpenApiTypes.UUID, required=False)],
        responses=s.PatientPolicySerializer(many=True),
    )
    def get(self, request):
        rows = self.seen(
            PatientPolicy.objects.select_related("patient", "scheme__payer").prefetch_related("eligibility_checks")
        )
        if pid := request.query_params.get("patient_id"):
            rows = rows.filter(patient_id=pid)
        return Response(s.PatientPolicySerializer(rows, many=True).data)

    @extend_schema(request=s.PatientPolicyInputSerializer, responses={201: s.PatientPolicySerializer})
    def post(self, request):
        data = self.valid(s.PatientPolicyInputSerializer)
        if not self.patients().filter(pk=data["patient_id"]).exists():
            raise NotFound("Patient not found.")
        row = services.enroll_policy(**data, **self.scope())
        return Response(s.PatientPolicySerializer(row).data, status=status.HTTP_201_CREATED)


class PolicyDetailView(ClaimsView):
    access = {"GET": ("claims.read",), "PATCH": ("claims.write",)}
    http_method_names = ["get", "patch", "options"]

    @extend_schema(responses=s.PatientPolicySerializer)
    def get(self, request, pk):
        row = self.seen(
            PatientPolicy.objects.select_related("patient", "scheme__payer").prefetch_related("eligibility_checks")
        ).filter(pk=pk).first()
        if row is None:
            raise NotFound("Patient policy not found.")
        return Response(s.PatientPolicySerializer(row).data)

    @extend_schema(request=s.PatientPolicyInputSerializer, responses=s.PatientPolicySerializer)
    def patch(self, request, pk):
        row = self.seen(PatientPolicy.objects.all()).filter(pk=pk).first()
        if row is None:
            raise NotFound("Patient policy not found.")
        ser = s.PatientPolicyInputSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        updated = services.enroll_policy(
            policy_id=pk,
            patient_id=row.patient_id,
            scheme_id=d.get("scheme_id", row.scheme_id),
            policy_number=d.get("policy_number", row.policy_number),
            member_id=d.get("member_id", row.member_id),
            valid_from=d.get("valid_from", row.valid_from),
            valid_to=d.get("valid_to", row.valid_to),
            annual_limit_override=d.get("annual_limit_override", row.annual_limit_override),
            is_active=d.get("is_active", row.is_active),
            notes=d.get("notes", row.notes),
            **self.scope(),
        )
        return Response(s.PatientPolicySerializer(updated).data)


class PolicyEligibilityView(ClaimsView):
    access = {"GET": ("claims.read",), "POST": ("claims.write",)}

    @extend_schema(responses=s.EligibilityCheckSerializer(many=True))
    def get(self, request, pk):
        policy = self.seen(PatientPolicy.objects.all()).filter(pk=pk).first()
        if policy is None:
            raise NotFound("Patient policy not found.")
        rows = policy.eligibility_checks.select_related("created_by__staff_profile")
        return Response(s.EligibilityCheckSerializer(rows, many=True).data)

    @extend_schema(request=s.EligibilityCheckInputSerializer, responses={201: s.EligibilityCheckSerializer})
    def post(self, request, pk):
        policy = self.seen(PatientPolicy.objects.all()).filter(pk=pk).first()
        if policy is None:
            raise NotFound("Patient policy not found.")
        data = self.valid(s.EligibilityCheckInputSerializer)
        row = services.record_eligibility_check(
            policy_id=policy.pk,
            source=data["source"],
            status_choice=data.get("status"),
            available_balance=data.get("available_balance"),
            notes=data.get("notes", ""),
            **self.scope(),
        )
        return Response(s.EligibilityCheckSerializer(row).data, status=status.HTTP_201_CREATED)


class PreAuthorisationListView(ClaimsView):
    access = {"GET": ("claims.read",), "POST": ("claims.write",)}

    @extend_schema(
        parameters=[OpenApiParameter("patient_id", OpenApiTypes.UUID, required=False)],
        responses=s.PreAuthorisationSerializer(many=True),
    )
    def get(self, request):
        rows = self.seen(PreAuthorisation.objects.select_related("patient", "policy__scheme"))
        if pid := request.query_params.get("patient_id"):
            rows = rows.filter(patient_id=pid)
        return Response(s.PreAuthorisationSerializer(rows, many=True).data)

    @extend_schema(request=s.PreAuthorisationCreateSerializer, responses={201: s.PreAuthorisationSerializer})
    def post(self, request):
        data = self.valid(s.PreAuthorisationCreateSerializer)
        if not self.patients().filter(pk=data["patient_id"]).exists():
            raise NotFound("Patient not found.")
        row = services.request_preauth(**data, **self.scope())
        return Response(s.PreAuthorisationSerializer(row).data, status=status.HTTP_201_CREATED)


class PreAuthorisationDecisionView(ClaimsView):
    access = {"POST": ("claims.write", "claims.approve")}

    @extend_schema(request=s.PreAuthorisationDecisionSerializer, responses=s.PreAuthorisationSerializer)
    def post(self, request, pk):
        if not self.seen(PreAuthorisation.objects.all()).filter(pk=pk).exists():
            raise NotFound("Pre-authorisation request not found.")
        data = self.valid(s.PreAuthorisationDecisionSerializer)
        row = services.decide_preauth(preauth_id=pk, **data, **self.scope())
        return Response(s.PreAuthorisationSerializer(row).data)


class EligibleInvoicesView(ClaimsView):
    @extend_schema(
        parameters=[OpenApiParameter("patient_id", OpenApiTypes.UUID, required=False)],
        responses=s.EligibleInvoiceSerializer(many=True),
    )
    def get(self, request):
        claimed_ids = ClaimLine.objects.filter(facility=self.facility).exclude(
            claim__status=InsuranceClaim.Status.REJECTED
        ).values_list("invoice_id", flat=True)
        rows = (
            with_balances(
                self.seen(Invoice.objects.filter(status=Invoice.Status.FINALISED))
                .exclude(pk__in=claimed_ids)
            )
            .select_related("patient")
            .order_by("-finalised_at")
        )
        if pid := request.query_params.get("patient_id"):
            rows = rows.filter(patient_id=pid)
        data = [
            {
                "id": inv.pk,
                "number": inv.number,
                "patient_id": inv.patient_id,
                "patient_name": inv.patient.name,
                "patient_uhid": inv.patient.uhid,
                "total": inv.total,
                "credited": inv.credited,
                "balance": inv.balance,
                "finalised_at": inv.finalised_at,
            }
            for inv in rows[:100]
            if inv.total - inv.credited > 0
        ]
        return Response(s.EligibleInvoiceSerializer(data, many=True).data)


class ClaimListView(ClaimsView):
    access = {"GET": ("claims.read",), "POST": ("claims.write",)}

    def _qs(self):
        return self.seen(
            InsuranceClaim.objects.select_related("patient", "policy__scheme__payer")
            .prefetch_related("lines__invoice", "documents", "events__created_by__staff_profile")
        )

    @extend_schema(
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR, required=False),
            OpenApiParameter("patient_id", OpenApiTypes.UUID, required=False),
        ],
        responses=s.InsuranceClaimSerializer(many=True),
    )
    def get(self, request):
        rows = self._qs()
        if st := request.query_params.get("status"):
            rows = rows.filter(status=st)
        if pid := request.query_params.get("patient_id"):
            rows = rows.filter(patient_id=pid)
        return Response(s.InsuranceClaimSerializer(rows[:100], many=True).data)

    @extend_schema(request=s.ClaimCreateSerializer, responses={201: s.InsuranceClaimSerializer})
    def post(self, request):
        data = self.valid(s.ClaimCreateSerializer)
        if not self.patients().filter(pk=data["patient_id"]).exists():
            raise NotFound("Patient not found.")
        row = services.create_claim(**data, **self.scope())
        fresh = self._qs().get(pk=row.pk)
        return Response(s.InsuranceClaimSerializer(fresh).data, status=status.HTTP_201_CREATED)


class ClaimDetailView(ClaimsView):
    @extend_schema(responses=s.InsuranceClaimSerializer)
    def get(self, request, pk):
        row = (
            self.seen(
                InsuranceClaim.objects.select_related("patient", "policy__scheme__payer")
                .prefetch_related("lines__invoice", "documents", "events__created_by__staff_profile")
            )
            .filter(pk=pk)
            .first()
        )
        if row is None:
            raise NotFound("Insurance claim not found.")
        return Response(s.InsuranceClaimSerializer(row).data)


class ClaimDocumentAddView(ClaimsView):
    access = {"POST": ("claims.write",)}

    @extend_schema(request=s.ClaimDocumentInputSerializer, responses={201: s.ClaimDocumentSerializer})
    def post(self, request, pk):
        if not self.seen(InsuranceClaim.objects.all()).filter(pk=pk).exists():
            raise NotFound("Insurance claim not found.")
        data = self.valid(s.ClaimDocumentInputSerializer)
        doc = services.add_claim_document(claim_id=pk, **data, **self.scope())
        return Response(s.ClaimDocumentSerializer(doc).data, status=status.HTTP_201_CREATED)


class ClaimSubmitView(ClaimsView):
    access = {"POST": ("claims.write",)}

    @extend_schema(request=s.ClaimNoteSerializer, responses=s.InsuranceClaimSerializer)
    def post(self, request, pk):
        if not self.seen(InsuranceClaim.objects.all()).filter(pk=pk).exists():
            raise NotFound("Insurance claim not found.")
        data = self.valid(s.ClaimNoteSerializer)
        row = services.submit_claim(claim_id=pk, note=data["note"], **self.scope())
        fresh = InsuranceClaim.objects.select_related("patient", "policy__scheme__payer").prefetch_related(
            "lines__invoice", "documents", "events__created_by__staff_profile"
        ).get(pk=row.pk)
        return Response(s.InsuranceClaimSerializer(fresh).data)


class ClaimAdjudicateView(ClaimsView):
    access = {"POST": ("claims.write", "claims.approve")}

    @extend_schema(request=s.ClaimAdjudicateSerializer, responses=s.InsuranceClaimSerializer)
    def post(self, request, pk):
        if not self.seen(InsuranceClaim.objects.all()).filter(pk=pk).exists():
            raise NotFound("Insurance claim not found.")
        data = self.valid(s.ClaimAdjudicateSerializer)
        row = services.adjudicate_claim(claim_id=pk, **data, **self.scope())
        fresh = InsuranceClaim.objects.select_related("patient", "policy__scheme__payer").prefetch_related(
            "lines__invoice", "documents", "events__created_by__staff_profile"
        ).get(pk=row.pk)
        return Response(s.InsuranceClaimSerializer(fresh).data)


class ClaimAppealView(ClaimsView):
    access = {"POST": ("claims.write",)}

    @extend_schema(request=s.ClaimNoteSerializer, responses=s.InsuranceClaimSerializer)
    def post(self, request, pk):
        if not self.seen(InsuranceClaim.objects.all()).filter(pk=pk).exists():
            raise NotFound("Insurance claim not found.")
        data = self.valid(s.ClaimNoteSerializer)
        row = services.appeal_claim(claim_id=pk, note=data["note"], **self.scope())
        fresh = InsuranceClaim.objects.select_related("patient", "policy__scheme__payer").prefetch_related(
            "lines__invoice", "documents", "events__created_by__staff_profile"
        ).get(pk=row.pk)
        return Response(s.InsuranceClaimSerializer(fresh).data)


class RemittanceListView(ClaimsView):
    access = {"GET": ("claims.read",), "POST": ("claims.write", "claims.approve")}

    @extend_schema(responses=s.RemittanceAdviceSerializer(many=True))
    def get(self, request):
        rows = (
            RemittanceAdvice.objects.filter(facility=self.facility)
            .select_related("payer")
            .prefetch_related("allocations__claim", "allocations__invoice", "allocations__billing_receipt")
        )
        return Response(s.RemittanceAdviceSerializer(rows[:100], many=True).data)

    @extend_schema(request=s.RemittanceCreateSerializer, responses={201: s.RemittanceAdviceSerializer})
    def post(self, request):
        data = self.valid(s.RemittanceCreateSerializer)
        claim_ids = [a["claim_id"] for a in data["allocations"]]
        if self.seen(InsuranceClaim.objects.filter(pk__in=claim_ids)).count() != len(set(claim_ids)):
            raise NotFound("One or more claims were not found.")
        advice = services.record_remittance(**data, **self.scope())
        fresh = (
            RemittanceAdvice.objects.select_related("payer")
            .prefetch_related("allocations__claim", "allocations__invoice", "allocations__billing_receipt")
            .get(pk=advice.pk)
        )
        return Response(s.RemittanceAdviceSerializer(fresh).data, status=status.HTTP_201_CREATED)


class PayerAgeingView(ClaimsView):
    @extend_schema(
        parameters=[OpenApiParameter("as_of", OpenApiTypes.DATE, required=False)],
        responses=s.PayerAgeingSerializer,
    )
    def get(self, request):
        raw = request.query_params.get("as_of")
        as_of = None
        if raw:
            try:
                as_of = date.fromisoformat(raw)
            except ValueError as exc:
                raise ValidationError({"as_of": "Enter a valid YYYY-MM-DD date."}) from exc
        return Response(selectors.payer_ar_ageing(self.facility, as_of=as_of))
