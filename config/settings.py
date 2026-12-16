"""
settings.py
-----------
Central configuration for the VAT engine.

All paths are relative to the project root (vat_engine/).
Override any value by passing keyword arguments to VATEngine or by
editing this file directly before running.

Changing RECONCILIATION_TOLERANCE affects how strictly computed totals
must match the agency-reported values.  The default (0.05) allows for
rounding differences up to five cents.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

# ---------------------------------------------------------------------------
# Project layout
# ---------------------------------------------------------------------------

# Root of the vat_engine project (the directory containing this config/).
PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_INPUT_DIR  = PROJECT_ROOT / "data" / "input"
DATA_OUTPUT_DIR = PROJECT_ROOT / "data" / "output"

# Default CSV file names (relative to DATA_INPUT_DIR)
SALES_CSV       = DATA_INPUT_DIR / "sales.csv"
PURCHASES_CSV   = DATA_INPUT_DIR / "purchases.csv"
ADJUSTMENTS_CSV = DATA_INPUT_DIR / "adjustments.csv"   # optional; set to None to skip

# Directory where JSON snapshots of original CSVs are stored for diff tracking.
SNAPSHOTS_DIR   = DATA_INPUT_DIR / "snapshots"

# ---------------------------------------------------------------------------
# Engine parameters
# ---------------------------------------------------------------------------

# Tax period to process (YYYY-MM).  Override on the command line via main.py.
DEFAULT_PERIOD = "2024-11"

# VAT credit carried forward from the previous month.
# Update this each month with the value from the prior period's report.
CARRIED_CREDIT_IN = Decimal("0.00")

# Maximum absolute difference (in currency units) tolerated when comparing
# engine subtotals to agency-reported totals.
RECONCILIATION_TOLERANCE = Decimal("0.05")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_LEVEL  = "INFO"   # DEBUG | INFO | WARNING | ERROR
LOG_FORMAT = "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s"
LOG_FILE   = DATA_OUTPUT_DIR / "vat_engine.log"   # set to None to log to stdout only

# ---------------------------------------------------------------------------
# Supported tax rates (informational – authoritative source is TaxRate enum)
# ---------------------------------------------------------------------------

SUPPORTED_TAX_RATES = ["21", "10.5", "0"]
