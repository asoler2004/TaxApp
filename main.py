"""
main.py
-------
Command-line entry point for the VAT calculation engine.

Basic usage
-----------
    # Run with defaults from config/settings.py:
    python main.py

    # Override period and carry-forward credit:
    python main.py --period 2024-12 --carry-in 7500.00

    # Provide agency totals for reconciliation:
    python main.py --agency-debit 52200.00 --agency-credit 20925.00

    # Skip the adjustments file:
    python main.py --no-adjustments

    # Save a snapshot of the loaded CSVs for future diff tracking:
    python main.py --save-snapshot

    # Compare current working CSVs against a saved snapshot and show diff:
    python main.py --diff

Full option list:
    python main.py --help
"""

from __future__ import annotations

import argparse
import logging
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

# Make sure src/ is importable when running from vat_engine/
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import settings
from src.engine import VATEngine
from src.loader import load_adjustments, load_purchases, load_sales
from src.reporter import Reporter
from src.tracker import Tracker, load_snapshot, save_snapshot, _read_csv_as_dict


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def _configure_logging(level: str, log_file: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format=settings.LOG_FORMAT,
        handlers=handlers,
    )


# ---------------------------------------------------------------------------
# CLI argument parsing
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vat_engine",
        description="Monthly VAT calculation engine.",
    )
    parser.add_argument(
        "--period", default=settings.DEFAULT_PERIOD,
        help="Tax period to process, format YYYY-MM (default: %(default)s)",
    )
    parser.add_argument(
        "--carry-in", dest="carry_in", default=str(settings.CARRIED_CREDIT_IN),
        help="VAT credit carried forward from the previous month (default: %(default)s)",
    )
    parser.add_argument(
        "--sales-csv", dest="sales_csv", default=str(settings.SALES_CSV),
        help="Path to the sales CSV (default: %(default)s)",
    )
    parser.add_argument(
        "--purchases-csv", dest="purchases_csv", default=str(settings.PURCHASES_CSV),
        help="Path to the purchases CSV (default: %(default)s)",
    )
    parser.add_argument(
        "--adjustments-csv", dest="adjustments_csv",
        default=str(settings.ADJUSTMENTS_CSV) if settings.ADJUSTMENTS_CSV else "",
        help="Path to the adjustments CSV; leave blank to skip",
    )
    parser.add_argument(
        "--no-adjustments", dest="no_adjustments", action="store_true",
        help="Skip the adjustments file entirely",
    )
    parser.add_argument(
        "--agency-debit", dest="agency_debit", default=None,
        help="Agency-reported gross debit total for reconciliation",
    )
    parser.add_argument(
        "--agency-credit", dest="agency_credit", default=None,
        help="Agency-reported gross credit total for reconciliation",
    )
    parser.add_argument(
        "--save-snapshot", dest="save_snapshot", action="store_true",
        help="Save JSON snapshots of loaded CSVs for future diff tracking",
    )
    parser.add_argument(
        "--diff", dest="run_diff", action="store_true",
        help="Compare current CSVs against saved snapshots and show changes",
    )
    parser.add_argument(
        "--output-dir", dest="output_dir", default=str(settings.DATA_OUTPUT_DIR),
        help="Directory for report output files (default: %(default)s)",
    )
    parser.add_argument(
        "--log-level", dest="log_level", default=settings.LOG_LEVEL,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: %(default)s)",
    )
    return parser


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def run(args: argparse.Namespace) -> MonthlyResult:  # type: ignore[name-defined]
    """
    Execute the full pipeline and return the MonthlyResult.
    Separated from main() so it can be called programmatically in tests.
    """
    # Lazy import to avoid circular issues when imported from tests
    from src.models import MonthlyResult  # noqa: F401

    _configure_logging(args.log_level, settings.LOG_FILE)
    logger = logging.getLogger(__name__)

    logger.info("=== VAT Engine  |  period %s ===", args.period)

    # --- Parse carry-in ---
    try:
        carried_credit_in = Decimal(args.carry_in)
    except InvalidOperation:
        logger.error("Invalid --carry-in value: %s", args.carry_in)
        sys.exit(1)

    # --- Load data ---
    sales       = load_sales(args.sales_csv)
    purchases   = load_purchases(args.purchases_csv)
    adj_path    = "" if args.no_adjustments else args.adjustments_csv
    adjustments = load_adjustments(adj_path)

    # --- Optionally save snapshots ---
    if args.save_snapshot:
        snapshots_dir = settings.SNAPSHOTS_DIR
        for label, csv_path, id_field in [
            ("sales",       args.sales_csv,       "invoice_id"),
            ("purchases",   args.purchases_csv,    "invoice_id"),
            ("adjustments", args.adjustments_csv,  "adjustment_id"),
        ]:
            if not csv_path:
                continue
            snap_path = snapshots_dir / f"{label}_snapshot.json"
            rec_dict  = _read_csv_as_dict(Path(csv_path), id_field)
            save_snapshot(rec_dict, snap_path)

    # --- Optionally diff current files against snapshots ---
    diffs = []
    if args.run_diff:
        tracker        = Tracker(id_field="invoice_id")
        adj_tracker    = Tracker(id_field="adjustment_id")
        snapshots_dir  = settings.SNAPSHOTS_DIR

        for label, csv_path, id_field in [
            ("sales",       args.sales_csv,      "invoice_id"),
            ("purchases",   args.purchases_csv,   "invoice_id"),
        ]:
            snap_path = snapshots_dir / f"{label}_snapshot.json"
            if snap_path.exists():
                t = Tracker(id_field=id_field)
                diffs.extend(t.compare_csv_files(snap_path, csv_path, label))
            else:
                logger.warning("No snapshot found for %s; skipping diff.", label)

        adj_snap = snapshots_dir / "adjustments_snapshot.json"
        if adj_snap.exists() and not args.no_adjustments and args.adjustments_csv:
            diffs.extend(adj_tracker.compare_csv_files(adj_snap, args.adjustments_csv, "adjustments"))

    # --- Run engine ---
    engine = VATEngine(
        period              = args.period,
        carried_credit_in   = carried_credit_in,
        reconcile_tolerance = settings.RECONCILIATION_TOLERANCE,
    )
    result = engine.compute(sales, purchases, adjustments)

    # --- Reconcile if agency totals provided ---
    agency_debit  = Decimal(args.agency_debit)  if args.agency_debit  else None
    agency_credit = Decimal(args.agency_credit) if args.agency_credit else None
    if agency_debit is not None or agency_credit is not None:
        engine.reconcile(result, agency_debit=agency_debit, agency_credit=agency_credit)

    # --- Write reports ---
    reporter = Reporter(output_dir=args.output_dir)
    txt_path = reporter.write_text_report(result, diffs=diffs)
    csv_path = reporter.write_csv_report(result)

    # Print summary to console
    print(f"\n{'=' * 50}")
    print(f"  Period: {result.period}")
    print(f"  Gross debit  : {result.gross_debit:>14,.2f}")
    print(f"  Gross credit : {result.gross_credit:>14,.2f}")
    print(f"  Perceptions  : {result.perceptions_applied:>14,.2f}")
    print(f"  Retentions   : {result.retentions_applied:>14,.2f}")
    print(f"  Carry-in     : {result.carried_credit_in:>14,.2f}")
    print(f"  Net position : {result.net_position:>14,.2f}  "
          f"({'PAYABLE' if result.net_position > 0 else 'CREDIT'})")
    print(f"  Tax payable  : {result.tax_payable:>14,.2f}")
    print(f"  Carry-out    : {result.carried_credit_out:>14,.2f}")
    if result.reconciliation_ok is not None:
        status = "OK" if result.reconciliation_ok else "FAILED"
        print(f"  Reconciliation: {status}")
    if diffs:
        print(f"\n  {len(diffs)} manual change(s) detected — see report for instructions.")
    print(f"{'=' * 50}")
    print(f"  Text report : {txt_path}")
    print(f"  CSV  report : {csv_path}")
    print(f"{'=' * 50}\n")

    return result


def main() -> None:
    parser = _build_parser()
    args   = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
