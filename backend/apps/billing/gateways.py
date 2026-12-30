"""Where online payment providers will plug in. None is connected: no credentials exist here
and nothing calls the network.

An adapter verifies a payment with its provider, then books it with
cashdesk.take_payment(at_counter=False, key=<provider's transaction id>), whose key makes a
repeated notification harmless. An adapter never trusts an amount sent by a browser."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from .base import BillingError


@dataclass(frozen=True)
class VerifiedPayment:
    transaction_id: str
    amount: Decimal
    invoice_number: str


class PaymentGateway(ABC):
    code: str
    name: str
    is_enabled: bool = False

    @abstractmethod
    def start(self, *, invoice, amount: Decimal) -> str:
        """Begin a payment and return the address the payer is sent to."""

    @abstractmethod
    def verify(self, *, payload: dict) -> VerifiedPayment:
        """Ask the provider whether this payment really happened."""


class DisabledGateway(PaymentGateway):
    def __init__(self, code, name):
        self.code, self.name = code, name

    def _refuse(self):
        raise BillingError(f"{self.name} is not connected. Take the payment at the counter.")

    def start(self, *, invoice, amount):
        self._refuse()

    def verify(self, *, payload):
        self._refuse()


GATEWAYS: dict[str, PaymentGateway] = {
    row.code: row for row in (DisabledGateway("esewa", "eSewa"), DisabledGateway("khalti", "Khalti"), DisabledGateway("fonepay", "Fonepay"))}
