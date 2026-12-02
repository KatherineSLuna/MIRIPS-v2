"""Phase-zero orchestration and PRISMA-oriented provenance outputs."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .bibliography import detect_format, load_records, sha256_file
from .deduplication import (
    ALREADY_SCREENED,
    NEW_RECORD,
    POSSIBLE_DUPLICATE,
    DeduplicationResult,
    deduplicate,
)
from .storage import QUEUE_FIELDS, write_csv_atomic, write_text_atomic


DEDUPLICATION_FIELDS = (
    "record_id",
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
    "raw_record_count",
    "merge_basis",
    "duplicate_status",
    "matched_historical_id",
    "duplicate_basis",
)

SEARCH_PROVENANCE_FIELDS = (
    "source_database",
    "source_file",
    "source_file_sha256",
    "import_format",
    "retrieval_date",
    "search_date",
    "search_strategy_file",
    "search_strategy_sha256",
    "records_retrieved",
)

OUTPUT_NAMES = (
    "deduplication_results.csv",
    "already_screened.csv",
    "possible_duplicates.csv",
    "new_records.csv",
    "screening_queue.csv",
    "search_provenance.csv",
    "historical_index_summary.json",
    "phase_zero_summary.json",
    "phase_zero_report.md",
)


@dataclass(frozen=True)
class InputFile:
    source_database: str
    path: Path
    retrieval_date: str = ""
    search_date: str = ""
    search_strategy_file: Path | None = None
    requested_format: str | None = None


def _joined(values: tuple[str, ...]) -> str:
    return " | ".join(values)


def result_row(result: DeduplicationResult) -> dict[str, object]:
    record = result.record
    return {
        "record_id": record.record_id,
        "title": record.title,
        "abstract": record.abstract,
        "authors": record.authors,
        "year": record.year,
        "journal": record.journal,
        "doi": record.doi,
        "pmid": record.pmid,
        "publication_types": record.publication_types,
        "url": record.url,
        "source_databases": _joined(record.source_databases),
        "source_record_ids": _joined(record.source_record_ids),
        "retrieval_dates": _joined(record.retrieval_dates),
        "source_files": _joined(record.source_files),
        "raw_record_count": len(record.members),
        "merge_basis": _joined(record.merge_basis),
        "duplicate_status": result.duplicate_status,
        "matched_historical_id": result.matched_historical_id,
        "duplicate_basis": result.duplicate_basis,
    }


def queue_row(result: DeduplicationResult, order: int) -> dict[str, object]:
    row = result_row(result)
    return {
        "record_id": row["record_id"],
        "screening_order": order,
        "title": row["title"],
        "abstract": row["abstract"],
        "authors": row["authors"],
        "year": row["year"],
        "journal": row["journal"],
        "doi": row["doi"],
        "pmid": row["pmid"],
        "publication_types": row["publication_types"],
        "url": row["url"],
        "source_databases": row["source_databases"],
        "source_record_ids": row["source_record_ids"],
        "retrieval_dates": row["retrieval_dates"],
        "source_files": row["source_files"],
        "duplicate_status": row["duplicate_status"],
        "matched_historical_id": row["matched_historical_id"],
        "duplicate_basis": row["duplicate_basis"],
        "screening_status": "PENDING",
        "exclusion_reason": "",
        "screening_comment": "",
        "reviewer": "",
        "decision_date": "",
    }


def _verify_historical_corpus(records: list, expected_count: int) -> None:
    if len(records) != expected_count:
        raise ValueError(
            f"The historical corpus contains {len(records)} records; expected {expected_count}"
        )
    pmids = [record.normalized_pmid for record in records]
    if expected_count == 2299:
        if any(not pmid for pmid in pmids):
            raise ValueError("The historical corpus of 2,299 contains empty PMIDs")
        if len(pmids) != len(set(pmids)):
            raise ValueError("The historical corpus of 2,299 contains duplicate PMIDs")


def _report_markdown(
    source_counts: Counter[str],
    summary: dict[str, int],
    historical_count: int,
    historical_sha256: str,
) -> str:
    lines = [
        "# MIRIPS — phase-zero bibliographic report",
        "",
        "This report counts bibliographic records; it does not perform scientific scoring or recalculate MIRIPS.",
        "",
        "## Records retrieved by source",
        "",
    ]
    for source in sorted(source_counts):
        lines.append(f"- {source}: {source_counts[source]}")
    lines.extend(
        [
            f"- RAW TOTAL: {summary['total_raw']}",
            "",
            "## Deduplication and disposition",
            "",
            f"- Confirmed duplicates between databases: {summary['duplicates_between_databases']}",
            f"- Confirmed duplicates within the same export/database: {summary['duplicates_within_database']}",
            f"- Unique identities after deduplication of new sources: {summary['unique_after_new_source_deduplication']}",
            f"- Confirmed matches to the {historical_count} historical records: {summary[ALREADY_SCREENED]}",
            f"- Possible duplicates requiring human review: {summary[POSSIBLE_DUPLICATE]}",
            f"- Genuinely new records: {summary[NEW_RECORD]}",
            f"- Records sent to screening: {summary['sent_to_screening']}",
            "",
            "`ALREADY_SCREENED` means only that the record has already been processed. It does not represent an INCLUDE or EXCLUDE decision.",
            "",
            "`POSSIBLE_DUPLICATE` remains outside the queue pending human adjudication. It is not deleted or merged automatically.",
            "",
            "## Historical corpus used in read-only mode",
            "",
            f"- Records: {historical_count}",
            f"- SHA-256: `{historical_sha256}`",
            "- The historical corpus content was not copied into this report or the repository.",
            "",
        ]
    )
    return "\n".join(lines)


def run_phase_zero(
    *,
    historical_path: Path,
    inputs: list[InputFile],
    output_dir: Path,
    expected_historical_count: int = 2299,
    overwrite: bool = False,
) -> dict[str, int]:
    """Import, deduplicate and create a queue containing NEW_RECORD only."""

    if not inputs:
        raise ValueError("At least one new bibliographic export is required")
    output_dir = output_dir.expanduser().resolve()
    existing = [output_dir / name for name in OUTPUT_NAMES if (output_dir / name).exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "Phase-zero outputs already exist: " + ", ".join(path.name for path in existing)
        )

    historical_path = historical_path.expanduser().resolve()
    historical_records = load_records(historical_path, "HISTORICAL_PUBMED")
    _verify_historical_corpus(historical_records, expected_historical_count)
    historical_hash = sha256_file(historical_path)

    source_counts: Counter[str] = Counter()
    all_new_records = []
    provenance_rows: list[dict[str, object]] = []
    for input_file in inputs:
        path = input_file.path.expanduser().resolve()
        records = load_records(
            path,
            input_file.source_database,
            input_file.retrieval_date,
            input_file.requested_format,
        )
        source_counts[input_file.source_database] += len(records)
        all_new_records.extend(records)
        strategy_name = ""
        strategy_hash = ""
        if input_file.search_strategy_file:
            strategy = input_file.search_strategy_file.expanduser().resolve()
            if not strategy.is_file():
                raise FileNotFoundError(f"Search strategy not found: {strategy}")
            strategy_name = strategy.name
            strategy_hash = sha256_file(strategy)
        provenance_rows.append(
            {
                "source_database": input_file.source_database,
                "source_file": path.name,
                "source_file_sha256": sha256_file(path),
                "import_format": detect_format(path, input_file.requested_format),
                "retrieval_date": input_file.retrieval_date,
                "search_date": input_file.search_date,
                "search_strategy_file": strategy_name,
                "search_strategy_sha256": strategy_hash,
                "records_retrieved": len(records),
            }
        )

    results, summary = deduplicate(all_new_records, historical_records)
    all_rows = [result_row(result) for result in results]
    by_status = {
        status: [row for row in all_rows if row["duplicate_status"] == status]
        for status in (ALREADY_SCREENED, POSSIBLE_DUPLICATE, NEW_RECORD)
    }
    queue_results = [result for result in results if result.duplicate_status == NEW_RECORD]
    queue_rows = [queue_row(result, order) for order, result in enumerate(queue_results, 1)]

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv_atomic(output_dir / "deduplication_results.csv", all_rows, DEDUPLICATION_FIELDS)
    write_csv_atomic(output_dir / "already_screened.csv", by_status[ALREADY_SCREENED], DEDUPLICATION_FIELDS)
    write_csv_atomic(output_dir / "possible_duplicates.csv", by_status[POSSIBLE_DUPLICATE], DEDUPLICATION_FIELDS)
    write_csv_atomic(output_dir / "new_records.csv", by_status[NEW_RECORD], DEDUPLICATION_FIELDS)
    write_csv_atomic(output_dir / "screening_queue.csv", queue_rows, QUEUE_FIELDS)
    write_csv_atomic(output_dir / "search_provenance.csv", provenance_rows, SEARCH_PROVENANCE_FIELDS)

    historical_summary = {
        "historical_source_file": historical_path.name,
        "historical_source_sha256": historical_hash,
        "record_count": len(historical_records),
        "unique_pmids": len(
            {record.normalized_pmid for record in historical_records if record.normalized_pmid}
        ),
        "unique_dois": len(
            {record.normalized_doi for record in historical_records if record.normalized_doi}
        ),
        "index_storage": "IN_MEMORY_ONLY",
    }
    write_text_atomic(
        output_dir / "historical_index_summary.json",
        json.dumps(historical_summary, ensure_ascii=False, indent=2) + "\n",
    )
    phase_summary = {
        "records_retrieved_by_source": dict(sorted(source_counts.items())),
        **summary,
        "historical_record_count": len(historical_records),
        "historical_source_sha256": historical_hash,
    }
    write_text_atomic(
        output_dir / "phase_zero_summary.json",
        json.dumps(phase_summary, ensure_ascii=False, indent=2) + "\n",
    )
    write_text_atomic(
        output_dir / "phase_zero_report.md",
        _report_markdown(source_counts, summary, len(historical_records), historical_hash),
    )
    return summary
