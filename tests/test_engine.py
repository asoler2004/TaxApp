"""
tests/test_engine.py
--------------------
Smoke tests for the VAT engine core logic.

Run with:
    python -m pytest vat_engine/tests/ -v
  or from inside vat_engine/:
    python -m pytest tests/ -v
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

# Ensure src/ is on the path when tests are run from vat_engine/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.engine import VATEngine
from src.models import (
    Adjustment,
    AdjustmentType,
    InvoiceType,
    PurchaseInvoice,
    PurchaseNature,
    SalesInvoice,
    TaxRate,
)


# ---------------------------------------------------------------------------
# Fixtures (plain functions; replace with pytest fixtures when needed)
# ---------------------------------------------------------------------------

def _make_sales() -> list[SalesInvoice]:
    return [
        SalesInvoice(
            invoice_id="FA-001", date="2024-11-01",
            customer_name="Client A", customer_tax_id="30-11111111-1",
            invoice_type=InvoiceType.A, tax_rate=TaxRate.RATE_21,
            net_amount=Decimal("100000.00"),
            vat_amount=Decimal("21000.00"),
            total_amount=Decimal("121000.00"),
        ),
        SalesInvoice(
            invoice_id="FA-002", date="2024-11-05",
            customer_name="Client B", customer_tax_id="30-22222222-2",
            invoice_type=InvoiceType.A, tax_rate=TaxRate.RATE_10_5,
            net_amount=Decimal("20000.00"),
            vat_amount=Decimal("2100.00"),
            total_amount=Decimal("22100.00"),
        ),
        # Type B — should NOT contribute to gross debit
        SalesInvoice(
            invoice_id="FB-001", date="2024-11-10",
            customer_name="Client C", customer_tax_id="30-33333333-3",
            invoice_type=InvoiceType.B, tax_rate=TaxRate.EXEMPT,
            net_amount=Decimal("5000.00"),
            vat_amount=Decimal("0.00"),
            total_amount=Decimal("5000.00"),
        ),
    ]


def _make_purchases() -> list[PurchaseInvoice]:
    return [
        PurchaseInvoice(
            invoice_id="FC-001", date="2024-11-02",
            supplier_name="Supplier A", supplier_tax_id="30-44444444-4",
            nature=PurchaseNature.GOODS, tax_rate=TaxRate.RATE_21,
            net_amount=Decimal("40000.00"),
            vat_amount=Decimal("8400.00"),
            total_amount=Decimal("48400.00"),
        ),
        PurchaseInvoice(
            invoice_id="FC-002", date="2024-11-03",
            supplier_name="Supplier B", supplier_tax_id="30-55555555-5",
            nature=PurchaseNature.SERVICES, tax_rate=TaxRate.RATE_21,
            net_amount=Decimal("15000.00"),
            vat_amount=Decimal("3150.00"),
            total_amount=Decimal("18150.00"),
        ),
        PurchaseInvoice(
            invoice_id="FC-003", date="2024-11-04",
            supplier_name="Supplier C", supplier_tax_id="30-66666666-6",
            nature=PurchaseNature.GOODS, tax_rate=TaxRate.RATE_10_5,
            net_amount=Decimal("10000.00"),
            vat_amount=Decimal("1050.00"),
            total_amount=Decimal("11050.00"),
        ),
    ]


def _make_adjustments() -> list[Adjustment]:
    return [
        Adjustment(
            adjustment_id="PER-001", date="2024-11-05",
            counterpart_name="AFIP", counterpart_tax_id="80-00000001-0",
            adjustment_type=AdjustmentType.PERCEPTION,
            tax_rate=TaxRate.RATE_21,
            amount=Decimal("1200.00"),
        ),
        Adjustment(
            adjustment_id="RET-001", date="2024-11-20",
            counterpart_name="Client A", counterpart_tax_id="30-11111111-1",
            adjustment_type=AdjustmentType.RETENTION,
            tax_rate=TaxRate.RATE_21,
            amount=Decimal("300.00"),
        ),
    ]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_gross_debit_excludes_type_b():
    """Type-B invoices must not add to gross_debit."""
    engine = VATEngine(period="2024-11")
    result = engine.compute(_make_sales(), [], [])
    # Only FA-001 (21,000) and FA-002 (2,100); FB-001 must be excluded
    assert result.gross_debit == Decimal("23100.00"), result.gross_debit


def test_gross_credit_all_natures():
    """Gross credit sums goods and services credits across both rates."""
    engine = VATEngine(period="2024-11")
    result = engine.compute([], _make_purchases(), [])
    # 8400 + 3150 + 1050 = 12600
    assert result.gross_credit == Decimal("12600.00"), result.gross_credit


def test_net_position_payable():
    """When debit > credit + adjustments, tax is payable."""
    engine = VATEngine(period="2024-11", carried_credit_in=Decimal("0"))
    result = engine.compute(_make_sales(), _make_purchases(), _make_adjustments())
    # debit=23100, credit=12600, perceptions=1200, retentions=300, carry=0
    # net = 23100 - 12600 - 1200 - 300 = 9000
    assert result.net_position  == Decimal("9000.00"),  result.net_position
    assert result.tax_payable   == Decimal("9000.00"),  result.tax_payable
    assert result.carried_credit_out == Decimal("0"),   result.carried_credit_out


def test_net_position_credit_carried():
    """When credit side exceeds debit, the surplus is carried forward."""
    engine = VATEngine(period="2024-11", carried_credit_in=Decimal("5000.00"))
    result = engine.compute(_make_sales(), _make_purchases(), _make_adjustments())
    # net = 23100 - 12600 - 1200 - 300 - 5000 = 4000
    assert result.net_position       == Decimal("4000.00"), result.net_position
    assert result.tax_payable        == Decimal("4000.00"), result.tax_payable
    assert result.carried_credit_out == Decimal("0"),       result.carried_credit_out


def test_carry_forward_generates_credit():
    """Large carry-in should flip the net position to credit."""
    engine = VATEngine(period="2024-11", carried_credit_in=Decimal("30000.00"))
    result = engine.compute(_make_sales(), _make_purchases(), _make_adjustments())
    # net = 23100 - 12600 - 1200 - 300 - 30000 = -21000  → credit
    assert result.net_position < 0
    assert result.tax_payable        == Decimal("0")
    assert result.carried_credit_out == abs(result.net_position)


def test_reconcile_ok():
    """reconcile() sets reconciliation_ok=True when totals match."""
    engine = VATEngine(period="2024-11")
    result = engine.compute(_make_sales(), _make_purchases(), [])
    engine.reconcile(result, agency_debit=Decimal("23100.00"), agency_credit=Decimal("12600.00"))
    assert result.reconciliation_ok is True


def test_reconcile_failed():
    """reconcile() sets reconciliation_ok=False when debit differs."""
    engine = VATEngine(period="2024-11")
    result = engine.compute(_make_sales(), _make_purchases(), [])
    engine.reconcile(result, agency_debit=Decimal("99999.00"))
    assert result.reconciliation_ok is False


def test_period_totals_breakdown():
    """PeriodTotals subtotals must match individual invoice amounts."""
    engine = VATEngine(period="2024-11")
    result = engine.compute(_make_sales(), _make_purchases(), [])
    t = result.totals
    assert t.sales_vat_21              == Decimal("21000.00")
    assert t.sales_vat_10_5            == Decimal("2100.00")
    assert t.purchases_goods_vat_21    == Decimal("8400.00")
    assert t.purchases_goods_vat_10_5  == Decimal("1050.00")
    assert t.purchases_svcs_vat_21     == Decimal("3150.00")


if __name__ == "__main__":
    tests = [
        test_gross_debit_excludes_type_b,
        test_gross_credit_all_natures,
        test_net_position_payable,
        test_net_position_credit_carried,
        test_carry_forward_generates_credit,
        test_reconcile_ok,
        test_reconcile_failed,
        test_period_totals_breakdown,
    ]
    for t in tests:
        try:
            t()
            print(f"  PASS  {t.__name__}")
        except AssertionError as e:
            print(f"  FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests)} tests run.")
