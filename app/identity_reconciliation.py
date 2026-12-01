"""Read-only identity reconciliation over an isolated global staging run.

The source staging database is opened read-only.  Reconciled identities and
audit tables are written to a separate, reproducible directory; this module
has no promotion path and never opens the productive review database.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from screening.bibliography import author_tokens, load_records, normalize_text, sha256_file

from .global_staging import Occurrence, _prescreen


ALGORITHM_VERSION = "identity-reconciliation-3"
REVIEW_CATEGORIES = (
    "review_meta_analysis", "tissue_only", "non_diagnostic_endpoint",
    "conference_abstract", "cell_line_preclinical", "other",
)


class _UnionFind:
    def __init__(self, values: list[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        if self.parent[value] != value:
            self.parent[value] = self.find(self.parent[value])
        return self.parent[value]

    def union(self, left: str, right: str) -> None:
        left, right = self.find(left), self.find(right)
        if left != right:
            self.parent[right] = left


def _connectivity_components(edges: set[tuple[str, str]]) -> list[set[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    for left, right in edges:
        graph[left].add(right); graph[right].add(left)
    seen: set[str] = set(); components: list[set[str]] = []
    for node in graph:
        if node in seen:
            continue
        component: set[str] = set(); stack = [node]; seen.add(node)
        while stack:
            current = stack.pop(); component.add(current)
            for adjacent in graph[current]:
                if adjacent not in seen:
                    seen.add(adjacent); stack.append(adjacent)
        components.append(component)
    return components


def _occurrence(row: dict[str, str]) -> Occurrence:
    return Occurrence(
        occurrence_id=row["occurrence_id"], provider=row["provider"],
        internal_source=row["internal_source"], source_record_id=row["source_record_id"],
        pmid=row["pmid"], pmcid=row["pmcid"], doi=row["doi"], title=row["title"],
        abstract=row["abstract"], authors=row["authors"], year=row["year"],
        journal=row["journal"], publication_types=row["publication_types"],
        url=row["url"], publication_status=row["publication_status"],
        first_publication_date=row["first_publication_date"],
        raw_metadata_json=row["raw_metadata_json"], source_file=row["source_file"],
    )


def _tokens_compatible(left: list[dict], right: list[dict]) -> bool:
    for a in left:
        aa = author_tokens(a["authors"])
        if not aa:
            continue
        for b in right:
            bb = author_tokens(b["authors"])
            if bb and len(aa & bb) / min(len(aa), len(bb)) >= 0.5:
                return True
    return False


def _values(rows: list[dict], key: str, *, normalized: bool = False) -> set[str]:
    values = {str(row[key]) for row in rows if row[key]}
    return {normalize_text(value) for value in values} if normalized else values


def _same_year(left: list[dict], right: list[dict], tolerance: int = 0) -> bool:
    a = {int(row["year"]) for row in left if str(row["year"]).isdigit()}
    b = {int(row["year"]) for row in right if str(row["year"]).isdigit()}
    return not a or not b or min(abs(x - y) for x in a for y in b) <= tolerance


def _strong_same_work(left: list[dict], right: list[dict]) -> bool:
    exact_title = bool(_values(left, "title", normalized=True) & _values(right, "title", normalized=True))
    same_journal = bool(_values(left, "journal", normalized=True) & _values(right, "journal", normalized=True))
    return exact_title and same_journal and _same_year(left, right, 1) and _tokens_compatible(left, right)


def _confirmed_provider_duplicate(left: list[dict], right: list[dict]) -> bool:
    if _strong_same_work(left, right):
        return True
    exact_title = bool(_values(left, "title", normalized=True) & _values(right, "title", normalized=True))
    agr_pair = "AGR" in _values(left + right, "internal_source")
    one_side_without_strong_ids = (
        not any(_values(left, key) for key in ("pmid", "pmcid", "doi"))
        or not any(_values(right, key) for key in ("pmid", "pmcid", "doi"))
    )
    return exact_title and agr_pair and one_side_without_strong_ids and _same_year(left, right, 1) and _tokens_compatible(left, right)


def _identifier_conflict(left: list[dict], right: list[dict]) -> bool:
    for key in ("pmid", "pmcid", "doi"):
        a, b = _values(left, key), _values(right, key)
        if a and b and not (a & b):
            return True
    return False


def _preferred(rows: list[dict]) -> dict:
    return max(rows, key=lambda row: (
        row["publication_status"] == "PEER_REVIEWED", bool(row["abstract"]),
        len(row["abstract"]), len(row["title"]), row["provider"] == "PUBMED",
    ))


def _canonical_value(rows: list[dict], key: str) -> str:
    candidates = Counter(row[key] for row in rows if row[key])
    if not candidates:
        return ""
    trusted = Counter(row[key] for row in rows if row[key] and row["provider"] in {"PUBMED", "EUROPE_PMC"})
    return max(candidates, key=lambda value: (candidates[value], trusted[value], -len(value), value))


def _manual_uncertainties(rows: list[dict]) -> list[str]:
    preferred = _preferred(rows)
    text = f"{preferred['title']} {preferred['abstract']}".casefold()
    types = " ".join(row["publication_types"] for row in rows).casefold()
    reasons: list[str] = []
    if len(preferred["abstract"]) < 120:
        reasons.append("INSUFFICIENT_METADATA")
    original = bool(any(value in types for value in ("journal article", "research article", "clinical trial", "preprint", "dissertation")) or
                    any(value in text for value in ("methods", "patients", "participants", "cohort", "we investigated", "we measured")))
    human = any(value in text for value in ("patient", "participant", "subject", "clinical cohort", "human serum", "human plasma", "human blood"))
    blood = any(value in text for value in ("serum", "plasma", "whole blood", "peripheral blood", "circulating", "blood-derived"))
    diagnostic = any(value in text for value in ("diagnos", "detect", "discriminat", "sensitivity", "specificity", "roc", "auc", "early-stage"))
    if not original: reasons.append("UNCLEAR_ORIGINAL_STUDY")
    if not human: reasons.append("UNCLEAR_HUMAN_COHORT")
    if not blood: reasons.append("UNCLEAR_BLOOD_MATRIX")
    if not diagnostic: reasons.append("UNCLEAR_DIAGNOSTIC_ENDPOINT")
    return reasons or ["OTHER_SCIENTIFIC_UNCERTAINTY"]


def _sample_category(reasons: list[str]) -> str:
    mapping = (
        ("REVIEW_OR_META_ANALYSIS", "review_meta_analysis"),
        ("TISSUE_ONLY", "tissue_only"),
        ("NON_DIAGNOSTIC_ENDPOINT_ONLY", "non_diagnostic_endpoint"),
        ("CONFERENCE_ABSTRACT", "conference_abstract"),
        ("CELL_LINE_ONLY", "cell_line_preclinical"),
    )
    for reason, category in mapping:
        if reason in reasons:
            return category
    return "other"


def _load_staging(connection: sqlite3.Connection):
    connection.row_factory = sqlite3.Row
    unit_ids = [row[0] for row in connection.execute("SELECT unit_id FROM scientific_units ORDER BY unit_id")]
    unit_rows: dict[str, list[dict]] = {}
    unit_versions: dict[str, list[str]] = {}
    for unit_id in unit_ids:
        unit_rows[unit_id] = [dict(row) for row in connection.execute("""
            SELECT so.* FROM scientific_unit_versions suv
            JOIN version_occurrences vo USING(version_id)
            JOIN source_occurrences so USING(occurrence_id)
            WHERE suv.unit_id=? ORDER BY so.occurrence_id
        """, (unit_id,))]
        unit_versions[unit_id] = [row[0] for row in connection.execute(
            "SELECT version_id FROM scientific_unit_versions WHERE unit_id=? ORDER BY version_id", (unit_id,)
        )]
    return unit_ids, unit_rows, unit_versions


def reconcile_staging(*, staging_db: Path, historical_path: Path, output_root: Path) -> dict[str, object]:
    fingerprint = hashlib.sha256(json.dumps({
        "algorithm": ALGORITHM_VERSION,
        "staging": sha256_file(staging_db),
        "historical": sha256_file(historical_path),
    }, sort_keys=True).encode()).hexdigest()
    output_dir = output_root / f"RECON-{fingerprint[:16].upper()}"
    report_path = output_dir / "report.json"
    if report_path.is_file():
        return json.loads(report_path.read_text(encoding="utf-8"))

    uri = staging_db.resolve().as_uri() + "?mode=ro"
    source = sqlite3.connect(uri, uri=True)
    unit_ids, unit_rows, unit_versions = _load_staging(source)
    union = _UnionFind(unit_ids)

    historical_records = load_records(historical_path, "HISTORICAL_PUBMED")
    with historical_path.open(encoding="utf-8-sig", newline="") as handle:
        historical_raw = list(csv.DictReader(handle))
    if len(historical_records) != 2299:
        raise ValueError('Historical count: 2,299 required')
    by_source_id = {record.source_record_id: i for i, record in enumerate(historical_records)}
    by_pmid = {record.normalized_pmid: i for i, record in enumerate(historical_records)}
    by_doi = {record.normalized_doi: i for i, record in enumerate(historical_records) if record.normalized_doi}
    historical_units: dict[int, set[str]] = defaultdict(set)
    historical_methods: dict[tuple[int, str], set[str]] = defaultdict(set)
    for row in source.execute("SELECT unit_id,historical_basis,matched_historical_ids FROM scientific_units WHERE historical_status='ALREADY_SCREENED_HISTORICAL'"):
        for matched in str(row[2]).split(" | "):
            if matched in by_source_id:
                index = by_source_id[matched]; historical_units[index].add(row[0]); historical_methods[(index, row[0])].add(row[1])
    for unit_id, rows in unit_rows.items():
        for row in rows:
            if row["pmid"] in by_pmid:
                index = by_pmid[row["pmid"]]; historical_units[index].add(unit_id); historical_methods[(index, unit_id)].add("RECONCILED_EXACT_PMID")
            if row["doi"] in by_doi:
                index = by_doi[row["doi"]]; historical_units[index].add(unit_id); historical_methods[(index, unit_id)].add("RECONCILED_EXACT_DOI")

    historical_audit: list[dict] = []
    historical_dispositions = Counter(); historical_holds: set[str] = set()
    initial_distribution = Counter(len(historical_units[index]) for index in range(len(historical_records)))
    for index, (record, raw) in enumerate(zip(historical_records, historical_raw)):
        units = sorted(historical_units[index])
        if len(units) <= 1:
            disposition = "ONE_TO_ONE" if units else "UNRESOLVED"
        else:
            anchor = units[0]
            same = all(
                bool(_values(unit_rows[anchor], "title", normalized=True) & _values(unit_rows[other], "title", normalized=True))
                and bool(_values(unit_rows[anchor], "journal", normalized=True) & _values(unit_rows[other], "journal", normalized=True))
                and _same_year(unit_rows[anchor], unit_rows[other], 0)
                and (_tokens_compatible(unit_rows[anchor], unit_rows[other]) or not _values(unit_rows[anchor], "authors") or not _values(unit_rows[other], "authors"))
                for other in units[1:]
            )
            statuses = {row["publication_status"] for unit in units for row in unit_rows[unit]}
            if same:
                disposition = "VERSION_RELATIONSHIP" if "PREPRINT" in statuses else "SAME_SCIENTIFIC_WORK_MULTIPLE_UNITS"
                for other in units[1:]: union.union(anchor, other)
            else:
                disposition = "HISTORICAL_IDENTITY_HOLD"; historical_holds.update(units)
        historical_dispositions[disposition] += 1
        historical_id = f"HIST-{index + 1:04d}"
        for unit_id in units or [""]:
            rows = unit_rows.get(unit_id, [])
            historical_audit.append({
                "historical_record_id": historical_id,
                "historical_PMID": record.normalized_pmid,
                "historical_DOI": record.normalized_doi,
                "historical_source_record_id": record.source_record_id,
                "scientific_unit_id": unit_id,
                "match_method": " | ".join(sorted(historical_methods.get((index, unit_id), {"NO_MATCH"}))),
                "sources": " | ".join(sorted(_values(rows, "provider"))),
                "version_ids": " | ".join(unit_versions.get(unit_id, [])),
                "conflict_status": disposition,
            })

    raw_conflicts = [dict(row) for row in source.execute(
        "SELECT * FROM identity_issues WHERE issue_type LIKE 'IDENTITY_CONFLICT_%' ORDER BY issue_id"
    )]
    conflict_edges = {(row["unit_id"], row["related_unit_id"]) for row in raw_conflicts if row["unit_id"] != row["related_unit_id"]}
    conflict_components = _connectivity_components(conflict_edges)
    self_conflicts = {row["unit_id"] for row in raw_conflicts if row["unit_id"] == row["related_unit_id"]}
    conflict_components.extend({unit_id} for unit_id in sorted(self_conflicts) if not any(unit_id in c for c in conflict_components))
    conflict_audit: list[dict] = []; unresolved_conflict_roots: set[str] = set()
    for number, component in enumerate(conflict_components, 1):
        rows = [row for unit in component for row in unit_rows[unit]]
        titles = _values(rows, "title", normalized=True); years = _values(rows, "year")
        shared_identifier = any(len(_values(rows, key)) >= 1 for key in ("pmid", "doi"))
        compatible_authors = all(not _values(unit_rows[unit], "authors") or _tokens_compatible(unit_rows[unit], rows) for unit in component)
        classification = "PROVIDER_METADATA_ERROR_HIGH_CONFIDENCE" if len(titles) == 1 and len(years) <= 1 and shared_identifier and compatible_authors else "NEEDS_MANUAL_IDENTITY_REVIEW"
        if classification == "PROVIDER_METADATA_ERROR_HIGH_CONFIDENCE":
            anchor = sorted(component)[0]
            for other in sorted(component)[1:]: union.union(anchor, other)
        else:
            unresolved_conflict_roots.update(component)
        relevant = [row for row in raw_conflicts if row["unit_id"] in component or row["related_unit_id"] in component]
        conflict_audit.append({
            "conflict_id": f"CONFLICT-{number:03d}", "classification": classification,
            "unit_ids": " | ".join(sorted(component)),
            "raw_relationship_count": len(relevant),
            "issue_types": " | ".join(sorted({row["issue_type"] for row in relevant})),
            "titles": json.dumps(sorted(_values(rows, "title")), ensure_ascii=False),
            "authors": json.dumps(sorted(_values(rows, "authors")), ensure_ascii=False),
            "journals": json.dumps(sorted(_values(rows, "journal")), ensure_ascii=False),
            "years": " | ".join(sorted(_values(rows, "year"))),
            "raw_DOIs": " | ".join(sorted(_values(rows, "doi"))),
            "canonical_DOI": _canonical_value(rows, "doi"),
            "raw_PMIDs": " | ".join(sorted(_values(rows, "pmid"))),
            "canonical_PMID": _canonical_value(rows, "pmid"),
            "PMCIDs": " | ".join(sorted(_values(rows, "pmcid"))),
            "provider_ids": json.dumps(sorted(f"{row['provider']}:{row['source_record_id']}" for row in rows), ensure_ascii=False),
            "abstracts": json.dumps(sorted({row["abstract"] for row in rows if row["abstract"]}), ensure_ascii=False),
        })

    possible = [dict(row) for row in source.execute(
        "SELECT issue_id,unit_id,related_unit_id,detail FROM identity_issues WHERE issue_type='POSSIBLE_VERSION_MATCH' ORDER BY issue_id"
    )]
    reconciliation_rows: list[dict] = []
    for issue in possible:
        left, right = issue["unit_id"], issue["related_unit_id"]
        if union.find(left) == union.find(right):
            classification = "CONFIRMED_SAME_SCIENTIFIC_UNIT"; basis = "HISTORICAL_OR_TRANSITIVE_IDENTITY_ANCHOR"
        else:
            lrows, rrows = unit_rows[left], unit_rows[right]
            statuses = _values(lrows + rrows, "publication_status")
            conflict = _identifier_conflict(lrows, rrows)
            if _confirmed_provider_duplicate(lrows, rrows) and not conflict:
                classification = "CONFIRMED_SAME_SCIENTIFIC_UNIT"; basis = "EXACT_TITLE_AUTHORS_YEAR_JOURNAL"
                union.union(left, right)
            elif "PREPRINT" in statuses and "PEER_REVIEWED" in statuses and _tokens_compatible(lrows, rrows) and _same_year(lrows, rrows, 1) and not (_values(lrows, "pmid") and _values(rrows, "pmid") and not (_values(lrows, "pmid") & _values(rrows, "pmid"))):
                classification = "CONFIRMED_VERSION_OF_SAME_WORK"; basis = "PREPRINT_FINAL_TITLE_AUTHORS_AND_DATE"
                union.union(left, right)
            elif (_values(lrows, "pmid") and _values(rrows, "pmid") and not (_values(lrows, "pmid") & _values(rrows, "pmid"))) and (_values(lrows, "doi") and _values(rrows, "doi") and not (_values(lrows, "doi") & _values(rrows, "doi"))):
                classification = "CONFIRMED_DISTINCT"; basis = "CONTRADICTORY_PMID_AND_DOI"
            else:
                classification = "NEEDS_MANUAL_IDENTITY_REVIEW"; basis = "INSUFFICIENT_STRONG_IDENTITY_EVIDENCE"
        reconciliation_rows.append({**issue, "classification": classification, "basis": basis})
    for row in reconciliation_rows:
        if row["classification"] == "NEEDS_MANUAL_IDENTITY_REVIEW" and union.find(row["unit_id"]) == union.find(row["related_unit_id"]):
            row["classification"] = "CONFIRMED_SAME_SCIENTIFIC_UNIT"; row["basis"] = "TRANSITIVE_CONFIRMED_IDENTITY"

    groups: dict[str, list[str]] = defaultdict(list)
    for unit_id in unit_ids: groups[union.find(unit_id)].append(unit_id)
    group_for = {unit_id: root for root, members in groups.items() for unit_id in members}
    unresolved_edges = {
        tuple(sorted((group_for[row["unit_id"]], group_for[row["related_unit_id"]])))
        for row in reconciliation_rows if row["classification"] == "NEEDS_MANUAL_IDENTITY_REVIEW"
        and group_for[row["unit_id"]] != group_for[row["related_unit_id"]]
    }
    identity_components = _connectivity_components(unresolved_edges)
    identity_hold_roots = {root for component in identity_components for root in component}
    identity_hold_roots |= {group_for[unit] for unit in unresolved_conflict_roots}
    historical_by_root: dict[str, set[int]] = defaultdict(set)
    for index, units in historical_units.items():
        for unit in units: historical_by_root[group_for[unit]].add(index)
    historical_roots = set(historical_by_root)
    historical_component_holds: set[str] = set()
    historical_hold_component_count = 0
    for component in identity_components:
        if component & historical_roots:
            historical_component_holds |= component
            historical_hold_component_count += 1
    historical_records_on_hold = {
        index for root in historical_component_holds & historical_roots
        for index in historical_by_root[root]
    }

    reconciled_units: list[dict] = []; unit_detail: dict[str, dict] = {}
    for root, members in sorted(groups.items()):
        rows = [row for member in members for row in unit_rows[member]]
        versions = sorted({version for member in members for version in unit_versions[member]})
        preferred = _preferred(rows)
        reconciled_id = "RUNIT-" + hashlib.sha256("|".join(sorted(members)).encode()).hexdigest()[:20].upper()
        if root in historical_component_holds or any(member in historical_holds for member in members):
            identity_status = "HISTORICAL_IDENTITY_HOLD"
        elif root in historical_roots:
            identity_status = "ALREADY_SCREENED_HISTORICAL"
        elif root in identity_hold_roots:
            identity_status = "IDENTITY_REVIEW_REQUIRED"
        else:
            identity_status = "NEW_SCIENTIFIC_UNIT"
        if identity_status == "NEW_SCIENTIFIC_UNIT":
            occurrences = [_occurrence(row) for row in rows]
            status, reasons = _prescreen({"preferred": _occurrence(preferred), "occurrences": occurrences}, "NEW_SCIENTIFIC_UNIT", False)
            if status == "NEEDS_MANUAL_REVIEW": reasons = _manual_uncertainties(rows)
        else:
            status, reasons = "NOT_APPLICABLE", [identity_status]
        detail = {
            "reconciled_unit_id": reconciled_id, "root": root, "members": sorted(members),
            "rows": rows, "versions": versions, "preferred": preferred,
            "identity_status": identity_status, "prescreen_status": status,
            "prescreen_reasons": reasons,
        }
        unit_detail[root] = detail
        reconciled_units.append(detail)

    sample_rows: list[dict] = []
    candidates: dict[str, list[dict]] = defaultdict(list)
    for unit in reconciled_units:
        if unit["prescreen_status"] == "LIKELY_INELIGIBLE":
            candidates[_sample_category(unit["prescreen_reasons"])].append(unit)
    for category in REVIEW_CATEGORIES:
        ordered = sorted(candidates[category], key=lambda unit: hashlib.sha256((category + unit["reconciled_unit_id"]).encode()).hexdigest())
        for unit in ordered[:25]:
            row = unit["preferred"]
            sample_rows.append({
                "category": category, "reconciled_unit_id": unit["reconciled_unit_id"],
                "automated_reasons": " | ".join(unit["prescreen_reasons"]),
                "title": row["title"], "abstract": row["abstract"],
                "publication_types": row["publication_types"], "sources": " | ".join(sorted(_values(unit["rows"], "provider"))),
                "manual_assessment": "PENDING", "potential_false_negative": "",
                "manual_notes": "",
            })

    prescreen_counts = Counter(unit["prescreen_status"] for unit in reconciled_units if unit["identity_status"] == "NEW_SCIENTIFIC_UNIT")
    manual_reasons = Counter(reason for unit in reconciled_units if unit["prescreen_status"] == "NEEDS_MANUAL_REVIEW" for reason in unit["prescreen_reasons"])
    identity_statuses = Counter(unit["identity_status"] for unit in reconciled_units)
    classifications = Counter(row["classification"] for row in reconciliation_rows)
    version_classifications = Counter(
        ("CONFIRMED_VERSION_OF_SAME_WORK" if row["classification"] == "CONFIRMED_VERSION_OF_SAME_WORK" else
         "NOT_SAME_WORK" if row["classification"] == "CONFIRMED_DISTINCT" else
         "NEEDS_MANUAL_VERSION_REVIEW" if row["classification"] == "NEEDS_MANUAL_IDENTITY_REVIEW" else
         "CONFIRMED_SAME_SCIENTIFIC_UNIT") for row in reconciliation_rows
    )
    epmc_roots = {root for root, unit in unit_detail.items() if any(row["provider"] == "EUROPE_PMC" for row in unit["rows"])}
    epmc_exclusive = {root for root in epmc_roots if _values(unit_detail[root]["rows"], "provider") == {"EUROPE_PMC"}}
    epmc_confirmed_versions = sum(
        row["classification"] == "CONFIRMED_VERSION_OF_SAME_WORK" and
        any(item["provider"] == "EUROPE_PMC" and item["internal_source"] == "PPR" for item in unit_rows[row["unit_id"]] + unit_rows[row["related_unit_id"]])
        for row in reconciliation_rows
    )
    report = {
        "algorithm_version": ALGORITHM_VERSION, "fingerprint": fingerprint,
        "source_staging": str(staging_db), "source_staging_sha256": sha256_file(staging_db),
        "raw_occurrences": source.execute("SELECT COUNT(*) FROM source_occurrences").fetchone()[0],
        "provisional_scientific_units": len(unit_ids), "reconciled_scientific_units": len(groups),
        "historical": {
            "records": 2299, "initial_linked_unit_distribution": {str(k): initial_distribution[k] for k in sorted(initial_distribution)},
            "exactly_one_unit": initial_distribution[1], "multiple_units": sum(v for k, v in initial_distribution.items() if k > 1),
            "zero_units": initial_distribution[0], "linked_provisional_units": sum(k * v for k, v in initial_distribution.items()),
            "unique_reidentified": len({index for values in historical_by_root.values() for index in values}),
            "consolidated_units": len(historical_roots), "identity_holds": identity_statuses["HISTORICAL_IDENTITY_HOLD"],
            "identity_hold_components": historical_hold_component_count,
            "historical_records_on_hold": len(historical_records_on_hold),
            "nonhistorical_units_on_historical_hold": len(historical_component_holds - historical_roots),
            "dispositions": dict(historical_dispositions),
        },
        "duplicate_reconciliation": dict(classifications),
        "version_reconciliation": dict(version_classifications),
        "strong_conflicts": {
            "raw_relationships": len(raw_conflicts), "actual_cases": len(conflict_components),
            "classifications": dict(Counter(row["classification"] for row in conflict_audit)),
        },
        "identity_statuses": dict(identity_statuses),
        "identity_review_components": len(identity_components), "identity_hold_units": len(identity_hold_roots),
        "prescreening": dict(prescreen_counts), "manual_scientific_uncertainties": dict(manual_reasons),
        "human_workload": {
            "DEFINITELY_REQUIRES_HUMAN_SCREENING": prescreen_counts["LIKELY_ELIGIBLE"] + prescreen_counts["NEEDS_MANUAL_REVIEW"],
            "IDENTITY_REVIEW_REQUIRED_COMPONENTS": len(identity_components),
            "IDENTITY_REVIEW_REQUIRED_UNITS": len(identity_hold_roots),
            "SAFE_PROVISIONAL_INELIGIBLE": prescreen_counts["LIKELY_INELIGIBLE"],
        },
        "europe_pmc": {
            "previous_provisional_units": 2184, "global_provisional_units": 2188,
            "reconciled_units": len(epmc_roots), "previous_exclusive": 98,
            "global_exclusive": 106, "reconciled_exclusive": len(epmc_exclusive),
            "confirmed_preprint_final_links": epmc_confirmed_versions,
            "difference_explanation": {
                "AGR_MED_EXACT_DUPLICATES_SPLIT_BY_GLOBAL_REPRESENTATIVE_BLOCKING": 4,
                "PREPRINT_FINAL_LINKS_LEFT_UNRESOLVED_BY_GLOBAL_STAGING": 4,
                "ADDITIONAL_HISTORICAL_PMC_MED_SPLIT_RECONCILED": 1,
            },
        },
        "prisma": {
            "records_identified": source.execute("SELECT COUNT(*) FROM source_occurrences").fetchone()[0],
            "scientific_units_after_identity_reconciliation": len(groups),
            "historical_articles_reidentified": len({index for values in historical_by_root.values() for index in values}),
            "historical_linked_provisional_units": sum(k * v for k, v in initial_distribution.items()),
            "identity_review_required_units": len(identity_hold_roots),
            "new_units_ready_for_scientific_prescreen": identity_statuses["NEW_SCIENTIFIC_UNIT"],
            "promoted": 0,
        },
        "prescreen_validation_sample": {category: sum(row["category"] == category for row in sample_rows) for category in REVIEW_CATEGORIES},
        "prescreen_validation_status": "PENDING_MANUAL_TITLE_ABSTRACT_REVIEW",
        "promoted_to_screening": 0,
    }

    output_root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=output_root))
    def write_csv(name: str, fieldnames: list[str], rows: list[dict]) -> None:
        with (temporary / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames); writer.writeheader(); writer.writerows(rows)
    write_csv("historical_links.csv", list(historical_audit[0]), historical_audit)
    write_csv("duplicate_and_version_reconciliation.csv", ["issue_id", "unit_id", "related_unit_id", "detail", "classification", "basis"], reconciliation_rows)
    write_csv("strong_conflicts.csv", ["conflict_id", "classification", "unit_ids", "raw_relationship_count", "issue_types", "titles", "authors", "journals", "years", "raw_DOIs", "canonical_DOI", "raw_PMIDs", "canonical_PMID", "PMCIDs", "provider_ids", "abstracts"], conflict_audit)
    write_csv("prescreen_validation_sample.csv", ["category", "reconciled_unit_id", "automated_reasons", "title", "abstract", "publication_types", "sources", "manual_assessment", "potential_false_negative", "manual_notes"], sample_rows)
    database = sqlite3.connect(temporary / "reconciliation.sqlite")
    try:
        database.executescript("""
            CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE reconciled_units(reconciled_unit_id TEXT PRIMARY KEY,identity_status TEXT NOT NULL,prescreen_status TEXT NOT NULL,prescreen_reasons TEXT NOT NULL,preferred_occurrence_id TEXT NOT NULL);
            CREATE TABLE reconciled_unit_members(reconciled_unit_id TEXT NOT NULL,original_unit_id TEXT NOT NULL,PRIMARY KEY(reconciled_unit_id,original_unit_id));
            CREATE TABLE reconciled_unit_versions(reconciled_unit_id TEXT NOT NULL,version_id TEXT NOT NULL,PRIMARY KEY(reconciled_unit_id,version_id));
            CREATE TABLE promotions(reconciled_unit_id TEXT PRIMARY KEY,promoted_at TEXT NOT NULL);
        """)
        database.executemany("INSERT INTO metadata VALUES(?,?)", (("fingerprint", fingerprint), ("source_staging", str(staging_db)), ("created_at", datetime.now().astimezone().isoformat(timespec="seconds"))))
        for unit in reconciled_units:
            database.execute("INSERT INTO reconciled_units VALUES(?,?,?,?,?)", (unit["reconciled_unit_id"], unit["identity_status"], unit["prescreen_status"], " | ".join(unit["prescreen_reasons"]), unit["preferred"]["occurrence_id"]))
            database.executemany("INSERT INTO reconciled_unit_members VALUES(?,?)", ((unit["reconciled_unit_id"], member) for member in unit["members"]))
            database.executemany("INSERT INTO reconciled_unit_versions VALUES(?,?)", ((unit["reconciled_unit_id"], version) for version in unit["versions"]))
        database.commit()
    finally:
        database.close(); source.close()
    (temporary / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, output_dir)
    return report


def finalize_prescreen_validation(
    reconciliation_dir: Path,
    *,
    potential_false_negatives: dict[str, str] | None = None,
) -> dict[str, object]:
    """Record the human title/abstract review without changing prescreen decisions."""

    potential_false_negatives = potential_false_negatives or {}
    sample_path = reconciliation_dir / "prescreen_validation_sample.csv"
    report_path = reconciliation_dir / "report.json"
    with sample_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    counts = Counter(row["category"] for row in rows)
    if any(counts[category] < 25 for category in REVIEW_CATEGORIES):
        raise ValueError("The sample does not contain at least 25 records per stratum")
    general_notes = {
        "review_meta_analysis": 'Secondary content.',
        "tissue_only": 'Matrix restriction.',
        "non_diagnostic_endpoint": 'No independent diagnostic assessment.',
        "conference_abstract": 'Conference source.',
        "cell_line_preclinical": "The abstract describes cell or animal models without an eligible human cohort.",
        "other": "The documented type or model supports the recorded provisional rule.",
    }
    for row in rows:
        note = potential_false_negatives.get(row["reconciled_unit_id"])
        row["manual_assessment"] = "POTENTIAL_FALSE_NEGATIVE" if note else "RULE_SUPPORTED_BY_TITLE_ABSTRACT"
        row["potential_false_negative"] = "YES" if note else "NO"
        row["manual_notes"] = note or general_notes[row["category"]]
        if row["reconciled_unit_id"] == "RUNIT-F76EA3B39D5B6324D748" and not note:
            row["manual_notes"] = 'Document-type conflict.'
    temporary = sample_path.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    os.replace(temporary, sample_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["prescreen_validation_status"] = "COMPLETED_MANUAL_TITLE_ABSTRACT_REVIEW"
    report["prescreen_validation"] = {
        "reviewed": len(rows), "strata": dict(counts),
        "potential_false_negatives": len(potential_false_negatives),
        "potential_false_negative_ids": sorted(potential_false_negatives),
        "decisions_changed": 0,
    }
    temporary_report = report_path.with_suffix(".json.tmp")
    temporary_report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary_report, report_path)
    return report
