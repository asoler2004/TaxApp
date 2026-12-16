"""
tracker.py
----------
Detects manual edits, additions, and deletions between an original CSV
snapshot and the current working copy, then produces a list of RecordDiff
objects with human-readable instructions for reproducing each change on
the tax agency's website.

Workflow
--------
1. The engine saves a hash/snapshot of the loaded CSV at first run
   (or the user keeps the original files in data/input/originals/).

2. Before generating the final report the user may have:
     - Edited cell values in the working CSV (MODIFIED)
     - Added new rows (ADDED)
     - Deleted rows (DELETED)

3. compare_snapshots() reads both the original and working CSVs,
   diffs them record-by-record, and returns a list of RecordDiff.

4. format_website_instructions() converts that list to a plain-text
   step-by-step guide (one instruction per change) suitable for
   display in the report or for copy-pasting.

Usage
-----
    from src.tracker import Tracker

    tracker = Tracker(id_field="invoice_id")
    diffs = tracker.compare_snapshots(
        original_path="data/input/originals/sales.csv",
        working_path="data/input/sales.csv",
        source="sales",
    )
    instructions = tracker.format_website_instructions(diffs)
    print(instructions)
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
from pathlib import Path
from typing import Optional

from src.models import DiffAction, RecordDiff

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _read_csv_as_dict(path: Path, id_field: str) -> dict[str, dict[str, str]]:
    """
    Read a CSV file and return a mapping of {record_id: {field: value}}.
    Header names are lowercased and stripped.
    Raises KeyError if id_field is not found in the header.
    """
    records: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return records
        for row in reader:
            normalised = {k.strip().lower(): v.strip() for k, v in row.items()}
            rec_id = normalised.get(id_field)
            if rec_id is None:
                logger.warning("Row missing id field '%s', skipped in diff: %s", id_field, normalised)
                continue
            records[rec_id] = normalised
    return records


def _field_instruction(
    source: str,
    record_id: str,
    action: DiffAction,
    field: Optional[str],
    old_val: Optional[str],
    new_val: Optional[str],
) -> str:
    """Build a plain-language website instruction for a single diff."""
    if action == DiffAction.ADDED:
        return (
            f"[{source.upper()}] ADD new record '{record_id}': "
            "click 'Add invoice' on the website and enter all fields as shown "
            f"in the working CSV row for '{record_id}'."
        )
    if action == DiffAction.DELETED:
        return (
            f"[{source.upper()}] DELETE record '{record_id}': "
            f"locate the row with ID '{record_id}' on the website and click 'Delete'."
        )
    # MODIFIED
    return (
        f"[{source.upper()}] EDIT record '{record_id}', field '{field}': "
        f"change value from '{old_val}' to '{new_val}'."
    )


# ---------------------------------------------------------------------------
# Snapshot / hash utilities
# ---------------------------------------------------------------------------

def compute_file_hash(path: str | Path) -> str:
    """
    Return the SHA-256 hex digest of a file's contents.
    Useful for quick change detection without reading the full CSV.
    """
    sha = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            sha.update(chunk)
    return sha.hexdigest()


def save_snapshot(records: dict[str, dict[str, str]], snapshot_path: str | Path) -> None:
    """
    Persist a {record_id: row_dict} mapping as JSON.
    Call this right after loading the original CSV so the original state
    is preserved even if the CSV is later edited.
    """
    path = Path(snapshot_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(records, fh, indent=2, ensure_ascii=False)
    logger.info("Snapshot saved to %s (%d records)", path, len(records))


def load_snapshot(snapshot_path: str | Path) -> dict[str, dict[str, str]]:
    """
    Load a previously saved snapshot JSON.
    Returns an empty dict if the file does not exist.
    """
    path = Path(snapshot_path)
    if not path.exists():
        logger.warning("Snapshot not found at %s; treating all records as new.", path)
        return {}
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Main Tracker class
# ---------------------------------------------------------------------------

class Tracker:
    """
    Compares an original CSV snapshot to a working CSV and produces
    a list of RecordDiff objects.

    Parameters
    ----------
    id_field : the CSV column name that uniquely identifies each row
               (e.g. 'invoice_id' or 'adjustment_id')
    """

    def __init__(self, id_field: str = "invoice_id") -> None:
        self.id_field = id_field

    # ------------------------------------------------------------------
    # Core diff
    # ------------------------------------------------------------------

    def compare_snapshots(
        self,
        original: dict[str, dict[str, str]] | str | Path,
        working: dict[str, dict[str, str]] | str | Path,
        source: str,
    ) -> list[RecordDiff]:
        """
        Compare original and working data and return a list of RecordDiff.

        Parameters
        ----------
        original : either a {id: row} dict already in memory, or a path to
                   a JSON snapshot file or the original CSV.
        working  : either a {id: row} dict already in memory, or a path to
                   the current working CSV.
        source   : label for the diff ('sales', 'purchases', 'adjustments')

        Returns
        -------
        List of RecordDiff ordered: deletions, modifications, additions.
        """
        orig_dict  = self._resolve_input(original)
        work_dict  = self._resolve_input(working)

        diffs: list[RecordDiff] = []

        orig_ids = set(orig_dict.keys())
        work_ids = set(work_dict.keys())

        # Deleted rows
        for rec_id in sorted(orig_ids - work_ids):
            diffs.append(RecordDiff(
                source              = source,
                record_id           = rec_id,
                action              = DiffAction.DELETED,
                field_name          = None,
                original_value      = json.dumps(orig_dict[rec_id]),
                new_value           = None,
                website_instruction = _field_instruction(
                    source, rec_id, DiffAction.DELETED, None, None, None
                ),
            ))

        # Modified rows
        for rec_id in sorted(orig_ids & work_ids):
            orig_row = orig_dict[rec_id]
            work_row = work_dict[rec_id]
            all_fields = set(orig_row) | set(work_row)
            for field in sorted(all_fields):
                old_val = orig_row.get(field, "")
                new_val = work_row.get(field, "")
                if old_val != new_val:
                    diffs.append(RecordDiff(
                        source              = source,
                        record_id           = rec_id,
                        action              = DiffAction.MODIFIED,
                        field_name          = field,
                        original_value      = old_val,
                        new_value           = new_val,
                        website_instruction = _field_instruction(
                            source, rec_id, DiffAction.MODIFIED,
                            field, old_val, new_val,
                        ),
                    ))

        # Added rows
        for rec_id in sorted(work_ids - orig_ids):
            diffs.append(RecordDiff(
                source              = source,
                record_id           = rec_id,
                action              = DiffAction.ADDED,
                field_name          = None,
                original_value      = None,
                new_value           = json.dumps(work_dict[rec_id]),
                website_instruction = _field_instruction(
                    source, rec_id, DiffAction.ADDED, None, None, None
                ),
            ))

        logger.info(
            "Diff '%s': %d deleted, %d modified fields, %d added",
            source,
            sum(1 for d in diffs if d.action == DiffAction.DELETED),
            sum(1 for d in diffs if d.action == DiffAction.MODIFIED),
            sum(1 for d in diffs if d.action == DiffAction.ADDED),
        )
        return diffs

    def compare_csv_files(
        self,
        original_path: str | Path,
        working_path: str | Path,
        source: str,
    ) -> list[RecordDiff]:
        """
        Convenience wrapper: reads both paths as CSVs before diffing.

        Parameters
        ----------
        original_path : path to the original CSV (or JSON snapshot)
        working_path  : path to the working CSV
        source        : label for the diff
        """
        orig_p = Path(original_path)
        work_p = Path(working_path)

        if orig_p.suffix.lower() == ".json":
            orig_dict = load_snapshot(orig_p)
        else:
            orig_dict = _read_csv_as_dict(orig_p, self.id_field)

        work_dict = _read_csv_as_dict(work_p, self.id_field)
        return self.compare_snapshots(orig_dict, work_dict, source)

    # ------------------------------------------------------------------
    # Report formatting
    # ------------------------------------------------------------------

    @staticmethod
    def format_website_instructions(diffs: list[RecordDiff]) -> str:
        """
        Convert a list of RecordDiff into a numbered plain-text guide.

        Returns an empty string when there are no diffs.
        """
        if not diffs:
            return "No manual changes detected. Working copy matches the original."

        lines = ["MANUAL CHANGES — instructions for reproducing on the tax website", "=" * 68]
        for n, diff in enumerate(diffs, start=1):
            lines.append(f"{n:>3}. {diff.website_instruction}")
        lines.append("=" * 68)
        lines.append(f"Total changes: {len(diffs)}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _resolve_input(
        self, data: dict[str, dict[str, str]] | str | Path
    ) -> dict[str, dict[str, str]]:
        """Accept either an already-loaded dict or a file path."""
        if isinstance(data, dict):
            return data
        path = Path(data)
        if path.suffix.lower() == ".json":
            return load_snapshot(path)
        return _read_csv_as_dict(path, self.id_field)
