"""
loader.py
---------
Reads the three input CSVs and returns validated domain objects.

Expected CSV column layouts
----------------------------
sales.csv
  invoice_id, date, customer_name, customer_tax_id,
  invoice_type, tax_rate, net_amount, vat_amount, total_amount, notes

purchases.csv
  invoice_id, date, supplier_name, supplier_tax_id,
  nature, tax_rate, net_amount, vat_amount, total_amount, notes

adjustments.csv  (optional)
  adjustment_id, date, counterpart_name, counterpart_tax_id,
  adjustment_type, tax_rate, amount, notes

All monetary fields are read as Decimal.  Unknown / blank tax-rate values
default to TaxRate.EXEMPT and a warning is logged.

Usage
-----
    from src.loader import load_sales, load_purchases, load_adjustments

    sales       = load_sales("data/input/sales.csv")
    purchases   = load_purchases("data/input/purchases.csv")
    adjustments = load_adjustments("data/input/adjustments.csv")  # optional
"""

from __future__ import annotations

import csv
import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

from src.models import (
    Adjustment,
    AdjustmentType,
    InvoiceType,
    PurchaseInvoice,
    PurchaseNature,
    SalesInvoice,
    TaxRate,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_TAX_RATE_MAP: dict[str, TaxRate] = {
    "21":   TaxRate.RATE_21,
    "21.0": TaxRate.RATE_21,
    "10.5": TaxRate.RATE_10_5,
    "0":    TaxRate.EXEMPT,
    "0.0":  TaxRate.EXEMPT,
    "":     TaxRate.EXEMPT,
}


def _parse_decimal(value: str, field: str, row_id: str) -> Decimal:
    """
    Convert a CSV string to Decimal.  Strips currency symbols and spaces,
    replaces commas used as thousands separators.
    Raises ValueError with a descriptive message on failure.
    """
    cleaned = value.strip().replace("$", "").replace(" ", "").replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(
            f"Row '{row_id}': cannot parse field '{field}' = '{value}' as Decimal"
        ) from exc


def _parse_tax_rate(value: str, row_id: str) -> TaxRate:
    rate = _TAX_RATE_MAP.get(value.strip())
    if rate is None:
        logger.warning(
            "Row '%s': unknown tax_rate '%s', defaulting to EXEMPT (0%%)", row_id, value
        )
        return TaxRate.EXEMPT
    return rate


def _open_csv(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    """
    Open a CSV file and return (rows, header).
    Normalises header names: lowercased and stripped.
    """
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return [], []
        header = [h.strip().lower() for h in reader.fieldnames]
        rows = [{k.strip().lower(): v for k, v in row.items()} for row in reader]
    return rows, header


# ---------------------------------------------------------------------------
# Public loaders
# ---------------------------------------------------------------------------

def load_sales(filepath: str | Path) -> list[SalesInvoice]:
    """
    Parse sales.csv and return a list of SalesInvoice objects.

    Validation errors from SalesInvoice.validate() are logged as warnings;
    the row is still included so the engine can decide how to handle it.

    Parameters
    ----------
    filepath : path to the sales CSV file

    Returns
    -------
    List of SalesInvoice, in file order.
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Sales CSV not found: {path}")

    rows, _ = _open_csv(path)
    invoices: list[SalesInvoice] = []

    for i, row in enumerate(rows, start=2):  # row 1 = header
        row_id = row.get("invoice_id", f"row_{i}")
        try:
            invoice_type_raw = row.get("invoice_type", "").strip().upper()
            try:
                invoice_type = InvoiceType(invoice_type_raw)
            except ValueError:
                logger.warning(
                    "Row '%s': unknown invoice_type '%s', defaulting to A",
                    row_id, invoice_type_raw,
                )
                invoice_type = InvoiceType.A

            tax_rate   = _parse_tax_rate(row.get("tax_rate", ""), row_id)
            net_amount = _parse_decimal(row.get("net_amount", "0"), "net_amount", row_id)
            vat_amount = _parse_decimal(row.get("vat_amount", "0"), "vat_amount", row_id)
            total      = _parse_decimal(row.get("total_amount", "0"), "total_amount", row_id)

            inv = SalesInvoice(
                invoice_id      = row_id,
                date            = row.get("date", "").strip(),
                customer_name   = row.get("customer_name", "").strip(),
                customer_tax_id = row.get("customer_tax_id", "").strip(),
                invoice_type    = invoice_type,
                tax_rate        = tax_rate,
                net_amount      = net_amount,
                vat_amount      = vat_amount,
                total_amount    = total,
                notes           = row.get("notes", "").strip(),
            )

            for err in inv.validate():
                logger.warning("Validation: %s", err)

            invoices.append(inv)

        except (ValueError, KeyError) as exc:
            logger.error("Skipping row '%s' in sales CSV: %s", row_id, exc)

    logger.info("Loaded %d sales invoices from %s", len(invoices), path)
    return invoices


def load_purchases(filepath: str | Path) -> list[PurchaseInvoice]:
    """
    Parse purchases.csv and return a list of PurchaseInvoice objects.

    Parameters
    ----------
    filepath : path to the purchases CSV file

    Returns
    -------
    List of PurchaseInvoice, in file order.
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Purchases CSV not found: {path}")

    rows, _ = _open_csv(path)
    invoices: list[PurchaseInvoice] = []

    for i, row in enumerate(rows, start=2):
        row_id = row.get("invoice_id", f"row_{i}")
        try:
            nature_raw = row.get("nature", "").strip().lower()
            try:
                nature = PurchaseNature(nature_raw)
            except ValueError:
                logger.warning(
                    "Row '%s': unknown nature '%s', defaulting to goods",
                    row_id, nature_raw,
                )
                nature = PurchaseNature.GOODS

            tax_rate   = _parse_tax_rate(row.get("tax_rate", ""), row_id)
            net_amount = _parse_decimal(row.get("net_amount", "0"), "net_amount", row_id)
            vat_amount = _parse_decimal(row.get("vat_amount", "0"), "vat_amount", row_id)
            total      = _parse_decimal(row.get("total_amount", "0"), "total_amount", row_id)

            inv = PurchaseInvoice(
                invoice_id      = row_id,
                date            = row.get("date", "").strip(),
                supplier_name   = row.get("supplier_name", "").strip(),
                supplier_tax_id = row.get("supplier_tax_id", "").strip(),
                nature          = nature,
                tax_rate        = tax_rate,
                net_amount      = net_amount,
                vat_amount      = vat_amount,
                total_amount    = total,
                notes           = row.get("notes", "").strip(),
            )

            for err in inv.validate():
                logger.warning("Validation: %s", err)

            invoices.append(inv)

        except (ValueError, KeyError) as exc:
            logger.error("Skipping row '%s' in purchases CSV: %s", row_id, exc)

    logger.info("Loaded %d purchase invoices from %s", len(invoices), path)
    return invoices


def load_adjustments(filepath: Optional[str | Path]) -> list[Adjustment]:
    """
    Parse adjustments.csv (perceptions and retentions) if provided.

    Parameters
    ----------
    filepath : path to the adjustments CSV, or None / empty string to skip.

    Returns
    -------
    List of Adjustment (may be empty).
    """
    if not filepath:
        logger.info("No adjustments file provided; skipping.")
        return []

    path = Path(filepath)
    if not path.exists():
        logger.warning("Adjustments CSV not found at %s; skipping.", path)
        return []

    rows, _ = _open_csv(path)
    adjustments: list[Adjustment] = []

    for i, row in enumerate(rows, start=2):
        row_id = row.get("adjustment_id", f"row_{i}")
        try:
            adj_type_raw = row.get("adjustment_type", "").strip().lower()
            try:
                adj_type = AdjustmentType(adj_type_raw)
            except ValueError:
                logger.warning(
                    "Row '%s': unknown adjustment_type '%s', defaulting to perception",
                    row_id, adj_type_raw,
                )
                adj_type = AdjustmentType.PERCEPTION

            tax_rate = _parse_tax_rate(row.get("tax_rate", ""), row_id)
            amount   = _parse_decimal(row.get("amount", "0"), "amount", row_id)

            adj = Adjustment(
                adjustment_id      = row_id,
                date               = row.get("date", "").strip(),
                counterpart_name   = row.get("counterpart_name", "").strip(),
                counterpart_tax_id = row.get("counterpart_tax_id", "").strip(),
                adjustment_type    = adj_type,
                tax_rate           = tax_rate,
                amount             = amount,
                notes              = row.get("notes", "").strip(),
            )

            for err in adj.validate():
                logger.warning("Validation: %s", err)

            adjustments.append(adj)

        except (ValueError, KeyError) as exc:
            logger.error("Skipping row '%s' in adjustments CSV: %s", row_id, exc)

    logger.info("Loaded %d adjustments from %s", len(adjustments), path)
    return adjustments
