"""
models.py
---------
Typed dataclasses for all domain objects in the VAT engine.

Domain rules modelled here:
  - SalesInvoice: issued to customers; classified by type (A / B) and tax rate.
      Type A  → full VAT liability (21 % or 10.5 %)
      Type B  → exempt / special regime; still stored for completeness.
  - PurchaseInvoice: received from suppliers; classified by nature (goods /
      services) and tax rate.  Tax is a *credit* against the sales debit.
  - Adjustment: an optional perception or retention entry from the third CSV.
      Perception → collected in advance by the supplier; reduces final debit.
      Retention  → withheld from a payment to a supplier; reduces final credit.
  - MonthlyResult: the aggregated totals produced by the engine for a single
      tax period.
  - RecordDiff: one line in the manual-edit comparison report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Optional


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class InvoiceType(str, Enum):
    """Sales-invoice classification as reported to the tax agency."""
    A = "A"
    B = "B"


class TaxRate(str, Enum):
    """Supported VAT rates expressed as percentage strings."""
    RATE_21   = "21"
    RATE_10_5 = "10.5"
    EXEMPT    = "0"


class PurchaseNature(str, Enum):
    """Whether a purchase invoice is for goods or services."""
    GOODS    = "goods"
    SERVICES = "services"


class AdjustmentType(str, Enum):
    """
    Perception  → advance VAT collected by the supplier on behalf of the
                  agency; treated as an additional debit offset.
    Retention   → VAT withheld from a supplier payment; reduces the net
                  credit claimable this period.
    """
    PERCEPTION = "perception"
    RETENTION  = "retention"


class DiffAction(str, Enum):
    """The kind of manual change detected when comparing snapshots."""
    ADDED    = "added"
    DELETED  = "deleted"
    MODIFIED = "modified"


# ---------------------------------------------------------------------------
# Core invoice dataclasses
# ---------------------------------------------------------------------------

@dataclass
class SalesInvoice:
    """
    One row from the sales CSV.

    Attributes
    ----------
    invoice_id      : unique identifier (e.g. 'FA-0001')
    date            : ISO-8601 date string ('YYYY-MM-DD')
    customer_name   : free-text name of the buyer
    customer_tax_id : CUIT / VAT registration number of the buyer
    invoice_type    : InvoiceType.A or InvoiceType.B
    tax_rate        : one of the TaxRate enum values
    net_amount      : taxable base (before VAT), Decimal
    vat_amount      : VAT portion, Decimal; must equal net_amount * tax_rate
    total_amount    : net_amount + vat_amount, Decimal
    notes           : optional free-text field
    """
    invoice_id      : str
    date            : str
    customer_name   : str
    customer_tax_id : str
    invoice_type    : InvoiceType
    tax_rate        : TaxRate
    net_amount      : Decimal
    vat_amount      : Decimal
    total_amount    : Decimal
    notes           : str = ""

    def validate(self) -> list[str]:
        """
        Returns a list of validation error messages (empty = valid).
        Checks:
          - vat_amount consistency with net_amount * tax_rate
          - total_amount = net_amount + vat_amount
          - net_amount >= 0
        """
        errors: list[str] = []
        rate = Decimal(self.tax_rate.value) / Decimal("100")
        expected_vat = (self.net_amount * rate).quantize(Decimal("0.01"))
        if abs(self.vat_amount - expected_vat) > Decimal("0.02"):
            errors.append(
                f"{self.invoice_id}: vat_amount {self.vat_amount} "
                f"does not match net_amount {self.net_amount} × {self.tax_rate.value}% "
                f"(expected ≈ {expected_vat})"
            )
        expected_total = self.net_amount + self.vat_amount
        if abs(self.total_amount - expected_total) > Decimal("0.02"):
            errors.append(
                f"{self.invoice_id}: total_amount {self.total_amount} "
                f"!= net + vat ({expected_total})"
            )
        if self.net_amount < Decimal("0"):
            errors.append(f"{self.invoice_id}: net_amount is negative")
        return errors


@dataclass
class PurchaseInvoice:
    """
    One row from the purchases CSV.

    Attributes
    ----------
    invoice_id      : unique identifier (e.g. 'FC-0001')
    date            : ISO-8601 date string
    supplier_name   : free-text name of the seller
    supplier_tax_id : CUIT / VAT registration number of the seller
    nature          : PurchaseNature (goods or services)
    tax_rate        : one of the TaxRate enum values
    net_amount      : taxable base, Decimal
    vat_amount      : VAT credit amount, Decimal
    total_amount    : net_amount + vat_amount, Decimal
    notes           : optional free-text field
    """
    invoice_id      : str
    date            : str
    supplier_name   : str
    supplier_tax_id : str
    nature          : PurchaseNature
    tax_rate        : TaxRate
    net_amount      : Decimal
    vat_amount      : Decimal
    total_amount    : Decimal
    notes           : str = ""

    def validate(self) -> list[str]:
        """Same cross-field checks as SalesInvoice."""
        errors: list[str] = []
        rate = Decimal(self.tax_rate.value) / Decimal("100")
        expected_vat = (self.net_amount * rate).quantize(Decimal("0.01"))
        if abs(self.vat_amount - expected_vat) > Decimal("0.02"):
            errors.append(
                f"{self.invoice_id}: vat_amount {self.vat_amount} "
                f"does not match net {self.net_amount} × {self.tax_rate.value}% "
                f"(expected ≈ {expected_vat})"
            )
        expected_total = self.net_amount + self.vat_amount
        if abs(self.total_amount - expected_total) > Decimal("0.02"):
            errors.append(
                f"{self.invoice_id}: total_amount {self.total_amount} "
                f"!= net + vat ({expected_total})"
            )
        if self.net_amount < Decimal("0"):
            errors.append(f"{self.invoice_id}: net_amount is negative")
        return errors


@dataclass
class Adjustment:
    """
    One row from the optional perceptions/retentions CSV.

    Attributes
    ----------
    adjustment_id   : unique identifier (e.g. 'PER-0001')
    date            : ISO-8601 date string
    counterpart_name: name of the agency or company that issued it
    counterpart_tax_id: their CUIT
    adjustment_type : AdjustmentType (perception or retention)
    tax_rate        : rate that generated the adjustment
    amount          : the actual VAT adjustment amount (always positive), Decimal
    notes           : optional free-text
    """
    adjustment_id      : str
    date               : str
    counterpart_name   : str
    counterpart_tax_id : str
    adjustment_type    : AdjustmentType
    tax_rate           : TaxRate
    amount             : Decimal
    notes              : str = ""

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.amount <= Decimal("0"):
            errors.append(f"{self.adjustment_id}: amount must be positive, got {self.amount}")
        return errors


# ---------------------------------------------------------------------------
# Aggregated result for one tax period
# ---------------------------------------------------------------------------

@dataclass
class PeriodTotals:
    """
    Subtotals broken down by tax rate, used inside MonthlyResult.
    All amounts are Decimal.
    """
    # Sales (debit side)
    sales_net_21        : Decimal = field(default_factory=lambda: Decimal("0"))
    sales_vat_21        : Decimal = field(default_factory=lambda: Decimal("0"))
    sales_net_10_5      : Decimal = field(default_factory=lambda: Decimal("0"))
    sales_vat_10_5      : Decimal = field(default_factory=lambda: Decimal("0"))

    # Purchases – goods (credit side)
    purchases_goods_net_21    : Decimal = field(default_factory=lambda: Decimal("0"))
    purchases_goods_vat_21    : Decimal = field(default_factory=lambda: Decimal("0"))
    purchases_goods_net_10_5  : Decimal = field(default_factory=lambda: Decimal("0"))
    purchases_goods_vat_10_5  : Decimal = field(default_factory=lambda: Decimal("0"))

    # Purchases – services (credit side)
    purchases_svcs_net_21     : Decimal = field(default_factory=lambda: Decimal("0"))
    purchases_svcs_vat_21     : Decimal = field(default_factory=lambda: Decimal("0"))
    purchases_svcs_net_10_5   : Decimal = field(default_factory=lambda: Decimal("0"))
    purchases_svcs_vat_10_5   : Decimal = field(default_factory=lambda: Decimal("0"))

    # Adjustments
    total_perceptions   : Decimal = field(default_factory=lambda: Decimal("0"))
    total_retentions    : Decimal = field(default_factory=lambda: Decimal("0"))


@dataclass
class MonthlyResult:
    """
    Final computed result for a calendar month.

    Attributes
    ----------
    period              : 'YYYY-MM' string
    totals              : PeriodTotals breakdown
    gross_debit         : total VAT charged on sales (sum of vat_amount on Type A)
    gross_credit        : total VAT paid on purchases (all natures)
    perceptions_applied : total perceptions from adjustments CSV
    retentions_applied  : total retentions from adjustments CSV
    carried_credit_in   : credit balance brought forward from prior month
    net_position        : positive = debit owed; negative = credit carried forward
                          formula: gross_debit - gross_credit
                                   - perceptions_applied - retentions_applied
                                   - carried_credit_in
    carried_credit_out  : credit to carry into next month (= abs(net_position)
                          when net_position < 0, else 0)
    tax_payable         : amount actually due (= net_position when > 0, else 0)
    agency_debit_check  : agency-reported debit total (for reconciliation)
    agency_credit_check : agency-reported credit total (for reconciliation)
    reconciliation_ok   : True when computed totals match agency totals within
                          the configured tolerance
    """
    period               : str
    totals               : PeriodTotals
    gross_debit          : Decimal
    gross_credit         : Decimal
    perceptions_applied  : Decimal
    retentions_applied   : Decimal
    carried_credit_in    : Decimal
    net_position         : Decimal
    carried_credit_out   : Decimal
    tax_payable          : Decimal
    agency_debit_check   : Optional[Decimal] = None
    agency_credit_check  : Optional[Decimal] = None
    reconciliation_ok    : Optional[bool]    = None


# ---------------------------------------------------------------------------
# Manual-edit tracking
# ---------------------------------------------------------------------------

@dataclass
class RecordDiff:
    """
    Represents a single discrepancy between the original CSV snapshot and
    the working copy that the user manually edited.

    Attributes
    ----------
    source          : 'sales', 'purchases', or 'adjustments'
    record_id       : the invoice_id / adjustment_id of the affected record
    action          : DiffAction (added / deleted / modified)
    field_name      : for MODIFIED diffs, the name of the changed field;
                      None for ADDED / DELETED rows
    original_value  : value in the original CSV (None for ADDED rows)
    new_value       : value in the working copy (None for DELETED rows)
    website_instruction: human-readable instruction for reproducing this
                      change on the tax agency's website
    """
    source              : str
    record_id           : str
    action              : DiffAction
    field_name          : Optional[str]
    original_value      : Optional[str]
    new_value           : Optional[str]
    website_instruction : str = ""
