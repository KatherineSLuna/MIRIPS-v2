"""Atomic CSV persistence, backups and screening queue validation."""

from __future__ import annotations

import csv
import os
import shutil
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from .bibliography import clean
from .deduplication import NEW_RECORD


QUEUE_FIELDS = (
    "record_id",
    "screening_order",
    "title",
    "abstract",
    "authors",
    "year",
    "journal",
    "doi",
    "pmid",
    "publication_types",
    "url",
    "source_databases",
    "source_record_ids",
    "retrieval_dates",
    "source_files",
    "duplicate_status",
    "matched_historical_id",
    "duplicate_basis",
    "screening_status",
    "exclusion_reason",
    "screening_comment",
    "reviewer",
    "decision_date",
)

DECISION_EXPORT_FIELDS = (
    "record_id",
    "pmid",
    "doi",
    "title",
    "source_databases",
    "source_record_ids",
    "duplicate_status",
    "screening_status",
    "exclusion_reason",
    "screening_comment",
    "reviewer",
    "decision_date",
)

SCREENING_STATUSES = {"PENDING", "INCLUDE", "EXCLUDE", "UNCERTAIN"}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise FileNotFoundError(f"CSV not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{path.name}: CSV has no header")
        rows = [{key: value or "" for key, value in row.items()} for row in reader]
        return list(reader.fieldnames), rows


def write_csv_atomic(
    path: Path, rows: list[dict[str, object]], fieldnames: list[str] | tuple[str, ...]
) -> None:
    """Write a CSV through a same-directory temporary file and os.replace."""

    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(fieldnames), extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({field: row.get(field, "") for field in fieldnames})
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def backup_file(path: Path) -> Path | None:
    """Copy the current queue before overwriting it."""

    if not path.is_file():
        return None
    backup_directory = path.parent / "screening_backups"
    backup_directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
    backup = backup_directory / f"{path.stem}_{timestamp}{path.suffix}"
    shutil.copy2(path, backup)
    return backup


def validate_queue_rows(rows: list[dict[str, str]]) -> None:
    record_ids = [clean(row.get("record_id", "")) for row in rows]
    if any(not record_id for record_id in record_ids):
        raise ValueError("The queue contains empty record_id values")
    if len(record_ids) != len(set(record_ids)):
        raise ValueError("The queue contains duplicate record_id values")
    invalid_statuses = sorted(
        {
            clean(row.get("screening_status", ""))
            for row in rows
            if clean(row.get("screening_status", "")) not in SCREENING_STATUSES
        }
    )
    if invalid_statuses:
        raise ValueError("Invalid screening statuses: " + ", ".join(invalid_statuses))
    non_new = [
        row["record_id"]
        for row in rows
        if clean(row.get("duplicate_status", "")) != NEW_RECORD
    ]
    if non_new:
        raise ValueError("The queue contains records that are not NEW_RECORD")
    for row in rows:
        status = clean(row.get("screening_status", ""))
        if status == "EXCLUDE" and not clean(row.get("exclusion_reason", "")):
            raise ValueError(f"{row['record_id']}: EXCLUDE requires a reason")
        if status != "EXCLUDE" and clean(row.get("exclusion_reason", "")):
            raise ValueError(f"{row['record_id']}: exclusion reason without EXCLUDE")
        if status == "PENDING" and any(
            clean(row.get(field, ""))
            for field in ("screening_comment", "reviewer", "decision_date")
        ):
            raise ValueError(f"{row['record_id']}: PENDING with a partial adjudication")


def read_queue(path: Path) -> list[dict[str, str]]:
    fieldnames, rows = read_csv(path)
    if tuple(fieldnames) != QUEUE_FIELDS:
        raise ValueError(
            f"{path.name}: unexpected schema. Required: {len(QUEUE_FIELDS)} exact columns"
        )
    validate_queue_rows(rows)
    return rows


def save_queue(path: Path, rows: list[dict[str, str]]) -> Path | None:
    validate_queue_rows(rows)
    backup = backup_file(path)
    write_csv_atomic(path, rows, QUEUE_FIELDS)
    return backup


def progress(rows: list[dict[str, str]]) -> dict[str, int]:
    counts = Counter(clean(row.get("screening_status", "")) for row in rows)
    return {
        "total": len(rows),
        "pending": counts["PENDING"],
        "include": counts["INCLUDE"],
        "exclude": counts["EXCLUDE"],
        "uncertain": counts["UNCERTAIN"],
    }


def next_pending_index(rows: list[dict[str, str]]) -> int | None:
    for index, row in enumerate(rows):
        if clean(row.get("screening_status", "")) == "PENDING":
            return index
    return None


def export_decisions(queue_path: Path, output_path: Path) -> None:
    rows = read_queue(queue_path)
    exported = [
        {field: row.get(field, "") for field in DECISION_EXPORT_FIELDS}
        for row in rows
    ]
    write_csv_atomic(output_path, exported, DECISION_EXPORT_FIELDS)
