"""
engine.py
---------
Core VAT computation logic.

The engine takes the three collections of domain objects produced by
loader.py and computes a MonthlyResult.

Computation steps
-----------------
1. Accumulate PeriodTotals by iterating sales and purchase invoices,
   grouping by tax rate and (for purchases) nature.
   Only Type-A sales invoices contribute to the gross debit.
   Type-B invoices are stored in totals for reference but do not
   generate a debit.

2. Sum perceptions and retentions from the adjustments list.

3. Apply the balance carried forward from the previous month.

4. Compute net position:
       net = gross_debit
             - gross_credit
             - perceptions
             - retentions
             - carried_credit_in

5. Determine payable vs. carry-forward:
       if net > 0  → tax_payable = net,  carried_credit_out = 0
       if net <= 0 → tax_payable = 0,    carried_credit_out = abs(net)

6. Optionally reconcile against agency-reported totals (checks within
   the tolerance defined in config/settings.py).

Reconciliation note
-------------------
The tax agency website shows subtotals per rate that must equal the
engine's computed subtotals.  reconcile() compares gross_debit and
gross_credit against agency-supplied values and sets
MonthlyResult.reconciliation_ok.

Usage
-----
    from src.engine import VATEngine

    engine = VATEngine(period="2024-11", carried_credit_in=Decimal("1500.00"))
    result = engine.compute(sales, purchases, adjustments)
    engine.reconcile(result, agency_debit=Decimal("8420.00"),
                              agency_credit=Decimal("3100.00"))
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Optional

from src.models import (
    Adjustment,
    AdjustmentType,
    InvoiceType,
    MonthlyResult,
    PeriodTotals,
    PurchaseInvoice,
    PurchaseNature,
    SalesInvoice,
    TaxRate,
)

logger = logging.getLogger(__name__)

# Tolerance (in currency units) for reconciliation checks.
# Rounding differences of a few cents are acceptable.
_DEFAULT_RECONCILIATION_TOLERANCE = Decimal("0.05")


class VATEngine:
    """
    Stateless-ish engine: one instance per tax period.

    Parameters
    ----------
    period              : 'YYYY-MM' string identifying the tax period
    carried_credit_in   : VAT credit balance brought forward from the
                          previous month (default 0.00)
    reconcile_tolerance : maximum absolute difference allowed when
                          comparing engine totals to agency totals
    """

    def __init__(
        self,
        period: str,
        carried_credit_in: Decimal = Decimal("0.00"),
        reconcile_tolerance: Decimal = _DEFAULT_RECONCILIATION_TOLERANCE,
    ) -> None:
        self.period               = period
        self.carried_credit_in    = carried_credit_in
        self.reconcile_tolerance  = reconcile_tolerance

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def compute(
        self,
        sales: list[SalesInvoice],
        purchases: list[PurchaseInvoice],
        adjustments: list[Adjustment],
    ) -> MonthlyResult:
        """
        Run the full VAT computation and return a MonthlyResult.

        Parameters
        ----------
        sales       : list from loader.load_sales()
        purchases   : list from loader.load_purchases()
        adjustments : list from loader.load_adjustments() (may be empty)

        Returns
        -------
        MonthlyResult with all totals populated; reconciliation fields
        are None until reconcile() is called.
        """
        totals = self._accumulate_totals(sales, purchases)

        gross_debit  = self._compute_gross_debit(totals)
        gross_credit = self._compute_gross_credit(totals)

        perceptions, retentions = self._sum_adjustments(adjustments)
        totals.total_perceptions = perceptions
        totals.total_retentions  = retentions

        net = (
            gross_debit
            - gross_credit
            - perceptions
            - retentions
            - self.carried_credit_in
        )

        if net > Decimal("0"):
            tax_payable        = net
            carried_credit_out = Decimal("0")
        else:
            tax_payable        = Decimal("0")
            carried_credit_out = abs(net)

        result = MonthlyResult(
            period              = self.period,
            totals              = totals,
            gross_debit         = gross_debit,
            gross_credit        = gross_credit,
            perceptions_applied = perceptions,
            retentions_applied  = retentions,
            carried_credit_in   = self.carried_credit_in,
            net_position        = net,
            carried_credit_out  = carried_credit_out,
            tax_payable         = tax_payable,
        )

        logger.info(
            "Period %s | debit=%s credit=%s perceptions=%s retentions=%s "
            "carry_in=%s net=%s payable=%s carry_out=%s",
            self.period,
            gross_debit, gross_credit,
            perceptions, retentions,
            self.carried_credit_in,
            net, tax_payable, carried_credit_out,
        )
        return result

    def reconcile(
        self,
        result: MonthlyResult,
        agency_debit: Optional[Decimal] = None,
        agency_credit: Optional[Decimal] = None,
    ) -> MonthlyResult:
        """
        Compare computed totals to agency-reported totals.

        Sets result.agency_debit_check, result.agency_credit_check, and
        result.reconciliation_ok.  Returns the mutated result for chaining.

        A reconciliation passes when both debit and credit differences are
        within self.reconcile_tolerance.
        """
        result.agency_debit_check  = agency_debit
        result.agency_credit_check = agency_credit

        if agency_debit is None and agency_credit is None:
            result.reconciliation_ok = None
            return result

        debit_ok  = True
        credit_ok = True

        if agency_debit is not None:
            diff = abs(result.gross_debit - agency_debit)
            if diff > self.reconcile_tolerance:
                logger.warning(
                    "Reconciliation FAILED: gross_debit %s != agency %s (diff %s)",
                    result.gross_debit, agency_debit, diff,
                )
                debit_ok = False
            else:
                logger.info(
                    "Reconciliation OK: gross_debit %s ~ agency %s",
                    result.gross_debit, agency_debit,
                )

        if agency_credit is not None:
            diff = abs(result.gross_credit - agency_credit)
            if diff > self.reconcile_tolerance:
                logger.warning(
                    "Reconciliation FAILED: gross_credit %s != agency %s (diff %s)",
                    result.gross_credit, agency_credit, diff,
                )
                credit_ok = False
            else:
                logger.info(
                    "Reconciliation OK: gross_credit %s ~ agency %s",
                    result.gross_credit, agency_credit,
                )

        result.reconciliation_ok = debit_ok and credit_ok
        return result

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _accumulate_totals(
        sales: list[SalesInvoice],
        purchases: list[PurchaseInvoice],
    ) -> PeriodTotals:
        """
        Iterate invoices and accumulate subtotals into a PeriodTotals.

        Sales: only InvoiceType.A invoices contribute to debit subtotals.
        Purchases: split by nature (goods / services) and tax rate.
        """
        t = PeriodTotals()

        for inv in sales:
            if inv.invoice_type != InvoiceType.A:
                # Type B: not a VAT debit event under this simplified model.
                continue
            if inv.tax_rate == TaxRate.RATE_21:
                t.sales_net_21   += inv.net_amount
                t.sales_vat_21   += inv.vat_amount
            elif inv.tax_rate == TaxRate.RATE_10_5:
                t.sales_net_10_5  += inv.net_amount
                t.sales_vat_10_5  += inv.vat_amount
            # EXEMPT: no debit

        for inv in purchases:
            if inv.nature == PurchaseNature.GOODS:
                if inv.tax_rate == TaxRate.RATE_21:
                    t.purchases_goods_net_21   += inv.net_amount
                    t.purchases_goods_vat_21   += inv.vat_amount
                elif inv.tax_rate == TaxRate.RATE_10_5:
                    t.purchases_goods_net_10_5 += inv.net_amount
                    t.purchases_goods_vat_10_5 += inv.vat_amount
            elif inv.nature == PurchaseNature.SERVICES:
                if inv.tax_rate == TaxRate.RATE_21:
                    t.purchases_svcs_net_21    += inv.net_amount
                    t.purchases_svcs_vat_21    += inv.vat_amount
                elif inv.tax_rate == TaxRate.RATE_10_5:
                    t.purchases_svcs_net_10_5  += inv.net_amount
                    t.purchases_svcs_vat_10_5  += inv.vat_amount

        return t

    @staticmethod
    def _compute_gross_debit(t: PeriodTotals) -> Decimal:
        """Sum all VAT collected on sales (Type A only)."""
        return t.sales_vat_21 + t.sales_vat_10_5

    @staticmethod
    def _compute_gross_credit(t: PeriodTotals) -> Decimal:
        """Sum all VAT paid on purchases (goods + services, all rates)."""
        return (
            t.purchases_goods_vat_21
            + t.purchases_goods_vat_10_5
            + t.purchases_svcs_vat_21
            + t.purchases_svcs_vat_10_5
        )

    @staticmethod
    def _sum_adjustments(
        adjustments: list[Adjustment],
    ) -> tuple[Decimal, Decimal]:
        """
        Split adjustments into perceptions and retentions totals.

        Returns
        -------
        (total_perceptions, total_retentions) as a tuple of Decimal.
        """
        perceptions = Decimal("0")
        retentions  = Decimal("0")
        for adj in adjustments:
            if adj.adjustment_type == AdjustmentType.PERCEPTION:
                perceptions += adj.amount
            elif adj.adjustment_type == AdjustmentType.RETENTION:
                retentions  += adj.amount
        return perceptions, retentions
