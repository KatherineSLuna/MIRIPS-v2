"""Human review queues derived from an accepted identity reconciliation.

Both input databases are opened read-only.  The generated SQLite database and
CSV files remain inside the reconciliation staging directory and contain no
path that can promote records to the productive MIRIPS review database.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from screening.bibliography import normalize_doi, normalize_text, sha256_file


QUEUE_VERSION = "review-queues-2"
IDENTITY_ACTIONS = (
    "CONFIRM_SAME_SCIENTIFIC_WORK",
    "CONFIRM_DISTINCT_WORKS",
    "CONFIRM_VERSION_RELATIONSHIP",
    "CONFIRM_HISTORICAL_MATCH",
    "KEEP_UNRESOLVED",
)
ACCEPTED_SCREENING_COUNTS = {
    "HIGH_PRIORITY": 64,
    "MANUAL_REVIEW": 740,
    "RAPID_CONFIRMATION": 2200,
}

IDENTITY_FIELDS = (
    "component_id", "unit_count", "unit_ids", "provisional_unit_ids", "titles",
    "authors", "years", "journals", "PMIDs", "DOIs_original", "DOIs_normalized",
    "PMCIDs", "Scopus_EIDs", "Embase_accessions", "WoS_UTs", "Europe_PMC_IDs",
    "sources", "publication_versions", "abstracts", "suggested_relationship",
    "historical_links", "uncertainty_reason", "allowed_actions", "human_action",
)
SCREENING_FIELDS = (
    "task_id", "queue", "priority_tier", "queue_position", "reconciled_unit_id",
    "title", "abstract", "abstract_available", "authors", "year", "journal",
    "PMID", "DOI", "sources", "publication_status", "prescreen_category",
    "prescreen_reasons", "suggested_exclusion_reasons", "suggestion_is_decision",
    "decision_status", "human_decision", "blood_matrix_evidence",
    "diagnostic_endpoint_evidence", "study_design_evidence", "human_cohort_evidence",
    "miRNA_evidence", "historical_status", "preferred_version_id",
    "publication_versions", "publication_version_details", "alternative_version_count", "provenance",
)


class _UnionFind:
    def __init__(self, values: set[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        if self.parent[value] != value:
            self.parent[value] = self.find(self.parent[value])
        return self.parent[value]

    def union(self, left: str, right: str) -> None:
        left, right = self.find(left), self.find(right)
        if left != right:
            self.parent[right] = left


def _json(values: object) -> str:
    return json.dumps(values, ensure_ascii=False, sort_keys=True)


def _unique(rows: list[dict], key: str) -> list[str]:
    return sorted({str(row[key]) for row in rows if row.get(key)})


def _raw_dois(row: dict) -> set[str]:
    values: set[str] = set()
    try:
        payload = json.loads(row.get("raw_metadata_json") or "{}")
    except (TypeError, ValueError):
        payload = {}

    def visit(value: object, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                visit(child, str(child_key))
        elif isinstance(value, list):
            for child in value:
                visit(child, key)
        elif "doi" in key.casefold() and value:
            values.add(str(value).strip())

    visit(payload)
    if not values and row.get("doi"):
        values.add(str(row["doi"]))
    return values


def _sentences(value: str) -> list[str]:
    clean = re.sub(r"<[^>]+>", " ", value or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    return [part.strip() for part in re.split(r"(?<=[.!?;])\s+", clean) if part.strip()]


def _evidence(rows: list[dict], pattern: str) -> str:
    regex = re.compile(pattern, re.I)
    matches: list[str] = []
    for row in rows:
        for sentence in _sentences(f"{row.get('title', '')}. {row.get('abstract', '')}"):
            if regex.search(sentence):
                excerpt = sentence if len(sentence) <= 360 else sentence[:357] + "..."
                labelled = f"{row['provider']}:{row['source_record_id']}: {excerpt}"
                if labelled not in matches:
                    matches.append(labelled)
                if len(matches) == 3:
                    return " | ".join(matches)
    return "NOT_EXPLICIT_IN_AVAILABLE_METADATA"


def _suggested_exclusions(reasons: list[str], rows: list[dict]) -> list[str]:
    mapping = {
        "REVIEW_OR_META_ANALYSIS": "REVIEW_METAANALYSIS",
        "CONFERENCE_ABSTRACT": "CONFERENCE_ABSTRACT_ONLY",
        "TISSUE_ONLY": "TISSUE_ONLY",
        "CELL_LINE_ONLY": "CELL_LINE_ONLY",
        "ANIMAL_ONLY": "ANIMAL_ONLY",
        "EDITORIAL": "EDITORIAL",
        "PATENT": "PATENT",
    }
    suggestions = [mapping[reason] for reason in reasons if reason in mapping]
    if "NON_DIAGNOSTIC_ENDPOINT_ONLY" in reasons:
        text = " ".join(f"{row.get('title', '')} {row.get('abstract', '')}" for row in rows).casefold()
        if re.search(r"response to|treatment response|chemoresistan|radioresistan|treatment monitoring", text):
            suggestions.append("THERAPY_RESPONSE_ONLY")
        elif re.search(r"prognos|survival|recurrence|follow-up", text):
            suggestions.append("PROGNOSIS_ONLY")
        else:
            suggestions.append("NON_DIAGNOSTIC_ENDPOINT")
    return sorted(set(suggestions)) or ["OTHER"]


def validate_screening_counts(counts: dict[str, int], expected: dict[str, int]) -> None:
    """Reject incomplete or overlapping queue partitions."""

    if set(counts) != set(expected) or counts != expected:
        raise ValueError(f"Conteos of screening inesperados: {counts}; esperado: {expected}")
    if sum(counts.values()) != sum(expected.values()):
        raise ValueError('Queue partition mismatch')


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _load_occurrences(source: sqlite3.Connection) -> tuple[dict[str, list[dict]], dict[str, list[str]]]:
    source.row_factory = sqlite3.Row
    rows_by_unit: dict[str, list[dict]] = defaultdict(list)
    versions_by_unit: dict[str, list[str]] = defaultdict(list)
    query = """
        SELECT suv.unit_id AS provisional_unit_id,suv.version_id,suv.is_preferred,so.*
        FROM scientific_unit_versions suv
        JOIN version_occurrences vo USING(version_id)
        JOIN source_occurrences so USING(occurrence_id)
        ORDER BY suv.unit_id,suv.version_id,so.occurrence_id
    """
    for item in source.execute(query):
        row = dict(item)
        rows_by_unit[row["provisional_unit_id"]].append(row)
        if row["version_id"] not in versions_by_unit[row["provisional_unit_id"]]:
            versions_by_unit[row["provisional_unit_id"]].append(row["version_id"])
    return rows_by_unit, versions_by_unit


def _preferred(rows: list[dict], occurrence_id: str) -> dict:
    for row in rows:
        if row["occurrence_id"] == occurrence_id:
            return row
    raise ValueError(f"Occurrence missing: {occurrence_id}")


def _version_details(rows: list[dict]) -> list[dict[str, object]]:
    details: list[dict[str, object]] = []
    for version_id in sorted({row["version_id"] for row in rows}):
        version_rows = [row for row in rows if row["version_id"] == version_id]
        details.append({
            "version_id": version_id,
            "preferred": any(bool(row["is_preferred"]) for row in version_rows),
            "publication_statuses": _unique(version_rows, "publication_status"),
            "titles": _unique(version_rows, "title"),
            "PMIDs": _unique(version_rows, "pmid"), "DOIs": _unique(version_rows, "doi"),
            "sources": _unique(version_rows, "provider"),
            "provider_record_ids": sorted({f"{row['provider']}:{row['source_record_id']}" for row in version_rows}),
        })
    return details


def prepare_review_queues(
    *,
    staging_db: Path,
    reconciliation_dir: Path,
    expected_screening_counts: dict[str, int] | None = None,
) -> dict[str, object]:
    """Create identity and scientific review queues without product promotion."""

    reconciliation_db = reconciliation_dir / "reconciliation.sqlite"
    reconciliation_report_path = reconciliation_dir / "report.json"
    if not reconciliation_db.is_file() or not reconciliation_report_path.is_file():
        raise FileNotFoundError('Reconciliation missing')
    reconciliation_report = json.loads(reconciliation_report_path.read_text(encoding="utf-8"))
    if sha256_file(staging_db) != reconciliation_report["source_staging_sha256"]:
        raise ValueError('Staging mismatch')

    fingerprint = hashlib.sha256(_json({
        "algorithm": QUEUE_VERSION,
        "staging": sha256_file(staging_db),
        "reconciliation": sha256_file(reconciliation_db),
    }).encode()).hexdigest()
    output_dir = reconciliation_dir / "review_queues" / f"QUEUE-{fingerprint[:16].upper()}"
    report_path = output_dir / "queue_report.json"
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if expected_screening_counts is not None:
            validate_screening_counts(report["screening_queue_counts"], expected_screening_counts)
        return report

    source = sqlite3.connect(staging_db.resolve().as_uri() + "?mode=ro", uri=True)
    reconciled = sqlite3.connect(reconciliation_db.resolve().as_uri() + "?mode=ro", uri=True)
    reconciled.row_factory = sqlite3.Row
    try:
        rows_by_unit, versions_by_unit = _load_occurrences(source)
        reconciled_units = {row["reconciled_unit_id"]: dict(row) for row in reconciled.execute(
            "SELECT * FROM reconciled_units ORDER BY reconciled_unit_id"
        )}
        members: dict[str, list[str]] = defaultdict(list)
        reconciled_for_provisional: dict[str, str] = {}
        for row in reconciled.execute("SELECT * FROM reconciled_unit_members ORDER BY reconciled_unit_id,original_unit_id"):
            members[row["reconciled_unit_id"]].append(row["original_unit_id"])
            reconciled_for_provisional[row["original_unit_id"]] = row["reconciled_unit_id"]
        versions: dict[str, list[str]] = defaultdict(list)
        for row in reconciled.execute("SELECT * FROM reconciled_unit_versions ORDER BY reconciled_unit_id,version_id"):
            versions[row["reconciled_unit_id"]].append(row["version_id"])
    finally:
        source.close()
        reconciled.close()

    unit_rows = {
        unit_id: [row for member in members[unit_id] for row in rows_by_unit[member]]
        for unit_id in reconciled_units
    }
    historical_links: dict[str, set[str]] = defaultdict(set)
    with (reconciliation_dir / "historical_links.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["scientific_unit_id"] in reconciled_for_provisional:
                historical_links[reconciled_for_provisional[row["scientific_unit_id"]]].add(row["historical_record_id"])

    unresolved: list[dict] = []
    with (reconciliation_dir / "duplicate_and_version_reconciliation.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["classification"] == "NEEDS_MANUAL_IDENTITY_REVIEW":
                left = reconciled_for_provisional[row["unit_id"]]
                right = reconciled_for_provisional[row["related_unit_id"]]
                if left != right:
                    unresolved.append({**row, "left": left, "right": right})

    hold_ids = {
        unit_id for unit_id, row in reconciled_units.items()
        if row["identity_status"] in {"IDENTITY_REVIEW_REQUIRED", "HISTORICAL_IDENTITY_HOLD"}
    }
    union = _UnionFind(hold_ids)
    for issue in unresolved:
        union.union(issue["left"], issue["right"])
    components: dict[str, set[str]] = defaultdict(set)
    for unit_id in hold_ids:
        components[union.find(unit_id)].add(unit_id)

    identity_rows: list[dict] = []
    for number, component in enumerate(sorted(components.values(), key=lambda values: sorted(values)), 1):
        component_ids = sorted(component)
        rows = [row for unit_id in component_ids for row in unit_rows[unit_id]]
        component_issues = [issue for issue in unresolved if issue["left"] in component or issue["right"] in component]
        statuses = set(_unique(rows, "publication_status"))
        linked_history = sorted({value for unit_id in component for value in historical_links[unit_id]})
        normalized_titles_by_unit = [
            {normalize_text(row["title"]) for row in unit_rows[unit_id] if row["title"]}
            for unit_id in component_ids
        ]
        if linked_history:
            suggested = "POSSIBLE_HISTORICAL_MATCH"
        elif "PREPRINT" in statuses and "PEER_REVIEWED" in statuses:
            suggested = "POSSIBLE_VERSION_RELATIONSHIP"
        elif normalized_titles_by_unit and set.intersection(*normalized_titles_by_unit):
            suggested = "POSSIBLE_SAME_SCIENTIFIC_WORK"
        else:
            suggested = "UNRESOLVED_IDENTITY"
        raw_dois = sorted({doi for row in rows for doi in _raw_dois(row)})
        normalized_dois = sorted({normalize_doi(value) for value in raw_dois if normalize_doi(value)} | set(_unique(rows, "doi")))
        reasons = [{"issue_id": issue["issue_id"], "detail": issue["detail"], "basis": issue["basis"]} for issue in component_issues]
        identity_rows.append({
            "component_id": f"IDENTITY-{number:03d}", "unit_count": len(component_ids),
            "unit_ids": _json(component_ids),
            "provisional_unit_ids": _json(sorted({member for unit_id in component_ids for member in members[unit_id]})),
            "titles": _json(_unique(rows, "title")), "authors": _json(_unique(rows, "authors")),
            "years": _json(_unique(rows, "year")), "journals": _json(_unique(rows, "journal")),
            "PMIDs": _json(_unique(rows, "pmid")), "DOIs_original": _json(raw_dois),
            "DOIs_normalized": _json(normalized_dois), "PMCIDs": _json(_unique(rows, "pmcid")),
            "Scopus_EIDs": _json(sorted({row["source_record_id"] for row in rows if row["provider"] == "SCOPUS"})),
            "Embase_accessions": _json(sorted({row["source_record_id"] for row in rows if row["provider"] == "EMBASE"})),
            "WoS_UTs": _json(sorted({row["source_record_id"] for row in rows if row["provider"] == "WOS"})),
            "Europe_PMC_IDs": _json(sorted({row["source_record_id"] for row in rows if row["provider"] == "EUROPE_PMC"})),
            "sources": _json(_unique(rows, "provider")),
            "publication_versions": _json({unit_id: versions[unit_id] for unit_id in component_ids}),
            "abstracts": _json(_unique(rows, "abstract")), "suggested_relationship": suggested,
            "historical_links": _json(linked_history), "uncertainty_reason": _json(reasons),
            "allowed_actions": " | ".join(IDENTITY_ACTIONS), "human_action": "",
        })

    screening_rows: list[dict] = []
    for unit_id, item in reconciled_units.items():
        if item["identity_status"] != "NEW_SCIENTIFIC_UNIT":
            continue
        rows = unit_rows[unit_id]
        preferred = _preferred(rows, item["preferred_occurrence_id"])
        reasons = [value for value in item["prescreen_reasons"].split(" | ") if value]
        if item["prescreen_status"] == "LIKELY_ELIGIBLE":
            queue, tier = "HIGH_PRIORITY", 1
        elif item["prescreen_status"] == "NEEDS_MANUAL_REVIEW":
            queue, tier = "MANUAL_REVIEW", 2 if len(preferred["abstract"]) >= 120 else 3
        elif item["prescreen_status"] == "LIKELY_INELIGIBLE":
            queue, tier = "RAPID_CONFIRMATION", 4
        else:
            raise ValueError(f"Unexpected prescreening status for {unit_id}: {item['prescreen_status']}")
        source_ids = sorted({f"{row['provider']}:{row['source_record_id']}" for row in rows})
        screening_rows.append({
            "task_id": "SCREEN-" + unit_id.removeprefix("RUNIT-"), "queue": queue,
            "priority_tier": tier, "queue_position": 0, "reconciled_unit_id": unit_id,
            "title": preferred["title"], "abstract": preferred["abstract"],
            "abstract_available": "YES" if preferred["abstract"] else "NO",
            "authors": preferred["authors"], "year": preferred["year"], "journal": preferred["journal"],
            "PMID": preferred["pmid"] or (next(iter(_unique(rows, "pmid")), "")),
            "DOI": preferred["doi"] or (next(iter(_unique(rows, "doi")), "")),
            "sources": " | ".join(_unique(rows, "provider")),
            "publication_status": preferred["publication_status"],
            "prescreen_category": item["prescreen_status"], "prescreen_reasons": " | ".join(reasons),
            "suggested_exclusion_reasons": " | ".join(_suggested_exclusions(reasons, rows)) if queue == "RAPID_CONFIRMATION" else "",
            "suggestion_is_decision": "NO", "decision_status": "PENDING_HUMAN_DECISION", "human_decision": "",
            "blood_matrix_evidence": _evidence(rows, r"\bserum\b|\bplasma\b|whole blood|peripheral blood|circulating|blood-derived|serum-derived|plasma-derived"),
            "diagnostic_endpoint_evidence": _evidence(rows, r"diagnos|detect|discriminat|sensitivity|specificity|roc curve|\bauc\b|early-stage|prognos|survival|recurrence|response to|treatment response|follow-up"),
            "study_design_evidence": _evidence(rows, r"methods?|patients?|participants?|cohort|case.control|cross-sectional|prospective|retrospective|systematic review|meta-analysis|cell line|in vitro|mice|mouse|murine|xenograft"),
            "human_cohort_evidence": _evidence(rows, r"patients?|participants?|subjects?|clinical cohort|human serum|human plasma|human blood"),
            "miRNA_evidence": _evidence(rows, r"micro.?rna|\bmirna|\bmir[- ]?\d"),
            "historical_status": item["identity_status"],
            "preferred_version_id": preferred["version_id"], "publication_versions": _json(versions[unit_id]),
            "publication_version_details": _json(_version_details(rows)),
            "alternative_version_count": max(0, len(versions[unit_id]) - 1), "provenance": _json(source_ids),
        })

    screening_rows.sort(key=lambda row: (
        int(row["priority_tier"]),
        -int(row["abstract_available"] == "YES"),
        -len(str(row["abstract"])),
        normalize_text(str(row["title"])),
        str(row["reconciled_unit_id"]),
    ))
    queue_positions = Counter()
    for row in screening_rows:
        queue_positions[row["queue"]] += 1
        row["queue_position"] = queue_positions[row["queue"]]

    screening_counts = dict(Counter(row["queue"] for row in screening_rows))
    if expected_screening_counts is not None:
        validate_screening_counts(screening_counts, expected_screening_counts)
    historical_identity_units = sum(bool(historical_links[unit_id]) for unit_id in hold_ids)
    external_identity_units = len(hold_ids) - historical_identity_units
    historical_unique = int(reconciliation_report["historical"]["unique_reidentified"])
    clear_new = len(screening_rows)
    reconciled_total = int(reconciliation_report["reconciled_scientific_units"])
    if historical_unique + clear_new + external_identity_units != reconciled_total:
        raise ValueError('Identity partition mismatch')
    if len(identity_rows) != int(reconciliation_report["identity_review_components"]):
        raise ValueError("The identity queue does not contain all expected components")

    candidate_ids = {"PPR708330", "PPR508834", "PPR610481", "PPR395592"}
    candidate_tasks = sorted({
        row["task_id"] for row in screening_rows
        if any(identifier in row["provenance"] for identifier in candidate_ids)
    })
    suggestions = Counter(
        value for row in screening_rows if row["queue"] == "RAPID_CONFIRMATION"
        for value in row["suggested_exclusion_reasons"].split(" | ") if value
    )
    abstract_counts = {
        queue: dict(Counter(row["abstract_available"] for row in screening_rows if row["queue"] == queue))
        for queue in ACCEPTED_SCREENING_COUNTS
    }
    versioned_tasks = [row for row in screening_rows if int(row["alternative_version_count"]) > 0]
    report = {
        "algorithm_version": QUEUE_VERSION, "fingerprint": fingerprint,
        "source_staging_sha256": sha256_file(staging_db),
        "source_reconciliation_sha256": sha256_file(reconciliation_db),
        "partition": {
            "scientific_units_reconciled": reconciled_total,
            "historical_unique": historical_unique, "clear_new": clear_new,
            "identity_review_units_total_nonadditive": len(hold_ids),
            "historical_units_with_identity_review": historical_identity_units,
            "external_identity_unresolved": external_identity_units,
            "additive_equation": f"{historical_unique} + {clear_new} + {external_identity_units} = {reconciled_total}",
        },
        "identity_components": len(identity_rows),
        "identity_component_sizes": [row["unit_count"] for row in identity_rows],
        "identity_units": len(hold_ids), "identity_allowed_actions": list(IDENTITY_ACTIONS),
        "screening_queue_counts": screening_counts,
        "screening_queue_total": len(screening_rows),
        "suggested_exclusion_reasons": dict(sorted(suggestions.items())),
        "abstract_availability": abstract_counts,
        "publication_versions": {
            "tasks_with_alternative_versions": len(versioned_tasks),
            "preprint_final_tasks": sum(
                "PREPRINT" in {item["publication_status"] for item in unit_rows[row["reconciled_unit_id"]]}
                and "PEER_REVIEWED" in {item["publication_status"] for item in unit_rows[row["reconciled_unit_id"]]}
                for row in versioned_tasks
            ),
            "separate_tasks_created_for_alternative_versions": 0,
        },
        "europe_pmc": {
            "scientific_units": reconciliation_report["europe_pmc"]["reconciled_units"],
            "exclusive_supplementary": reconciliation_report["europe_pmc"]["reconciled_exclusive"],
            "audited_candidate_tasks": candidate_tasks,
            "audited_candidates_in_screening_queue": len(candidate_tasks),
        },
        "scientific_suggestions_are_decisions": False,
        "product_database_opened": False, "promotions": 0,
    }

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=output_dir.parent))
    try:
        _write_csv(temporary / "identity_review_queue.csv", IDENTITY_FIELDS, identity_rows)
        _write_csv(temporary / "scientific_screening_queue.csv", SCREENING_FIELDS, screening_rows)
        database = sqlite3.connect(temporary / "review_queues.sqlite")
        try:
            database.executescript("""
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE identity_review_queue(
                    component_id TEXT PRIMARY KEY,payload_json TEXT NOT NULL,
                    human_action TEXT CHECK(human_action IS NULL OR human_action IN (
                      'CONFIRM_SAME_SCIENTIFIC_WORK','CONFIRM_DISTINCT_WORKS',
                      'CONFIRM_VERSION_RELATIONSHIP','CONFIRM_HISTORICAL_MATCH','KEEP_UNRESOLVED'))
                );
                CREATE TABLE scientific_screening_queue(
                    task_id TEXT PRIMARY KEY,reconciled_unit_id TEXT UNIQUE NOT NULL,
                    queue TEXT NOT NULL CHECK(queue IN ('HIGH_PRIORITY','MANUAL_REVIEW','RAPID_CONFIRMATION')),
                    priority_tier INTEGER NOT NULL,payload_json TEXT NOT NULL,
                    suggestion_is_decision INTEGER NOT NULL DEFAULT 0 CHECK(suggestion_is_decision=0),
                    human_decision TEXT NULL
                );
                CREATE TABLE screening_queue_provenance(
                    task_id TEXT NOT NULL,occurrence_id TEXT NOT NULL,provider TEXT NOT NULL,
                    source_record_id TEXT NOT NULL,version_id TEXT NOT NULL,
                    PRIMARY KEY(task_id,occurrence_id,version_id)
                );
                CREATE TABLE promotions(task_id TEXT PRIMARY KEY,promoted_at TEXT NOT NULL);
            """)
            database.executemany("INSERT INTO metadata VALUES(?,?)", (
                ("fingerprint", fingerprint), ("source_staging", str(staging_db)),
                ("source_reconciliation", str(reconciliation_db)),
            ))
            database.executemany(
                "INSERT INTO identity_review_queue VALUES(?,?,NULL)",
                ((row["component_id"], _json(row)) for row in identity_rows),
            )
            database.executemany(
                "INSERT INTO scientific_screening_queue VALUES(?,?,?,?,?,0,NULL)",
                ((row["task_id"], row["reconciled_unit_id"], row["queue"], row["priority_tier"], _json(row)) for row in screening_rows),
            )
            provenance_rows = []
            for row in screening_rows:
                for occurrence in unit_rows[row["reconciled_unit_id"]]:
                    provenance_rows.append((
                        row["task_id"], occurrence["occurrence_id"], occurrence["provider"],
                        occurrence["source_record_id"], occurrence["version_id"],
                    ))
            database.executemany("INSERT INTO screening_queue_provenance VALUES(?,?,?,?,?)", provenance_rows)
            database.commit()
        finally:
            database.close()
        (temporary / "queue_report.json").write_text(_json(report), encoding="utf-8")
        os.replace(temporary, output_dir)
    except Exception:
        for child in temporary.iterdir():
            child.unlink()
        temporary.rmdir()
        raise
    return report
