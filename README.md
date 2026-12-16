# VAT Calculation Engine

A Python engine for computing monthly VAT (IVA) positions from sales and purchase invoice CSVs. It handles Type A/B invoice classification, dual tax rates (21% and 10.5%), goods/services purchase splits, perceptions and retentions from an optional third CSV, and credit carry-forward between periods. Manual edits to any CSV are detected and translated into step-by-step instructions for reproducing them on the tax agency's website.

---

## Project structure

```
vat_engine/
├── config/
│   └── settings.py          # Paths, defaults, reconciliation tolerance
├── data/
│   ├── input/
│   │   ├── sales.csv            # Sales invoices (see format below)
│   │   ├── purchases.csv        # Purchase invoices
│   │   ├── adjustments.csv      # Perceptions & retentions (optional)
│   │   └── snapshots/           # JSON snapshots saved by --save-snapshot
│   └── output/
│       ├── vat_report_YYYY-MM.txt
│       ├── vat_report_YYYY-MM.csv
│       └── vat_engine.log
├── src/
│   ├── models.py            # Dataclasses and enums
│   ├── loader.py            # CSV parsing and validation
│   ├── engine.py            # Core VAT computation
│   ├── tracker.py           # Manual-edit diff and website instructions
│   └── reporter.py          # Text and CSV report output
├── tests/
│   └── test_engine.py       # Smoke tests (no external dependencies)
├── main.py                  # CLI entry point
└── README.md
```

---

## CSV formats

### sales.csv

| Column | Type | Notes |
|--------|------|-------|
| `invoice_id` | string | Unique key, e.g. `FA-0001` |
| `date` | YYYY-MM-DD | |
| `customer_name` | string | |
| `customer_tax_id` | string | CUIT |
| `invoice_type` | `A` or `B` | Only Type A generates a VAT debit |
| `tax_rate` | `21`, `10.5`, or `0` | |
| `net_amount` | decimal | Taxable base |
| `vat_amount` | decimal | Must equal `net_amount × tax_rate` |
| `total_amount` | decimal | `net_amount + vat_amount` |
| `notes` | string | Optional |

### purchases.csv

| Column | Type | Notes |
|--------|------|-------|
| `invoice_id` | string | Unique key, e.g. `FC-0001` |
| `date` | YYYY-MM-DD | |
| `supplier_name` | string | |
| `supplier_tax_id` | string | CUIT |
| `nature` | `goods` or `services` | Determines credit sub-bucket |
| `tax_rate` | `21`, `10.5`, or `0` | |
| `net_amount` | decimal | |
| `vat_amount` | decimal | |
| `total_amount` | decimal | |
| `notes` | string | Optional |

### adjustments.csv *(optional)*

| Column | Type | Notes |
|--------|------|-------|
| `adjustment_id` | string | Unique key, e.g. `PER-0001` |
| `date` | YYYY-MM-DD | |
| `counterpart_name` | string | Agency or company name |
| `counterpart_tax_id` | string | CUIT |
| `adjustment_type` | `perception` or `retention` | |
| `tax_rate` | `21`, `10.5`, or `0` | Rate that generated the adjustment |
| `amount` | decimal | Always positive |
| `notes` | string | Optional |

---

## Computation logic

```
gross_debit   = Σ vat_amount  (Type-A sales, all rates)
gross_credit  = Σ vat_amount  (all purchases, goods + services, all rates)

net_position  = gross_debit
              - gross_credit
              - Σ perceptions
              - Σ retentions
              - carried_credit_in

if net_position > 0:
    tax_payable        = net_position
    carried_credit_out = 0
else:
    tax_payable        = 0
    carried_credit_out = abs(net_position)
```

Subtotals by rate and nature are stored in `PeriodTotals` so the report can verify that each subtotal row matches the agency's display — a prerequisite for the final reconciliation check.

---

## Usage

```bash
# Install (no external dependencies beyond Python 3.11+)
cd vat_engine

# Run with defaults (period 2024-11, no carry-in):
python main.py

# Custom period and credit carry-in:
python main.py --period 2024-12 --carry-in 7500.00

# Provide agency totals for reconciliation:
python main.py --agency-debit 52200.00 --agency-credit 20925.00

# Save a snapshot so manual edits can be detected later:
python main.py --save-snapshot

# After editing a CSV manually, compare against the snapshot:
python main.py --diff

# Skip the adjustments file:
python main.py --no-adjustments

# All options:
python main.py --help
```

Reports are written to `data/output/`.

---

## Manual-change tracking

When you need to reproduce manual edits on the tax agency's website:

1. After loading clean CSVs for the first time, run `python main.py --save-snapshot`. This stores a JSON snapshot of each CSV under `data/input/snapshots/`.
2. Edit the working CSVs as needed (add, delete, or modify rows).
3. Run `python main.py --diff`. The report's final section will list every change with a numbered instruction such as:

```
  1. [SALES] EDIT record 'FA-0003', field 'vat_amount': change value from '2100.00' to '2200.00'.
  2. [PURCHASES] DELETE record 'FC-0007': locate the row with ID 'FC-0007' on the website and click 'Delete'.
  3. [SALES] ADD new record 'FA-0011': click 'Add invoice' on the website and enter all fields ...
```

---

## Running the tests

```bash
# From inside vat_engine/:
python tests/test_engine.py          # zero-dependency runner
# or with pytest:
python -m pytest tests/ -v
```

---

## Module responsibilities

| Module | Responsibility |
|--------|---------------|
| `models.py` | Typed dataclasses and enums; `validate()` cross-field checks |
| `loader.py` | CSV → domain objects; normalises headers, parses Decimal, logs warnings |
| `engine.py` | Accumulates subtotals, applies adjustments and carry-in, reconciles |
| `tracker.py` | Diffs original vs working CSV; generates website instructions |
| `reporter.py` | Formats text and CSV reports from `MonthlyResult` |
| `main.py` | CLI wiring; delegates to all of the above |
| `config/settings.py` | Central place for paths, defaults, tolerances |
