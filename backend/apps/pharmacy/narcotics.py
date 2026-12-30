"""Controlled drugs: the register, the second person, daily counts and corrections."""
from decimal import Decimal

from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import Throttled
from rest_framework.throttling import SimpleRateThrottle

from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled
from apps.identity.access import user_has_scoped_permission
from apps.identity.selectors import active_role_assignments
from apps.identity.sessions import account_eligible
from apps.stores.models import InventoryItem, StockLedger
from apps.stores.services import adjust_stock

from .models import ControlledDrugCount, ControlledDrugRegister

WITNESS = "narcotics.witness"


class _WitnessThrottle(SimpleRateThrottle):
    """Same limit as other password checks, per desk and witness account."""

    scope = "password_credential"

    def get_cache_key(self, request, view):
        username = str(request.data["witness"]["username"]).strip().lower()[:150]
        return self.cache_format % {"scope": "narcotics_witness", "ident": f"{self.get_ident(request)}:{username}"}


def _may_witness(user, facility) -> bool:
    """Ward nurses and doctors hold their role in a department, not at the pharmacy desk, so any
    of their own current assignments at this facility counts."""
    departments = {row.department for row in active_role_assignments(user).filter(facility=facility).select_related("department")}
    return any(user_has_scoped_permission(user, WITNESS, facility=facility, department=department) for department in departments)


def verify_witness(request, facility, credentials):
    """The second person signs with their own username and password. Call before opening a
    transaction, so that a refused attempt stays in the security log."""
    if not credentials:
        return None
    if not is_module_enabled(facility, "narcotics"):
        raise ValidationError("Controlled drugs cannot be dispensed or returned while the narcotics module is off.")
    throttle = _WitnessThrottle()
    if not throttle.allow_request(request, None):
        raise Throttled(wait=throttle.wait())
    witness = authenticate(request=request, username=credentials["username"], password=credentials["password"])
    problem = ""
    if witness is None or not account_eligible(witness, "staff") or witness.must_change_password:
        problem = "The witness username or password is not correct."
    elif witness.pk == request.user.pk:
        problem = "The witness must be a different person."
    elif not _may_witness(witness, facility):
        problem = "This person is not authorised to witness controlled drugs here."
    record_security_event(
        request=request, actor=request.user, facility=facility, action="narcotics.witness.verified",
        result="failure" if problem else "success", resource_type="user", resource_id=witness.pk if witness else "",
    )
    if problem:
        raise ValidationError(problem)
    return witness


def require_two_people(actor, witness):
    if witness is None:
        raise ValidationError("A controlled drug needs a second authorised person to sign as witness.")
    if actor is None or witness.pk == actor.pk:
        raise ValidationError("The witness must be a different person.")


def lock_controlled_item(facility, item_id) -> InventoryItem:
    # NO KEY: a goods receipt inserting a batch of this item does not have to wait.
    item = InventoryItem.objects.select_for_update(no_key=True).get(pk=item_id, facility=facility)
    if not item.is_narcotic:
        raise ValidationError(f"{item.name} is not a controlled drug.")
    return item


def book_balance(store, item) -> Decimal:
    return StockLedger.objects.filter(store=store, item=item).aggregate(total=Sum("qty_delta"))["total"] or Decimal("0.00")


def _append(*, facility, store, item, batch, entry_type, quantity, qty_delta, reference, reason, actor, ledger_entry=None, context):
    last = ControlledDrugRegister.objects.filter(store=store, item=item).order_by("-sequence").first()
    # The first entry opens with whatever stock was there before the register existed.
    before = last.balance_after if last else book_balance(store, item) - qty_delta
    return ControlledDrugRegister.objects.create(
        facility=facility, store=store, item=item, batch=batch, sequence=last.sequence + 1 if last else 1,
        entry_type=entry_type, quantity=quantity, qty_delta=qty_delta, balance_before=before,
        balance_after=before + qty_delta, ledger_entry=ledger_entry, reference=reference, reason=reason,
        created_by=actor, witness=context.get("witness"), patient=context.get("patient"),
        prescription=context.get("prescription"), prescriber=context.get("prescriber", ""),
    )


@transaction.atomic
def register_movement(entry: StockLedger):
    """Called for every saved stock ledger row of a controlled drug (see signals)."""
    item = lock_controlled_item(entry.facility, entry.item_id)
    return _append(
        facility=entry.facility, store=entry.store, item=item, batch=entry.batch, entry_type=entry.movement_type,
        quantity=abs(entry.qty_delta), qty_delta=entry.qty_delta, reference=entry.reference_id, reason=entry.reason,
        actor=entry.created_by, ledger_entry=entry, context=getattr(entry, "controlled_context", {}),
    )


@transaction.atomic
def register_return_for_destruction(*, line, quantity, reference, reason, actor, context):
    """Came back but may not be used again: written down, never added to the usable balance."""
    item = lock_controlled_item(line.facility, line.item_id)
    return _append(
        facility=line.facility, store=line.dispense.store, item=item, batch=line.batch,
        entry_type=ControlledDrugRegister.RETURN_DESTROY, quantity=quantity, qty_delta=Decimal("0.00"),
        reference=reference, reason=reason, actor=actor, context=context,
    )


@transaction.atomic
def record_count(*, facility, store, item_id, counted_quantity: Decimal, note: str, actor, witness, request=None):
    require_two_people(actor, witness)
    item = lock_controlled_item(facility, item_id)  # nothing moves while the balance is read
    book = book_balance(store, item)
    difference = counted_quantity - book
    if difference and not note.strip():
        raise ValidationError(
            f"The register says {book} {item.issue_unit} and the count is {counted_quantity}. Write what was found and who was told."
        )
    row = ControlledDrugCount.objects.create(
        facility=facility, store=store, item=item, counted_on=timezone.localdate(), book_balance=book,
        counted_quantity=counted_quantity, difference=difference, discrepancy_note=note.strip(),
        created_by=actor, witness=witness,
    )
    record_security_event(
        request=request, actor=actor, facility=facility,
        action="narcotics.count.discrepancy" if difference else "narcotics.count.recorded", result="success",
        resource_type="controlled_count", resource_id=row.pk,
        metadata={"store": store.code, "sku": item.sku, "difference": str(difference), "witness_id": witness.pk},
    )
    return row


@transaction.atomic
def adjust_controlled_stock(*, facility, store, item, batch, qty_delta: Decimal, reason: str, actor, witness, request=None):
    """Correct the stock after an investigated discrepancy. The original entries stay."""
    require_two_people(actor, witness)
    if not item.is_narcotic:
        raise ValidationError(f"{item.name} is not a controlled drug. Adjust it in Stores.")
    return adjust_stock(
        facility=facility, store=store, item=item, batch=batch, qty_delta=qty_delta, reason=reason, actor=actor,
        request=request, controlled={"witness": witness},
    )
