"""Conservative historical and cross-database bibliographic deduplication."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

from .bibliography import (
    BibliographicRecord,
    author_tokens,
    clean,
    normalize_doi,
    normalize_pmid,
    normalize_text,
    title_block,
)


ALREADY_SCREENED = "ALREADY_SCREENED"
NEW_RECORD = "NEW_RECORD"
POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"
ALLOWED_DUPLICATE_STATUSES = {ALREADY_SCREENED, NEW_RECORD, POSSIBLE_DUPLICATE}


@dataclass(frozen=True)
class MergedRecord:
    """A confirmed bibliographic identity with every retrieval source retained."""

    record_id: str
    title: str
    abstract: str
    authors: str
    year: str
    journal: str
    doi: str
    pmid: str
    publication_types: str
    url: str
    source_databases: tuple[str, ...]
    source_record_ids: tuple[str, ...]
    retrieval_dates: tuple[str, ...]
    source_files: tuple[str, ...]
    members: tuple[BibliographicRecord, ...]
    merge_basis: tuple[str, ...]

    @property
    def normalized_title(self) -> str:
        return normalize_text(self.title)

    @property
    def normalized_journal(self) -> str:
        return normalize_text(self.journal)

    @property
    def author_token_set(self) -> set[str]:
        return author_tokens(self.authors)


@dataclass(frozen=True)
class DeduplicationResult:
    """Final classification of one confirmed new-source identity."""

    record: MergedRecord
    duplicate_status: str
    matched_historical_id: str
    duplicate_basis: str


class _UnionFind:
    def __init__(self, records: list[BibliographicRecord]) -> None:
        self.parent = list(range(len(records)))
        self.pmids = [{r.normalized_pmid} - {""} for r in records]
        self.dois = [{r.normalized_doi} - {""} for r in records]

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> bool:
        left_root = self.find(left)
        right_root = self.find(right)
        if len(self.pmids[left_root] | self.pmids[right_root]) > 1 or len(self.dois[left_root] | self.dois[right_root]) > 1:
            return False
        if left_root != right_root:
            self.parent[right_root] = left_root
            self.pmids[left_root] |= self.pmids[right_root]
            self.dois[left_root] |= self.dois[right_root]
        return True


def _metadata_compatibility(
    left: BibliographicRecord | MergedRecord,
    right: BibliographicRecord | MergedRecord,
) -> tuple[int, bool]:
    """Count supporting bibliographic dimensions and identify contradictions."""

    support = 0
    conflict = False
    if left.year and right.year:
        if left.year == right.year:
            support += 1
        else:
            conflict = True
    left_authors = left.author_token_set
    right_authors = right.author_token_set
    if left_authors and right_authors:
        if left_authors & right_authors:
            support += 1
        else:
            conflict = True
    left_journal = left.normalized_journal
    right_journal = right.normalized_journal
    if left_journal and right_journal:
        if left_journal == right_journal:
            support += 1
        else:
            conflict = True
    return support, conflict


def confirmed_bibliographic_match(
    left: BibliographicRecord | MergedRecord,
    right: BibliographicRecord | MergedRecord,
) -> bool:
    """Confirm an exact title with matching year/authors and no metadata contradiction."""

    if identifier_conflict(left, right):
        return False
    left_title = left.normalized_title
    right_title = right.normalized_title
    if not left_title or left_title != right_title or len(left_title) < 20:
        return False
    support, conflict = _metadata_compatibility(left, right)
    return bool(left.year and right.year and left.author_token_set and right.author_token_set
                and support >= 2 and not conflict)


def identifier_conflict(left, right) -> bool:
    return bool(
        (left.pmid and right.pmid and normalize_pmid(left.pmid) != normalize_pmid(right.pmid))
        or (left.doi and right.doi and normalize_doi(left.doi) != normalize_doi(right.doi))
    )


def possible_bibliographic_match(
    left: BibliographicRecord | MergedRecord,
    right: BibliographicRecord | MergedRecord,
) -> bool:
    """Flag plausible matches; never use this function for automatic merging."""

    left_title = left.normalized_title
    right_title = right.normalized_title
    if not left_title or not right_title:
        return False
    support, conflict = _metadata_compatibility(left, right)
    if left_title == right_title:
        return not confirmed_bibliographic_match(left, right)
    if conflict or support < 1:
        return False
    ratio = SequenceMatcher(None, left_title, right_title, autojunk=False).ratio()
    return ratio >= 0.92


def _best(values: list[str]) -> str:
    cleaned = sorted({clean(value) for value in values if clean(value)}, key=lambda value: (-len(value), value))
    return cleaned[0] if cleaned else ""


def _merged_record_id(members: list[BibliographicRecord]) -> str:
    pmids = sorted({record.normalized_pmid for record in members if record.normalized_pmid})
    dois = sorted({record.normalized_doi for record in members if record.normalized_doi})
    titles = sorted({record.normalized_title for record in members if record.normalized_title})
    if pmids:
        identity = "PMID:" + "|".join(pmids)
    elif dois:
        identity = "DOI:" + "|".join(dois)
    else:
        years = sorted({record.year for record in members if record.year})
        identity = "BIB:" + "|".join(titles + years)
    return "REC-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16].upper()


def merge_confirmed_duplicates(
    records: list[BibliographicRecord],
) -> list[MergedRecord]:
    """Merge exact identifiers and strongly corroborated exact-title records."""

    union = _UnionFind(records)
    pmid_index: dict[str, int] = {}
    doi_index: dict[str, int] = {}
    title_index: dict[str, list[int]] = defaultdict(list)
    merge_reasons: dict[tuple[int, int], str] = {}

    for index, record in enumerate(records):
        if record.normalized_pmid:
            previous = pmid_index.get(record.normalized_pmid)
            if previous is not None:
                if union.union(previous, index):
                    merge_reasons[tuple(sorted((previous, index)))] = "EXACT_PMID"
            else:
                pmid_index[record.normalized_pmid] = index
        if record.normalized_doi:
            previous = doi_index.get(record.normalized_doi)
            if previous is not None:
                if union.union(previous, index):
                    merge_reasons[tuple(sorted((previous, index)))] = "EXACT_DOI"
            else:
                doi_index[record.normalized_doi] = index
        if record.normalized_title:
            title_index[record.normalized_title].append(index)

    for indices in title_index.values():
        for position, left_index in enumerate(indices):
            for right_index in indices[position + 1 :]:
                if confirmed_bibliographic_match(records[left_index], records[right_index]) and union.union(left_index, right_index):
                    merge_reasons[tuple(sorted((left_index, right_index)))] = "BIBLIOGRAPHIC_EXACT"

    groups: dict[int, list[int]] = defaultdict(list)
    for index in range(len(records)):
        groups[union.find(index)].append(index)

    merged: list[MergedRecord] = []
    for indices in groups.values():
        members = [records[index] for index in sorted(indices)]
        reasons = sorted(
            {
                reason
                for pair, reason in merge_reasons.items()
                if pair[0] in indices and pair[1] in indices
            }
        )
        source_databases = tuple(sorted({member.source_database for member in members}))
        source_record_ids = tuple(
            sorted(
                {
                    f"{member.source_database}:{member.source_record_id}"
                    for member in members
                }
            )
        )
        retrieval_dates = tuple(sorted({member.retrieval_date for member in members if member.retrieval_date}))
        source_files = tuple(sorted({member.source_file for member in members}))
        merged.append(
            MergedRecord(
                record_id=_merged_record_id(members),
                title=_best([member.title for member in members]),
                abstract=_best([member.abstract for member in members]),
                authors=_best([member.authors for member in members]),
                year=_best([member.year for member in members]),
                journal=_best([member.journal for member in members]),
                doi=_best([normalize_doi(member.doi) for member in members]),
                pmid=_best([normalize_pmid(member.pmid) for member in members]),
                publication_types=" | ".join(
                    sorted({member.publication_types for member in members if member.publication_types})
                ),
                url=_best([member.url for member in members]),
                source_databases=source_databases,
                source_record_ids=source_record_ids,
                retrieval_dates=retrieval_dates,
                source_files=source_files,
                members=tuple(members),
                merge_basis=tuple(reasons),
            )
        )
    counts: dict[str, int] = defaultdict(int)
    for record in merged:
        counts[record.record_id] += 1
    merged = [replace(record, record_id=record.record_id + "-" + hashlib.sha256(
        (record.pmid + "|" + record.doi + "|" + record.normalized_title).encode()).hexdigest()[:8])
        if counts[record.record_id] > 1 else record for record in merged]
    return sorted(merged, key=lambda record: record.record_id)


def historical_identifier(record: BibliographicRecord) -> str:
    return record.normalized_pmid or record.normalized_doi or record.source_record_id


@dataclass
class HistoricalIndex:
    """Read-only in-memory lookup over the historical corpus."""

    records: tuple[BibliographicRecord, ...]
    by_pmid: dict[str, tuple[BibliographicRecord, ...]]
    by_doi: dict[str, tuple[BibliographicRecord, ...]]
    by_title: dict[str, tuple[BibliographicRecord, ...]]
    by_block: dict[str, tuple[BibliographicRecord, ...]]


def build_historical_index(records: list[BibliographicRecord]) -> HistoricalIndex:
    by_pmid_work: dict[str, list[BibliographicRecord]] = defaultdict(list)
    by_doi_work: dict[str, list[BibliographicRecord]] = defaultdict(list)
    by_title_work: dict[str, list[BibliographicRecord]] = defaultdict(list)
    by_block_work: dict[str, list[BibliographicRecord]] = defaultdict(list)
    for record in records:
        if record.normalized_pmid:
            by_pmid_work[record.normalized_pmid].append(record)
        if record.normalized_doi:
            by_doi_work[record.normalized_doi].append(record)
        if record.normalized_title:
            by_title_work[record.normalized_title].append(record)
            block = title_block(record.title)
            if block:
                by_block_work[block].append(record)
    freeze = lambda mapping: {key: tuple(values) for key, values in mapping.items()}
    return HistoricalIndex(
        records=tuple(records),
        by_pmid=freeze(by_pmid_work),
        by_doi=freeze(by_doi_work),
        by_title=freeze(by_title_work),
        by_block=freeze(by_block_work),
    )


def _member_exact_values(record: MergedRecord, attribute: str) -> set[str]:
    values = set()
    for member in record.members:
        value = getattr(member, attribute)
        if value:
            values.add(value)
    return values


def classify_against_historical(
    record: MergedRecord, index: HistoricalIndex
) -> tuple[str, str, str]:
    """Classify a merged record without importing historical decisions."""

    pmids = _member_exact_values(record, "normalized_pmid")
    exact_pmid_matches = {
        match
        for pmid in pmids
        for match in index.by_pmid.get(pmid, ())
    }
    if exact_pmid_matches:
        ids = sorted({historical_identifier(match) for match in exact_pmid_matches})
        doi_matches = {match for doi in _member_exact_values(record, "normalized_doi")
                       for match in index.by_doi.get(doi, ())}
        if len(exact_pmid_matches) > 1 or doi_matches - exact_pmid_matches:
            ids = sorted({historical_identifier(match) for match in exact_pmid_matches | doi_matches})
            return POSSIBLE_DUPLICATE, " | ".join(ids), "CONFLICTING_IDENTIFIERS"
        if any(identifier_conflict(record, match) for match in exact_pmid_matches):
            return POSSIBLE_DUPLICATE, " | ".join(ids), "CONFLICTING_IDENTIFIERS"
        return ALREADY_SCREENED, " | ".join(ids), "HISTORICAL_EXACT_PMID"

    dois = _member_exact_values(record, "normalized_doi")
    exact_doi_matches = {
        match
        for doi in dois
        for match in index.by_doi.get(doi, ())
    }
    if exact_doi_matches:
        ids = sorted({historical_identifier(match) for match in exact_doi_matches})
        if len(exact_doi_matches) > 1 or any(identifier_conflict(record, match) for match in exact_doi_matches):
            return POSSIBLE_DUPLICATE, " | ".join(ids), "CONFLICTING_IDENTIFIERS"
        return ALREADY_SCREENED, " | ".join(ids), "HISTORICAL_EXACT_DOI"

    exact_title_matches = index.by_title.get(record.normalized_title, ())
    confirmed = [
        match
        for match in exact_title_matches
        if confirmed_bibliographic_match(record, match)
    ]
    if len(confirmed) == 1:
        return (
            ALREADY_SCREENED,
            historical_identifier(confirmed[0]),
            "HISTORICAL_BIBLIOGRAPHIC_EXACT",
        )
    if len(confirmed) > 1:
        ids = sorted({historical_identifier(match) for match in confirmed})
        return POSSIBLE_DUPLICATE, " | ".join(ids), "MULTIPLE_HISTORICAL_BIBLIOGRAPHIC_MATCHES"
    if exact_title_matches:
        ids = sorted({historical_identifier(match) for match in exact_title_matches})
        return POSSIBLE_DUPLICATE, " | ".join(ids), "HISTORICAL_TITLE_EXACT_METADATA_AMBIGUOUS"

    block = title_block(record.title)
    possible = [
        match
        for match in index.by_block.get(block, ())
        if possible_bibliographic_match(record, match)
    ]
    if possible:
        ids = sorted({historical_identifier(match) for match in possible})
        return POSSIBLE_DUPLICATE, " | ".join(ids), "HISTORICAL_TITLE_SIMILAR"
    if not record.normalized_title:
        return POSSIBLE_DUPLICATE, "", "INSUFFICIENT_BIBLIOGRAPHIC_IDENTITY"
    return NEW_RECORD, "", "NO_CONFIRMED_HISTORICAL_MATCH"


def find_ambiguous_new_pairs(records: list[MergedRecord]) -> dict[str, set[str]]:
    """Return possible but unconfirmed links among new-source identities."""

    blocks: dict[str, list[MergedRecord]] = defaultdict(list)
    for record in records:
        block = title_block(record.title)
        if block:
            blocks[block].append(record)
        for prefix, value in (("PMID:", record.pmid), ("DOI:", record.doi)):
            if value:
                blocks[prefix + value].append(record)
    ambiguous: dict[str, set[str]] = defaultdict(set)
    for candidates in blocks.values():
        for position, left in enumerate(candidates):
            for right in candidates[position + 1 :]:
                shared_id = bool((left.pmid and left.pmid == right.pmid) or (left.doi and left.doi == right.doi))
                if shared_id or possible_bibliographic_match(left, right):
                    ambiguous[left.record_id].add(right.record_id)
                    ambiguous[right.record_id].add(left.record_id)
    return ambiguous


def deduplicate(
    new_records: list[BibliographicRecord], historical_records: list[BibliographicRecord]
) -> tuple[list[DeduplicationResult], dict[str, int]]:
    """Deduplicate new sources, then compare each identity with history."""

    merged = merge_confirmed_duplicates(new_records)
    historical_index = build_historical_index(historical_records)
    ambiguous_new = find_ambiguous_new_pairs(merged)
    results: list[DeduplicationResult] = []
    for record in merged:
        status, historical_id, basis = classify_against_historical(record, historical_index)
        if status == NEW_RECORD and record.record_id in ambiguous_new:
            status = POSSIBLE_DUPLICATE
            related = sorted(ambiguous_new[record.record_id])
            historical_id = " | ".join(related)
            basis = "NEW_SOURCE_TITLE_SIMILAR"
        results.append(
            DeduplicationResult(
                record=record,
                duplicate_status=status,
                matched_historical_id=historical_id,
                duplicate_basis=basis,
            )
        )
    status_counts = defaultdict(int)
    for result in results:
        status_counts[result.duplicate_status] += 1
    confirmed_removed = len(new_records) - len(merged)
    cross_database_removed = sum(
        max(0, len(record.members) - 1)
        for record in merged
        if len(record.source_databases) > 1
    )
    within_database_removed = confirmed_removed - cross_database_removed
    summary = {
        "total_raw": len(new_records),
        "confirmed_duplicates_removed": confirmed_removed,
        "duplicates_between_databases": cross_database_removed,
        "duplicates_within_database": within_database_removed,
        "unique_after_new_source_deduplication": len(merged),
        ALREADY_SCREENED: status_counts[ALREADY_SCREENED],
        POSSIBLE_DUPLICATE: status_counts[POSSIBLE_DUPLICATE],
        NEW_RECORD: status_counts[NEW_RECORD],
        "sent_to_screening": status_counts[NEW_RECORD],
    }
    return sorted(results, key=lambda result: result.record.record_id), summary
