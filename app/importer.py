"""Import, deduplication and historical-rescue preparation."""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from screening.bibliography import (
    BibliographicRecord,
    clean,
    detect_format,
    load_records,
    normalize_header,
    read_text,
    sha256_file,
)
from screening.deduplication import ALREADY_SCREENED, NEW_RECORD, POSSIBLE_DUPLICATE, deduplicate
from screening.workflow import result_row


ProgressCallback = Callable[[str], None]


@dataclass(frozen=True)
class SourceSpec:
    source_database: str
    path: Path
    search_date: str = ""
    retrieval_date: str = ""
    strategy_path: Path | None = None
    requested_format: str | None = None
    retrieval_method: str = "FILE_IMPORT"
    query_text: str = ""
    total_available: int = 0
    notes: str = ""


def preserve_sources(sources: list[SourceSpec], project_folder: Path) -> list[SourceSpec]:
    """Keep immutable copies of the exact exports and strategies we import."""
    import shutil
    def preserve(path: Path) -> Path:
        digest = sha256_file(path)
        from .historical_corpus import AUTHORIZED_CORPUS
        if digest == AUTHORIZED_CORPUS.sha256:
            raise ValueError('Reference is not an import.')
        destination = project_folder / "imports" / digest / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.is_file():
            shutil.copy2(path, destination)
        return destination
    return [replace(source, path=preserve(source.path),
                    strategy_path=preserve(source.strategy_path) if source.strategy_path else None)
            for source in sources]


def _historical_record_id(record: BibliographicRecord) -> str:
    identity = (
        record.normalized_pmid
        or record.normalized_doi
        or f"{record.normalized_title}|{record.year}|{record.input_order}"
    )
    return "HIST-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16].upper()


def _detect_delimiter(text: str, path: Path) -> str:
    if path.suffix.casefold() == ".tsv":
        return "\t"
    try:
        return csv.Sniffer().sniff(text[:65536], delimiters=",\t;").delimiter
    except csv.Error:
        return ","


def detect_historical_rescue_flags(path: Path, count: int) -> list[bool]:
    """Conservatively detect explicit historical full-text failures.

    Empty or ambiguous values are never treated as failures. A reviewer can add
    those records manually from the historical library in the app.
    """

    flags = [False] * count
    if path.suffix.casefold() not in {".csv", ".tsv", ".txt"}:
        return flags
    text = read_text(path)
    delimiter = _detect_delimiter(text, path)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return flags
    status_tokens = (
        "fulltext",
        "textocompleto",
        "pdf",
        "acceso",
        "access",
        "retriev",
        "obtenid",
        "descarga",
        "download",
    )
    fields = [
        field
        for field in reader.fieldnames
        if any(token in normalize_header(field) for token in status_tokens)
    ]
    if not fields:
        return flags
    negative_phrases = (
        "no disponible",
        "not available",
        "unavailable",
        "no obtenido",
        "not retrieved",
        "sin acceso",
        "no access",
        "no encontrado",
        "not found",
        "pendiente",
        "pending",
        "failed",
        "fallido",
        "paywall",
        "no full text",
        "no pdf",
        "solicitar",
    )
    for index, row in enumerate(reader):
        if index >= count:
            break
        values = [clean(row.get(field, "")).casefold() for field in fields]
        explicit_negative = any(
            value in {"no", "0", "false"}
            or any(phrase in value for phrase in negative_phrases)
            for value in values
            if value
        )
        flags[index] = explicit_negative
    return flags


def _historical_rows(records: list[BibliographicRecord], rescue_flags: list[bool]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for index, record in enumerate(records):
        rescue = bool(rescue_flags[index]) if index < len(rescue_flags) else False
        rows.append(
            {
                "record_id": _historical_record_id(record),
                "title": record.title,
                "abstract": record.abstract,
                "authors": record.authors,
                "year": record.year,
                "journal": record.journal,
                "doi": record.normalized_doi,
                "pmid": record.normalized_pmid,
                "publication_types": record.publication_types,
                "url": record.url,
                "source_databases": "HISTORICAL_PUBMED",
                "source_record_ids": record.source_record_id,
                "retrieval_dates": record.retrieval_date,
                "source_files": record.source_file,
                "raw_record_count": 1,
                "merge_basis": "",
                "duplicate_status": "HISTORICAL_INDEX",
                "matched_historical_id": "",
                "duplicate_basis": "",
                "duplicate_resolution": "PREVIOUSLY_SCREENED",
                "duplicate_comment": "",
                "historical_origin": 1,
                "historical_status": "PREVIOUSLY_SCREENED_NOT_RESCREENED",
                "rescue_suggested": int(rescue),
                "screening_order": "",
                "screening_status": "",
                "fulltext_status": "TO_RESCUE" if rescue else "NOT_TRACKED",
                "fulltext_notes": (
                    'Explicit unavailability marker.'
                    if rescue
                    else ""
                ),
            }
        )
    return rows


def load_historical_index(
    historical_path: Path,
    expected_count: int | None = None,
    historical_status: str = "PREVIOUSLY_SCREENED_NOT_RESCREENED",
) -> tuple[list[BibliographicRecord], list[dict[str, object]], dict[str, object]]:
    """Load and validate a protected historical index without changing its source file."""

    historical_path = historical_path.expanduser().resolve()
    if not historical_path.is_file():
        raise FileNotFoundError(f"Index missing: {historical_path}")
    records = load_records(historical_path, "HISTORICAL_PUBMED")
    if expected_count is not None:
        if len(records) != expected_count:
            raise ValueError(
                'Historical index contains '
                f"{len(records):,} records; expected "
                f"{expected_count:,}."
            )
        pmids = [record.normalized_pmid for record in records]
        if any(not pmid for pmid in pmids):
            raise ValueError(f"Index of {expected_count:,} has empty PMIDs.")
        if len(pmids) != len(set(pmids)):
            raise ValueError(f"Index of {expected_count:,} has duplicate PMIDs.")
    rescue_flags = detect_historical_rescue_flags(historical_path, len(records))
    rows = _historical_rows(records, rescue_flags)
    for row in rows:
        row["historical_status"] = historical_status
    summary = {
        "historical_record_count": len(records),
        "historical_sha256": sha256_file(historical_path),
        "historical_source_file": historical_path.name,
        "historical_rescue_suggested": sum(rescue_flags),
    }
    return records, rows, summary


def _new_result_rows(results: list) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    screening_order = 0
    for result in results:
        row = dict(result_row(result))
        status = str(row["duplicate_status"])
        if status == NEW_RECORD:
            screening_order += 1
        row.update(
            duplicate_resolution="",
            duplicate_comment="",
            historical_origin=0,
            historical_status="",
            rescue_suggested=0,
            screening_order=screening_order if status == NEW_RECORD else "",
            screening_status="PENDING" if status == NEW_RECORD else "",
            exclusion_reason="",
            screening_comment="",
            screening_reviewer="",
            screening_date="",
            fulltext_status="NOT_TRACKED",
            fulltext_path="",
            fulltext_source="",
            fulltext_notes="",
            fulltext_date="",
            final_status="",
            final_exclusion_reason="",
            final_comment="",
            final_reviewer="",
            final_date="",
        )
        rows.append(row)
    return rows


def prepare_initial_import(
    historical_path: Path | None,
    sources: list[SourceSpec],
    progress: ProgressCallback | None = None,
    expected_historical_count: int | None = None,
    historical_status: str = "PREVIOUSLY_SCREENED_NOT_RESCREENED",
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]], dict[str, object]]:
    """Load all sources and return database-ready rows without modifying inputs."""

    notify = progress or (lambda _message: None)
    if not sources:
        raise ValueError('Add an export.')

    notify('Checking read-only index…')
    historical_records, historical_rows, historical_summary = (
        load_historical_index(historical_path, expected_historical_count, historical_status)
        if historical_path is not None else ([], [], {"historical_record_count": 0})
    )

    all_new_records: list[BibliographicRecord] = []
    import_rows: list[dict[str, object]] = []
    per_source: dict[str, int] = {}
    for source in sources:
        path = source.path.expanduser().resolve()
        notify(f"Importando {source.source_database}: {path.name}")
        records = load_records(
            path,
            source.source_database,
            source.retrieval_date,
            source.requested_format,
            allow_empty=source.retrieval_method == "API" and source.total_available == 0,
        )
        if source.total_available and source.total_available > len(records):
            raise ValueError(
                f"Download from {source.source_database} incomplete: provider reported "
                f"{source.total_available:,} results; saved {len(records):,}. "
                'Increase limit or import the full export.'
            )
        all_new_records.extend(records)
        per_source[source.source_database] = per_source.get(source.source_database, 0) + len(records)
        strategy_name = ""
        strategy_hash = ""
        if source.strategy_path:
            strategy = source.strategy_path.expanduser().resolve()
            if not strategy.is_file():
                raise FileNotFoundError(f"Strategy missing: {strategy}")
            strategy_name = strategy.name
            strategy_hash = sha256_file(strategy)
        import_rows.append(
            {
                "source_database": source.source_database,
                "source_file": path.name,
                "source_path": str(path),
                "source_sha256": sha256_file(path),
                "import_format": detect_format(path, source.requested_format),
                "search_date": source.search_date.strip(),
                "retrieval_date": source.retrieval_date.strip(),
                "strategy_file": strategy_name,
                "strategy_sha256": strategy_hash,
                "records_retrieved": len(records),
                "retrieval_method": source.retrieval_method,
                "query_text": source.query_text,
                "total_available": source.total_available or len(records),
                "notes": source.notes,
            }
        )

    notify('Comparing identifiers…')
    results, summary = deduplicate(all_new_records, historical_records)
    summary = {
        **summary,
        **historical_summary,
        "records_retrieved_by_source": dict(sorted(per_source.items())),
        "policy": historical_status,
    }
    notify('Preparing queues…')
    return (
        historical_rows,
        _new_result_rows(results),
        import_rows,
        summary,
    )
