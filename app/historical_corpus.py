"""Read-only, hash-pinned screening corpus. No scientific decisions are imported."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening.bibliography import load_records, sha256_file
from screening.deduplication import (
    ALREADY_SCREENED, POSSIBLE_DUPLICATE, build_historical_index,
    classify_against_historical, merge_confirmed_duplicates,
)


@dataclass(frozen=True)
class CorpusSpec:
    sha256: str
    records: int
    unique_dois: int


@dataclass(frozen=True)
class EvidenceSpec:
    sha256: str
    records: int = 142


AUTHORIZED_CORPUS = CorpusSpec(
    "d9dd1c23220a888fd94fa77ce455c9c03189495ff010047b5a09033c291d2405",
    2299, 2216,
)

AUTHORIZED_EVIDENCE = EvidenceSpec(
    "e8892828f7b04aa20f47e34a8c70d815dc6dd7a3a1876cbf6c65f8691aa7d4b0"
)


def outside_repository(path: Path) -> Path:
    path = path.expanduser().resolve()
    if any((parent / ".git").exists() for parent in (path.parent, *path.parents)):
        raise ValueError('Store data outside Git.')
    return path


def load_screening_corpus(path: Path, spec: CorpusSpec = AUTHORIZED_CORPUS):
    path = outside_repository(path)
    if not path.is_file():
        raise FileNotFoundError('Historical corpus unavailable.')
    if sha256_file(path) != spec.sha256:
        raise ValueError('Historical SHA-256 mismatch.')
    records = load_records(path, "HISTORICAL_SCREENING_CORPUS")
    pmids = [r.normalized_pmid for r in records]
    dois = [r.normalized_doi for r in records if r.normalized_doi]
    titles = [r.normalized_title for r in records]
    stats = dict(records=len(records), pmids_present=sum(bool(p) for p in pmids),
                 unique_pmids=len(set(pmids) - {""}), dois_present=len(dois),
                 unique_dois=len(set(dois)), titles_present=sum(bool(t) for t in titles),
                 unique_titles=len(set(titles) - {""}), missing_dois=len(records) - len(dois))
    if (len(records) != spec.records or stats["unique_pmids"] != spec.records
            or stats["pmids_present"] != spec.records
            or stats["unique_dois"] != spec.unique_dois or len(dois) != spec.unique_dois
            or stats["titles_present"] != spec.records):
        raise ValueError("The corpus does not match the authorised counts and identifiers.")
    # Verify again after parsing: never trust an index from a changing source.
    if sha256_file(path) != spec.sha256:
        raise ValueError('Changed during read.')
    return records, {**stats, "sha256": spec.sha256, "source_file": path.name}


def load_original_evidence(path: Path, spec: EvidenceSpec = AUTHORIZED_EVIDENCE):
    """Load the user-selected MIRIPS v1 evidence index without copying it."""

    path = outside_repository(path)
    if not path.is_file():
        raise FileNotFoundError(
            'Library unavailable. '
            "Select the source."
        )
    if sha256_file(path) != spec.sha256:
        raise ValueError(
            'Library SHA-256 mismatch. '
            "Select the correct file; the SHA-256 does not match."
        )
    records = load_records(path, "ORIGINAL_MIRIPS_EVIDENCE")
    pmids = [record.normalized_pmid for record in records]
    if (len(records) != spec.records or any(not pmid for pmid in pmids)
            or len(set(pmids)) != spec.records):
        raise ValueError(
            "ORIGINAL_MIRIPS_EVIDENCE must contain exactly "
            f"{spec.records} unique PMIDs."
        )
    if sha256_file(path) != spec.sha256:
        raise ValueError(
            'Changed during read.'
        )
    return records, {
        "records": len(records),
        "unique_pmids": len(set(pmids)),
        "sha256": spec.sha256,
        "source_file": path.name,
    }


def match_record(record, index):
    return classify_against_historical(merge_confirmed_duplicates([record])[0], index)


def audit_libraries(evidence, corpus):
    """Report real relationships, including conflicts; never edit memberships."""
    index = build_historical_index(corpus)
    rows = []
    for record in evidence:
        status, ids, basis = match_record(record, index)
        candidates = set(index.by_pmid.get(record.normalized_pmid, ())) | set(index.by_doi.get(record.normalized_doi, ()))
        conflicts = []
        for other in sorted(candidates, key=lambda r: r.source_record_id):
            for field in ("pmid", "doi"):
                left, right = getattr(record, "normalized_" + field), getattr(other, "normalized_" + field)
                if left and right and left != right:
                    conflicts.append({"field": field, "evidence": left, "corpus": right,
                                      "corpus_pmid": other.normalized_pmid})
        rows.append(dict(title=record.title, pmid=record.normalized_pmid, doi=record.normalized_doi,
                         status=status, corpus_ids=ids, basis=basis, identifier_discrepancies=conflicts,
                         source_database=record.source_database, source_file=record.source_file,
                         provenance='Not inferred from bibliography.'))
    return dict(evidence_count=len(evidence), corpus_count=len(corpus),
                confirmed_inside=sum(r["status"] == ALREADY_SCREENED for r in rows),
                not_confirmed=sum(r["status"] != ALREADY_SCREENED for r in rows),
                not_found=sum(r["status"] == "NEW_RECORD" for r in rows),
                ambiguous=sum(r["status"] == POSSIBLE_DUPLICATE for r in rows),
                rows=rows)
