"""
reporter.py
-----------
Generates the final monthly VAT report.

Two output formats are supported:
  - Plain text summary (write_text_report)  → human-readable console / file
  - CSV export (write_csv_report)           → one row per line item, importable
                                              into spreadsheets

The plain-text report layout mirrors the structure of a typical Argentine
AFIP VAT return:

    ┌─────────────────────────────────────────────────────────────┐
    │  VAT RETURN  –  Period 2024-11                              │
    ├─────────────────────────────────────────────────────────────┤
    │  SALES (DEBIT)                                              │
    │    Type A @ 21%  net: 100,000.00  vat:  21,000.00          │
    │    Type A @ 10.5% net: 20,000.00  vat:   2,100.00          │
    │    Gross debit                         23,100.00            │
    ├─────────────────────────────────────────────────────────────┤
    │  PURCHASES (CREDIT)                                         │
    │    Goods     @ 21%   net: 40,000.00  vat:  8,400.00        │
    │    Goods     @ 10.5% net: 10,000.00  vat:  1,050.00        │
    │    Services  @ 21%   net: 15,000.00  vat:  3,150.00        │
    │    Services  @ 10.5% net:  5,000.00  vat:    525.00        │
    │    Gross credit                        13,125.00            │
    ├─────────────────────────────────────────────────────────────┤
    │  ADJUSTMENTS                                                │
    │    Perceptions                          1,200.00            │
    │    Retentions                             300.00            │
    ├─────────────────────────────────────────────────────────────┤
    │  BALANCE                                                    │
    │    Credit carried in                    1,500.00            │
    │    Net position                         7,075.00  PAYABLE   │
    │    Tax payable                          7,075.00            │
    │    Credit carried forward               0.00                │
    ├─────────────────────────────────────────────────────────────┤
    │  RECONCILIATION                        OK / FAILED / N/A   │
    └─────────────────────────────────────────────────────────────┘

Usage
-----
    from src.reporter import Reporter

    reporter = Reporter(output_dir="data/output")
    reporter.write_text_report(result, diffs=diffs)
    reporter.write_csv_report(result)
"""

from __future__ import annotations

import csv
import logging
from decimal import Decimal
from pathlib import Path

from src.models import MonthlyResult, RecordDiff
from src.tracker import Tracker

logger = logging.getLogger(__name__)

_COL_WIDTH = 65  # total width of the text report box


class Reporter:
    """
    Writes final VAT reports to data/output/.

    Parameters
    ----------
    output_dir : directory where report files will be written
    """

    def __init__(self, output_dir: str | Path = "data/output") -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Plain-text report
    # ------------------------------------------------------------------

    def write_text_report(
        self,
        result: MonthlyResult,
        diffs: list[RecordDiff] | None = None,
        filename: str | None = None,
    ) -> Path:
        """
        Write a formatted plain-text VAT return summary.

        Parameters
        ----------
        result   : computed MonthlyResult from the engine
        diffs    : optional list of RecordDiff for the manual-changes section
        filename : override the default filename

        Returns
        -------
        Path to the written file.
        """
        filename = filename or f"vat_report_{result.period}.txt"
        out_path = self.output_dir / filename

        lines = self._build_text_report(result, diffs or [])
        out_path.write_text("\n".join(lines), encoding="utf-8")
        logger.info("Text report written to %s", out_path)
        return out_path

    def write_csv_report(
        self,
        result: MonthlyResult,
        filename: str | None = None,
    ) -> Path:
        """
        Write a machine-readable CSV with one row per line item.

        Parameters
        ----------
        result   : computed MonthlyResult
        filename : override the default filename

        Returns
        -------
        Path to the written file.
        """
        filename = filename or f"vat_report_{result.period}.csv"
        out_path = self.output_dir / filename

        rows = self._build_csv_rows(result)
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=["period", "section", "label", "net_amount", "vat_amount"])
            writer.writeheader()
            writer.writerows(rows)

        logger.info("CSV report written to %s", out_path)
        return out_path

    # ------------------------------------------------------------------
    # Private builders
    # ------------------------------------------------------------------

    @staticmethod
    def _fmt(amount: Decimal) -> str:
        """Format a Decimal as a right-aligned currency string."""
        return f"{amount:>14,.2f}"

    def _build_text_report(
        self,
        r: MonthlyResult,
        diffs: list[RecordDiff],
    ) -> list[str]:
        t  = r.totals
        hr = "─" * _COL_WIDTH
        lines: list[str] = []

        def row(label: str, value: str = "") -> str:
            if value:
                return f"  {label:<40} {value}"
            return f"  {label}"

        lines += [
            hr,
            f"  VAT RETURN  –  Period {r.period}".center(_COL_WIDTH),
            hr,
            row("SALES (DEBIT)"),
            row(f"  Type A @ 21%      net: {self._fmt(t.sales_net_21)}",
                f"vat: {self._fmt(t.sales_vat_21)}"),
            row(f"  Type A @ 10.5%    net: {self._fmt(t.sales_net_10_5)}",
                f"vat: {self._fmt(t.sales_vat_10_5)}"),
            row(f"  Gross debit", self._fmt(r.gross_debit)),
            hr,
            row("PURCHASES (CREDIT)"),
            row(f"  Goods    @ 21%    net: {self._fmt(t.purchases_goods_net_21)}",
                f"vat: {self._fmt(t.purchases_goods_vat_21)}"),
            row(f"  Goods    @ 10.5%  net: {self._fmt(t.purchases_goods_net_10_5)}",
                f"vat: {self._fmt(t.purchases_goods_vat_10_5)}"),
            row(f"  Services @ 21%    net: {self._fmt(t.purchases_svcs_net_21)}",
                f"vat: {self._fmt(t.purchases_svcs_vat_21)}"),
            row(f"  Services @ 10.5%  net: {self._fmt(t.purchases_svcs_net_10_5)}",
                f"vat: {self._fmt(t.purchases_svcs_vat_10_5)}"),
            row("  Gross credit", self._fmt(r.gross_credit)),
            hr,
            row("ADJUSTMENTS"),
            row("  Perceptions applied", self._fmt(r.perceptions_applied)),
            row("  Retentions applied",  self._fmt(r.retentions_applied)),
            hr,
            row("BALANCE"),
            row("  Credit carried in from previous month", self._fmt(r.carried_credit_in)),
        ]

        net_label = "  Net position  [PAYABLE]" if r.net_position > 0 else "  Net position  [CREDIT]"
        lines += [
            row(net_label, self._fmt(r.net_position)),
            row("  Tax payable",             self._fmt(r.tax_payable)),
            row("  Credit carried forward",  self._fmt(r.carried_credit_out)),
            hr,
        ]

        # Reconciliation
        if r.reconciliation_ok is None:
            recon_status = "N/A"
        elif r.reconciliation_ok:
            recon_status = "OK"
        else:
            recon_status = "FAILED"

        lines += [
            row("RECONCILIATION AGAINST AGENCY TOTALS", recon_status),
        ]
        if r.agency_debit_check is not None:
            lines.append(row("  Agency debit",  self._fmt(r.agency_debit_check)))
            lines.append(row("  Computed debit", self._fmt(r.gross_debit)))
        if r.agency_credit_check is not None:
            lines.append(row("  Agency credit",  self._fmt(r.agency_credit_check)))
            lines.append(row("  Computed credit", self._fmt(r.gross_credit)))
        lines.append(hr)

        # Manual changes section
        if diffs:
            instructions = Tracker.format_website_instructions(diffs)
            lines += ["", instructions, ""]
        else:
            lines += [
                "",
                "No manual changes detected. Working copy matches the original.",
                "",
            ]

        return lines

    @staticmethod
    def _build_csv_rows(r: MonthlyResult) -> list[dict]:
        t = r.totals
        p = r.period

        def row(section: str, label: str, net: Decimal, vat: Decimal) -> dict:
            return {
                "period":     p,
                "section":    section,
                "label":      label,
                "net_amount": str(net),
                "vat_amount": str(vat),
            }

        rows = [
            row("SALES",       "Type A @ 21%",          t.sales_net_21,              t.sales_vat_21),
            row("SALES",       "Type A @ 10.5%",         t.sales_net_10_5,            t.sales_vat_10_5),
            row("SALES",       "Gross debit",             Decimal("0"),               r.gross_debit),
            row("PURCHASES",   "Goods @ 21%",             t.purchases_goods_net_21,   t.purchases_goods_vat_21),
            row("PURCHASES",   "Goods @ 10.5%",           t.purchases_goods_net_10_5, t.purchases_goods_vat_10_5),
            row("PURCHASES",   "Services @ 21%",          t.purchases_svcs_net_21,    t.purchases_svcs_vat_21),
            row("PURCHASES",   "Services @ 10.5%",        t.purchases_svcs_net_10_5,  t.purchases_svcs_vat_10_5),
            row("PURCHASES",   "Gross credit",            Decimal("0"),               r.gross_credit),
            row("ADJUSTMENTS", "Perceptions",             Decimal("0"),               r.perceptions_applied),
            row("ADJUSTMENTS", "Retentions",              Decimal("0"),               r.retentions_applied),
            row("BALANCE",     "Credit carried in",       Decimal("0"),               r.carried_credit_in),
            row("BALANCE",     "Net position",            Decimal("0"),               r.net_position),
            row("BALANCE",     "Tax payable",             Decimal("0"),               r.tax_payable),
            row("BALANCE",     "Credit carried forward",  Decimal("0"),               r.carried_credit_out),
        ]
        return rows
