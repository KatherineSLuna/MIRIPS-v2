"""Persistent, isolated multi-source staging for bibliographic identification.

This module never opens or writes the productive MIRIPS review database.  It
stores source occurrences, publication versions and scientific units in a
standalone SQLite database so that promotion can remain a separate, explicit
future operation.
"""

from __future__ import annotations

import csv
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

from screening.bibliography import (
    BibliographicRecord,
    author_tokens,
    clean,
    load_records,
    normalize_doi,
    normalize_pmid,
    normalize_text,
    normalize_year,
    sha256_file,
    title_block,
)
from screening.deduplication import confirmed_bibliographic_match, possible_bibliographic_match

from .api_clients import (
    ApiCredentials,
    CSV_FIELDS,
    SCOPUS_STANDARD_FIELDS,
    _search_pubmed,
    _search_scopus,
)


PARSER_VERSION = "global-staging-3"
EUROPE_PMC_AUDITED_CANDIDATES = {"PPR708330", "PPR508834", "PPR610481", "PPR395592"}
EP_DEBUG_FIELDS = (
    "Internal Source", "Europe PMC ID", "PMCID", "Publication Status",
    "First Publication Date", "Raw Metadata JSON",
)
NORMALIZED_FIELDS = (
    "Provider", "Internal Source", "Source Record ID", "PMID", "PMCID", "DOI",
    "Title", "Abstract", "Authors", "Year", "Journal", "Publication Types", "URL",
    "Publication Status", "First Publication Date", "Raw Metadata JSON",
)
PRIMARY_PROVIDERS = ("PUBMED", "EMBASE", "SCOPUS", "WOS")
ALL_PROVIDERS = (*PRIMARY_PROVIDERS, "EUROPE_PMC")


@dataclass(frozen=True)
class SourceExport:
    provider: str
    path: Path
    query: str
    endpoint: str
    search_date: str = "2026-09-26"
    expected_count: int = 0
    original_paths: tuple[Path, ...] = ()
    supplementary: bool = False


@dataclass(frozen=True)
class Occurrence:
    occurrence_id: str
    provider: str
    internal_source: str
    source_record_id: str
    pmid: str
    pmcid: str
    doi: str
    title: str
    abstract: str
    authors: str
    year: str
    journal: str
    publication_types: str
    url: str
    publication_status: str
    first_publication_date: str
    raw_metadata_json: str
    source_file: str

    @property
    def normalized_title(self) -> str:
        return normalize_text(self.title)

    @property
    def author_token_set(self) -> set[str]:
        return author_tokens(self.authors)

    def bibliographic(self) -> BibliographicRecord:
        return BibliographicRecord(
            title=self.title, abstract=self.abstract, authors=self.authors, year=self.year,
            journal=self.journal, doi=self.doi, pmid=self.pmid,
            publication_types=self.publication_types, url=self.url,
            source_database=self.provider, source_record_id=self.source_record_id,
            retrieval_date="", source_file=self.source_file, input_order=0,
        )


class _UnionFind:
    def __init__(self, count: int) -> None:
        self.parent = list(range(count))

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        left, right = self.find(left), self.find(right)
        if left != right:
            self.parent[right] = left


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def _sha_text(value: str, length: int = 20) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length].upper()


def _pmcid(value: object) -> str:
    match = re.search(r"PMC\s*\d+", clean(value), re.I)
    return re.sub(r"\s+", "", match.group(0)).upper() if match else ""


def _publication_status(types: str, internal_source: str) -> str:
    folded = f"{types} {internal_source}".casefold()
    if internal_source.upper() == "PPR" or "preprint" in folded:
        return "PREPRINT"
    if internal_source.upper() == "ETH" or "dissertation" in folded or "thesis" in folded:
        return "DISSERTATION"
    if internal_source.upper() == "PAT" or "patent" in folded:
        return "PATENT"
    if re.search(r"journal article|research.article|article|review|editorial|letter", folded):
        return "PEER_REVIEWED"
    return "OTHER"


def _write_csv(path: Path, rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=NORMALIZED_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _normal_row(provider: str, row: dict[str, object], **extra: object) -> dict[str, object]:
    types = clean(row.get("Publication Types"))
    internal = clean(extra.get("internal_source"))
    return {
        "Provider": provider,
        "Internal Source": internal,
        "Source Record ID": clean(extra.get("source_record_id") or row.get("Source Record ID")),
        "PMID": normalize_pmid(row.get("PMID")),
        "PMCID": _pmcid(extra.get("pmcid")),
        "DOI": normalize_doi(row.get("DOI")),
        "Title": clean(row.get("Title")),
        "Abstract": clean(row.get("Abstract")),
        "Authors": clean(row.get("Authors")),
        "Year": normalize_year(row.get("Year") or extra.get("first_publication_date")),
        "Journal": clean(row.get("Journal")),
        "Publication Types": types,
        "URL": clean(row.get("URL")),
        "Publication Status": clean(extra.get("publication_status")) or _publication_status(types, internal),
        "First Publication Date": clean(extra.get("first_publication_date")),
        "Raw Metadata JSON": clean(extra.get("raw_metadata_json")),
    }


def acquire_pubmed(path: Path, query: str, credentials: ApiCredentials) -> int:
    rows, total, _ = _search_pubmed(query, 9999, credentials, lambda _message: None)
    _write_csv(path, (_normal_row("PUBMED", row, internal_source="MED") for row in rows))
    if len(rows) != total:
        raise ValueError(f"PubMed incompleto: {len(rows)} of {total}")
    return total


def acquire_scopus(path: Path, query: str, credentials: ApiCredentials) -> int:
    rows, total, _ = _search_scopus(query, 10000, credentials, lambda _message: None)
    normalized = []
    for row in rows:
        raw = {key: row.get(key, "") for key in SCOPUS_STANDARD_FIELDS}
        normalized.append(_normal_row(
            "SCOPUS", row, internal_source="SCOPUS", source_record_id=row.get("Scopus EID") or row.get("Source Record ID"),
            first_publication_date=row.get("Publication Date"), raw_metadata_json=json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ))
    _write_csv(path, normalized)
    if len(rows) != total:
        raise ValueError(f"Scopus incompleto: {len(rows)} of {total}")
    return total


def acquire_europe_pmc(path: Path, query: str) -> int:
    endpoint = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    cursor = "*"; total = None; rows: list[dict[str, object]] = []
    while total is None or len(rows) < total:
        params = {"query": query, "format": "json", "resultType": "core", "pageSize": 1000,
                  "cursorMark": cursor, "synonym": "false"}
        request = urllib.request.Request(endpoint + "?" + urllib.parse.urlencode(params),
            headers={"Accept": "application/json", "User-Agent": "MIRIPS-Evidence-Review/1.0"})
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.load(response)
        total = int(payload.get("hitCount", 0)); page = payload.get("resultList", {}).get("result", [])
        for item in page:
            types = item.get("pubTypeList", {}).get("pubType", []) if isinstance(item.get("pubTypeList"), dict) else []
            if not isinstance(types, list): types = [types]
            source = clean(item.get("source")); identifier = clean(item.get("id"))
            links = item.get("fullTextUrlList", {}).get("fullTextUrl", []) if isinstance(item.get("fullTextUrlList"), dict) else []
            url = next((clean(link.get("url")) for link in links if isinstance(link, dict) and clean(link.get("url"))), "")
            common = {
                "Title": item.get("title"), "Abstract": html.unescape(clean(item.get("abstractText"))),
                "Authors": item.get("authorString"), "Year": item.get("firstPublicationDate") or item.get("pubYear"),
                "Journal": item.get("journalTitle") or (item.get("journalInfo") or {}).get("journal", {}).get("title", ""),
                "DOI": item.get("doi"), "PMID": item.get("pmid") or (identifier if source == "MED" else ""),
                "Publication Types": "; ".join(clean(value) for value in types if clean(value)), "URL": url,
                "Source Record ID": identifier,
            }
            metadata = {key: item.get(key) for key in ("source", "id", "pmid", "pmcid", "doi", "firstPublicationDate")}
            rows.append(_normal_row("EUROPE_PMC", common, internal_source=source, source_record_id=identifier,
                pmcid=item.get("pmcid"), first_publication_date=item.get("firstPublicationDate"),
                raw_metadata_json=json.dumps(metadata, ensure_ascii=False, sort_keys=True)))
        next_cursor = payload.get("nextCursorMark")
        if not page or not next_cursor or next_cursor == cursor: break
        cursor = next_cursor
    _write_csv(path, rows)
    if len(rows) != total:
        raise ValueError(f"Europe PMC incompleto: {len(rows)} of {total}")
    return int(total or 0)


def normalize_embase(original: Path, destination: Path) -> int:
    with original.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
        next(handle); next(handle); next(handle); source_rows = list(csv.DictReader(handle))
    rows = []
    for row in source_rows:
        common = {"Title": row.get("Title"), "Abstract": row.get("Abstract") or row.get("Original Abstract"),
            "Authors": row.get("Author Names"), "Year": row.get("Publication Year"), "Journal": row.get("Source title"),
            "DOI": row.get("DOI"), "PMID": row.get("Medline PMID"), "Publication Types": row.get("Publication Type"),
            "URL": row.get("Embase Link"), "Source Record ID": row.get("Embase Accession ID") or row.get("PUI")}
        metadata = {key: row.get(key, "") for key in ("Embase Accession ID", "PUI", "Date of Publication")}
        rows.append(_normal_row("EMBASE", common, internal_source="EMBASE",
            first_publication_date=row.get("Date of Publication"), raw_metadata_json=json.dumps(metadata, sort_keys=True)))
    _write_csv(destination, rows); return len(rows)


def _wos_records(path: Path) -> Iterable[dict[str, str]]:
    record: dict[str, str] = {}; tag = None
    for raw in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if raw == "ER":
            if record: yield record
            record = {}; tag = None
        elif len(raw) >= 3 and raw[2] == " " and raw[:2].isalnum():
            tag = raw[:2]; record[tag] = (record.get(tag, "") + " " + raw[3:].strip()).strip()
        elif raw.startswith("   ") and tag:
            record[tag] = (record.get(tag, "") + " " + raw.strip()).strip()


def normalize_wos(originals: Iterable[Path], destination: Path) -> int:
    rows = []
    for original in originals:
        for record in _wos_records(original):
            common = {"Title": record.get("TI"), "Abstract": record.get("AB"), "Authors": record.get("AF") or record.get("AU"),
                "Year": record.get("PY"), "Journal": record.get("SO"), "DOI": record.get("DI"), "PMID": record.get("PM"),
                "Publication Types": record.get("DT"), "URL": "", "Source Record ID": record.get("UT")}
            rows.append(_normal_row("WOS", common, internal_source="WOS",
                raw_metadata_json=json.dumps({"UT": record.get("UT", ""), "PD": record.get("PD", "")}, sort_keys=True)))
    _write_csv(destination, rows); return len(rows)


def read_occurrences(exports: Iterable[SourceExport]) -> list[Occurrence]:
    occurrences: list[Occurrence] = []
    for export in exports:
        with export.path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if export.expected_count and len(rows) != export.expected_count:
            raise ValueError(f"{export.provider}: {len(rows)} records; expected {export.expected_count}")
        for index, row in enumerate(rows, 1):
            provider = clean(row.get("Provider") or export.provider).upper().replace(" ", "_")
            source_id = clean(row.get("Source Record ID")) or f"{provider}-{index:07d}"
            occurrence_id = f"OCC-{_sha_text(provider + '|' + source_id + '|' + export.path.name + '|' + str(index))}"
            occurrences.append(Occurrence(
                occurrence_id=occurrence_id, provider=provider, internal_source=clean(row.get("Internal Source")),
                source_record_id=source_id, pmid=normalize_pmid(row.get("PMID")), pmcid=_pmcid(row.get("PMCID")),
                doi=normalize_doi(row.get("DOI")), title=clean(row.get("Title")), abstract=clean(row.get("Abstract")),
                authors=clean(row.get("Authors")), year=normalize_year(row.get("Year")), journal=clean(row.get("Journal")),
                publication_types=clean(row.get("Publication Types")), url=clean(row.get("URL")),
                publication_status=clean(row.get("Publication Status")) or _publication_status(clean(row.get("Publication Types")), clean(row.get("Internal Source"))),
                first_publication_date=clean(row.get("First Publication Date")), raw_metadata_json=clean(row.get("Raw Metadata JSON")),
                source_file=export.path.name,
            ))
    return occurrences


def _authors_compatible(left: Occurrence, right: Occurrence) -> bool:
    a, b = left.author_token_set, right.author_token_set
    if not a or not b: return False
    return len(a & b) / min(len(a), len(b)) >= 0.5


def _strong_conflict(left: Occurrence, right: Occurrence) -> bool:
    return bool((left.pmid and right.pmid and left.pmid != right.pmid) or
                (left.pmcid and right.pmcid and left.pmcid != right.pmcid) or
                (left.doi and right.doi and left.doi != right.doi and left.publication_status == right.publication_status == "PEER_REVIEWED"))


def _build_versions(occurrences: list[Occurrence]):
    union = _UnionFind(len(occurrences)); conflicts = []; indices = {key: defaultdict(list) for key in ("pmid", "doi", "pmcid")}
    for i, occurrence in enumerate(occurrences):
        for key in indices:
            value = getattr(occurrence, key)
            if value: indices[key][value].append(i)
    for key, values in indices.items():
        for value, members in values.items():
            for left in members:
                for right in members:
                    if left >= right: continue
                    if _strong_conflict(occurrences[left], occurrences[right]):
                        conflicts.append((left, right, f"IDENTITY_CONFLICT_{key.upper()}", value))
                    else: union.union(left, right)
    groups = defaultdict(list)
    for i in range(len(occurrences)): groups[union.find(i)].append(i)
    versions=[]; occ_to_version={}
    for members in groups.values():
        rows=[occurrences[i] for i in members]
        strong_identity = "|".join((
            "PMID:" + ",".join(sorted({r.pmid for r in rows if r.pmid})),
            "DOI:" + ",".join(sorted({r.doi for r in rows if r.doi})),
            "PMCID:" + ",".join(sorted({r.pmcid for r in rows if r.pmcid})),
        ))
        identity=strong_identity if any((r.pmid or r.doi or r.pmcid) for r in rows) else f"BIB:{rows[0].normalized_title}|{rows[0].year}|{rows[0].source_record_id}"
        vid=f"VER-{_sha_text(identity)}"
        status="PREPRINT" if all(r.publication_status=="PREPRINT" for r in rows) else next((r.publication_status for r in rows if r.publication_status=="PEER_REVIEWED"),rows[0].publication_status)
        preferred=max(rows,key=lambda r:(r.publication_status=="PEER_REVIEWED",bool(r.abstract),len(r.abstract),len(r.title)))
        versions.append({"version_id":vid,"status":status,"preferred":preferred,"members":rows})
        for i in members: occ_to_version[i]=vid
    return versions, occ_to_version, conflicts


def _build_units(versions):
    union=_UnionFind(len(versions)); possible=[]; exact_titles=defaultdict(list)
    for i,version in enumerate(versions):
        title=version["preferred"].normalized_title
        if title: exact_titles[title].append(i)
    for indices in exact_titles.values():
        for pos,left_i in enumerate(indices):
            for right_i in indices[pos+1:]:
                left,right=versions[left_i]["preferred"],versions[right_i]["preferred"]
                statuses={versions[left_i]["status"],versions[right_i]["status"]}
                if _authors_compatible(left,right) and ("PREPRINT" in statuses or left.pmcid or right.pmcid):
                    union.union(left_i,right_i)
    blocks=defaultdict(list)
    for i,version in enumerate(versions):
        block=title_block(version["preferred"].title)
        if block: blocks[block].append(i)
    for indices in blocks.values():
        for pos,left_i in enumerate(indices):
            for right_i in indices[pos+1:]:
                if union.find(left_i)==union.find(right_i): continue
                left,right=versions[left_i]["preferred"],versions[right_i]["preferred"]
                ratio=SequenceMatcher(None,left.normalized_title,right.normalized_title,autojunk=False).ratio()
                if ratio>=0.94 and _authors_compatible(left,right):
                    possible.append((left_i,right_i,"POSSIBLE_VERSION_MATCH",f"TITLE_RATIO={ratio:.3f}"))
    groups=defaultdict(list)
    for i in range(len(versions)):groups[union.find(i)].append(i)
    units=[]; version_to_unit={}
    for members in groups.values():
        vv=[versions[i] for i in members]
        occurrences=[o for v in vv for o in v["members"]]
        preferred=max(vv,key=lambda v:(v["status"]=="PEER_REVIEWED",bool(v["preferred"].abstract),len(v["preferred"].abstract)))
        identity="UNITVERSIONS:"+"|".join(sorted(v["version_id"] for v in vv))
        uid=f"UNIT-{_sha_text(identity)}"
        units.append({"unit_id":uid,"versions":vv,"occurrences":occurrences,"preferred_version_id":preferred["version_id"],"preferred":preferred["preferred"]})
        for i in members:version_to_unit[versions[i]["version_id"]]=uid
    possible_links=[]
    for li,ri,kind,detail in possible:
        left,right=version_to_unit[versions[li]["version_id"]],version_to_unit[versions[ri]["version_id"]]
        if left!=right:possible_links.append((left,right,kind,detail))
    return units,version_to_unit,possible_links


def _historical_data(path: Path):
    records=load_records(path,"HISTORICAL_PUBMED")
    if len(records)!=2299:raise ValueError(f"Invalid history: {len(records)}; se esperaban 2299")
    with path.open(encoding="utf-8-sig",newline="") as handle:rows=list(csv.DictReader(handle))
    indexes={key:defaultdict(list) for key in ("pmid","doi","title")};pmcids=defaultdict(set)
    for record,row in zip(records,rows):
        if record.normalized_pmid:indexes["pmid"][record.normalized_pmid].append(record)
        if record.normalized_doi:indexes["doi"][record.normalized_doi].append(record)
        if record.normalized_title:indexes["title"][record.normalized_title].append(record)
        if _pmcid(row.get("PMCID")):pmcids[_pmcid(row.get("PMCID"))].add(record.source_record_id)
    indexes["pmcid"]=pmcids
    return indexes


def _classify_historical(unit, historical):
    pmids={o.pmid for o in unit["occurrences"] if o.pmid};dois={o.doi for o in unit["occurrences"] if o.doi};pcs={o.pmcid for o in unit["occurrences"] if o.pmcid}
    p_matches={r for value in pmids for r in historical["pmid"].get(value,[])};d_matches={r for value in dois for r in historical["doi"].get(value,[])}
    if p_matches and d_matches and p_matches!=d_matches:return "IDENTITY_CONFLICT","CONFLICTING_HISTORICAL_IDENTIFIERS"," | ".join(sorted({r.source_record_id for r in p_matches|d_matches}))
    if p_matches:return "ALREADY_SCREENED_HISTORICAL","HISTORICAL_EXACT_PMID"," | ".join(sorted({r.source_record_id for r in p_matches}))
    if d_matches:return "ALREADY_SCREENED_HISTORICAL","HISTORICAL_EXACT_DOI"," | ".join(sorted({r.source_record_id for r in d_matches}))
    pc_matches={value for value in pcs if value in historical["pmcid"]}
    if pc_matches:return "ALREADY_SCREENED_HISTORICAL","HISTORICAL_EXACT_PMCID"," | ".join(sorted(pc_matches))
    preferred=unit["preferred"].bibliographic();confirmed=[r for r in historical["title"].get(preferred.normalized_title,[]) if confirmed_bibliographic_match(preferred,r)]
    if len(confirmed)==1:return "ALREADY_SCREENED_HISTORICAL","HISTORICAL_BIBLIOGRAPHIC_EXACT",confirmed[0].source_record_id
    if len(confirmed)>1:return "POSSIBLE_DUPLICATE","MULTIPLE_HISTORICAL_BIBLIOGRAPHIC_MATCHES"," | ".join(sorted(r.source_record_id for r in confirmed))
    return "NEW_SCIENTIFIC_UNIT","NO_HISTORICAL_MATCH",""


def _prescreen(unit, historical_status: str, has_issue: bool):
    if historical_status!="NEW_SCIENTIFIC_UNIT":return "NOT_APPLICABLE",[]
    if has_issue:return "NEEDS_MANUAL_REVIEW",["IDENTITY_OR_DUPLICATE_UNRESOLVED"]
    row=unit["preferred"];text=f"{row.title} {row.abstract}".casefold();types=" ".join(o.publication_types for o in unit["occurrences"]).casefold()
    statuses={o.publication_status for o in unit["occurrences"]};reasons=[]
    rules=((r"systematic review|meta-analysis|meta analysis|\breview\b","REVIEW_OR_META_ANALYSIS"),(r"editorial","EDITORIAL"),(r"conference abstract|meeting abstract","CONFERENCE_ABSTRACT"),(r"\bpatent\b","PATENT"))
    for pattern,reason in rules:
        if re.search(pattern,types+" "+text):reasons.append(reason)
    human=bool(re.search(r"patients?|participants?|subjects?|clinical cohort|human (?:serum|plasma|blood)|\bserum\b|\bplasma\b|\bblood\b",text))
    blood=bool(re.search(r"\bserum\b|\bplasma\b|whole blood|peripheral blood|circulating|blood-derived|serum-derived|plasma-derived",text))
    gastric=bool(re.search(r"gastric cancer|gastric carcinoma|stomach cancer|gastric neoplasm",text))
    mirna=bool(re.search(r"\bmicro.?rna|\bmirna|\bmir[- ]?\d",text))
    measured=bool(re.search(r"q-?rt-?pcr|rt-?q?pcr|microarray|sequenc|assay|measur|quantif|expression levels?|profil",text))
    diagnostic=bool(re.search(r"diagnos|detect|discriminat|sensitivity|specificity|roc curve|\bauc\b|early-stage|early gastric",text))
    animal=bool(re.search(r"mice|mouse|murine|rat model|xenograft",text)) and not human
    cell=bool(re.search(r"cell[- ]lines?|in vitro",text)) and not human
    tissue=bool(re.search(r"tissue",text)) and not blood
    endpoint=bool(re.search(r"prognos|survival|recurrence|response to|treatment response|chemoresistan|radioresistan|treatment monitoring|follow-up",text)) and not diagnostic
    if animal:reasons.append("ANIMAL_ONLY")
    if cell:reasons.append("CELL_LINE_ONLY")
    if tissue:reasons.append("TISSUE_ONLY")
    if endpoint:reasons.append("NON_DIAGNOSTIC_ENDPOINT_ONLY")
    if "DISSERTATION" in statuses and not reasons:return "NEEDS_MANUAL_REVIEW",["DISSERTATION"]
    if reasons:return "LIKELY_INELIGIBLE",sorted(set(reasons))
    if human and blood and gastric and mirna and measured and diagnostic:return "LIKELY_ELIGIBLE",[]
    return "NEEDS_MANUAL_REVIEW",["INSUFFICIENT_EXPLICIT_ELIGIBILITY_METADATA"]


SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE run(run_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, created_at TEXT NOT NULL, parser_version TEXT NOT NULL, promoted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE source_exports(provider TEXT PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT NOT NULL, query_text TEXT NOT NULL, endpoint TEXT NOT NULL, search_date TEXT NOT NULL, records INTEGER NOT NULL, supplementary INTEGER NOT NULL);
CREATE TABLE source_occurrences(occurrence_id TEXT PRIMARY KEY, provider TEXT NOT NULL, internal_source TEXT NOT NULL, source_record_id TEXT NOT NULL, pmid TEXT NOT NULL, pmcid TEXT NOT NULL, doi TEXT NOT NULL, title TEXT NOT NULL, abstract TEXT NOT NULL, authors TEXT NOT NULL, year TEXT NOT NULL, journal TEXT NOT NULL, publication_types TEXT NOT NULL, url TEXT NOT NULL, publication_status TEXT NOT NULL, first_publication_date TEXT NOT NULL, raw_metadata_json TEXT NOT NULL, source_file TEXT NOT NULL);
CREATE TABLE publication_versions(version_id TEXT PRIMARY KEY, publication_status TEXT NOT NULL, preferred_occurrence_id TEXT NOT NULL);
CREATE TABLE version_occurrences(version_id TEXT NOT NULL, occurrence_id TEXT NOT NULL, PRIMARY KEY(version_id,occurrence_id));
CREATE TABLE scientific_units(unit_id TEXT PRIMARY KEY, preferred_version_id TEXT NOT NULL, historical_status TEXT NOT NULL, historical_basis TEXT NOT NULL, matched_historical_ids TEXT NOT NULL, prescreen_status TEXT NOT NULL, prescreen_reasons TEXT NOT NULL);
CREATE TABLE scientific_unit_versions(unit_id TEXT NOT NULL, version_id TEXT NOT NULL, is_preferred INTEGER NOT NULL, PRIMARY KEY(unit_id,version_id));
CREATE TABLE unit_sources(unit_id TEXT NOT NULL, provider TEXT NOT NULL, PRIMARY KEY(unit_id,provider));
CREATE TABLE identity_issues(issue_id INTEGER PRIMARY KEY AUTOINCREMENT, unit_id TEXT, related_unit_id TEXT, issue_type TEXT NOT NULL, detail TEXT NOT NULL, resolved INTEGER NOT NULL DEFAULT 0);
CREATE TABLE historical_matches(unit_id TEXT PRIMARY KEY, status TEXT NOT NULL, basis TEXT NOT NULL, matched_ids TEXT NOT NULL);
CREATE TABLE promotions(unit_id TEXT PRIMARY KEY, promoted_at TEXT NOT NULL); -- remains empty in dry run
"""


def build_global_staging(*, historical_path: Path, exports: list[SourceExport], staging_root: Path, expected_counts: dict[str,int]|None=None) -> dict[str,object]:
    if {e.provider for e in exports}!={*ALL_PROVIDERS}:raise ValueError("Exactly PUBMED, EMBASE, SCOPUS, WOS and EUROPE_PMC are required")
    expected_counts=expected_counts or {}
    descriptors=[]
    for export in sorted(exports,key=lambda e:e.provider):
        if not export.path.is_file():raise FileNotFoundError(export.path)
        descriptors.append({"provider":export.provider,"sha256":sha256_file(export.path),"query":export.query,"expected":export.expected_count})
    fingerprint=hashlib.sha256(json.dumps({"parser":PARSER_VERSION,"historical":sha256_file(historical_path),"sources":descriptors},sort_keys=True).encode()).hexdigest()
    run_id=f"RUN-{fingerprint[:16].upper()}";run_dir=staging_root.expanduser()/run_id;db_path=run_dir/"staging.sqlite";manifest_path=run_dir/"manifest.json"
    if db_path.is_file() and manifest_path.is_file():
        manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("fingerprint")!=fingerprint:raise ValueError("The existing staging does not match the same inputs")
        return manifest["report"]
    occurrences=read_occurrences(exports);source_counts=Counter(o.provider for o in occurrences)
    for provider,count in expected_counts.items():
        if source_counts[provider]!=count:raise ValueError(f"{provider}: {source_counts[provider]}; se esperaban {count}")
    versions,occ_to_version,conflicts=_build_versions(occurrences);units,version_to_unit,possible_versions=_build_units(versions)
    historical=_historical_data(historical_path)
    conflict_versions={occ_to_version[i] for pair in conflicts for i in pair[:2]}
    conflict_units={version_to_unit[v] for v in conflict_versions}
    possible_units={u for link in possible_versions for u in link[:2]}
    classified=[]
    for unit in units:
        status,basis,matched=_classify_historical(unit,historical)
        has_issue=unit["unit_id"] in conflict_units|possible_units
        if unit["unit_id"] in conflict_units:status,basis="IDENTITY_CONFLICT","IDENTITY_CONFLICT"
        elif status=="NEW_SCIENTIFIC_UNIT" and unit["unit_id"] in possible_units:status,basis="POSSIBLE_DUPLICATE","POSSIBLE_VERSION_MATCH"
        prescreen,reasons=_prescreen(unit,status,has_issue);classified.append((unit,status,basis,matched,prescreen,reasons))
    run_dir.parent.mkdir(parents=True,exist_ok=True);temporary=Path(tempfile.mkdtemp(prefix=f".{run_id}.",dir=run_dir.parent));(temporary/"source_exports").mkdir()
    for export in exports:shutil.copy2(export.path,temporary/"source_exports"/export.path.name)
    connection=sqlite3.connect(temporary/"staging.sqlite")
    try:
        connection.executescript(SCHEMA);connection.execute("INSERT INTO run VALUES(?,?,?,?,0)",(run_id,fingerprint,datetime.now().astimezone().isoformat(timespec="seconds"),PARSER_VERSION))
        for export in exports:connection.execute("INSERT INTO source_exports VALUES(?,?,?,?,?,?,?,?)",(export.provider,str(export.path),sha256_file(export.path),export.query,export.endpoint,export.search_date,source_counts[export.provider],int(export.supplementary)))
        for o in occurrences:connection.execute("INSERT INTO source_occurrences VALUES("+",".join("?"*18)+")",tuple(asdict(o).values()))
        for v in versions:
            connection.execute("INSERT INTO publication_versions VALUES(?,?,?)",(v["version_id"],v["status"],v["preferred"].occurrence_id))
            for o in v["members"]:connection.execute("INSERT INTO version_occurrences VALUES(?,?)",(v["version_id"],o.occurrence_id))
        for unit,status,basis,matched,prescreen,reasons in classified:
            connection.execute("INSERT INTO scientific_units VALUES(?,?,?,?,?,?,?)",(unit["unit_id"],unit["preferred_version_id"],status,basis,matched,prescreen," | ".join(reasons)))
            for v in unit["versions"]:connection.execute("INSERT INTO scientific_unit_versions VALUES(?,?,?)",(unit["unit_id"],v["version_id"],int(v["version_id"]==unit["preferred_version_id"])))
            for provider in sorted({o.provider for o in unit["occurrences"]}):connection.execute("INSERT INTO unit_sources VALUES(?,?)",(unit["unit_id"],provider))
            connection.execute("INSERT INTO historical_matches VALUES(?,?,?,?)",(unit["unit_id"],status,basis,matched))
        for left,right,kind,detail in possible_versions:connection.execute("INSERT INTO identity_issues(unit_id,related_unit_id,issue_type,detail) VALUES(?,?,?,?)",(left,right,kind,detail))
        for left,right,kind,detail in conflicts:
            lu=version_to_unit[occ_to_version[left]];ru=version_to_unit[occ_to_version[right]]
            connection.execute("INSERT INTO identity_issues(unit_id,related_unit_id,issue_type,detail) VALUES(?,?,?,?)",(lu,ru,kind,detail))
        connection.commit()
    finally:connection.close()
    status_counts=Counter(status for _,status,_,_,_,_ in classified);pre_counts=Counter(p for *_,p,_ in classified)
    historical_basis_counts=Counter(
        basis for _, status, basis, _, _, _ in classified
        if status == "ALREADY_SCREENED_HISTORICAL"
    )
    source_distribution=Counter(len({o.provider for o in unit["occurrences"]}) for unit in units)
    new_units=[x for x in classified if x[1]=="NEW_SCIENTIFIC_UNIT"]
    reasons=Counter(reason for *_,rs in classified for reason in rs)
    epmc_only=[unit for unit,*_ in classified if {o.provider for o in unit["occurrences"]}=={"EUROPE_PMC"}]
    epmc_versioned_with_primary=[
        unit for unit,*_ in classified
        if "EUROPE_PMC" in {o.provider for o in unit["occurrences"]}
        and bool({o.provider for o in unit["occurrences"]} & set(PRIMARY_PROVIDERS))
        and len(unit["versions"]) > 1
    ]
    epmc_candidate_units={
        unit["unit_id"] for unit,status,*_ in classified
        if status == "NEW_SCIENTIFIC_UNIT"
        and any(o.provider == "EUROPE_PMC" and o.source_record_id in EUROPE_PMC_AUDITED_CANDIDATES for o in unit["occurrences"])
    }
    new_peer_reviewed=sum(any(o.publication_status=="PEER_REVIEWED" for o in u[0]["occurrences"]) for u in new_units)
    new_preprint_only=sum({o.publication_status for o in u[0]["occurrences"]}=={"PREPRINT"} for u in new_units)
    new_dissertation=sum(
        not any(o.publication_status=="PEER_REVIEWED" for o in u[0]["occurrences"])
        and any(o.publication_status=="DISSERTATION" for o in u[0]["occurrences"])
        for u in new_units
    )
    preferred_statuses=Counter(
        next(v["status"] for v in unit["versions"] if v["version_id"]==unit["preferred_version_id"])
        for unit in units
    )
    version_statuses=Counter(v["status"] for unit in units for v in unit["versions"])
    unresolved_units=status_counts["IDENTITY_CONFLICT"]+status_counts["POSSIBLE_DUPLICATE"]
    report={"run_id":run_id,"staging_directory":str(run_dir),"raw_by_source":dict(source_counts),"total_occurrences":len(occurrences),"scientific_units":len(units),"units_by_source_count":{str(k):source_distribution[k] for k in range(1,6)},"multiple_publication_versions":sum(len(u["versions"])>1 for u in units),"publication_versions":len(versions),"publication_version_statuses":dict(version_statuses),"preferred_publication_statuses":dict(preferred_statuses),"historical_statuses":dict(status_counts),"historical_match_basis":dict(historical_basis_counts),"new_scientific_units":len(new_units),"new_with_pmid":sum(any(o.pmid for o in u[0]["occurrences"]) for u in new_units),"new_with_doi":sum(any(o.doi for o in u[0]["occurrences"]) for u in new_units),"new_with_abstract":sum(any(o.abstract for o in u[0]["occurrences"]) for u in new_units),"new_peer_reviewed":new_peer_reviewed,"new_preprint_only":new_preprint_only,"new_dissertation":new_dissertation,"new_other":len(new_units)-new_peer_reviewed-new_preprint_only-new_dissertation,"prescreening":dict(pre_counts),"ineligibility_reasons":dict(reasons),"identity_conflicts":len(conflicts),"identity_conflict_units":status_counts["IDENTITY_CONFLICT"],"possible_duplicates":status_counts["POSSIBLE_DUPLICATE"],"possible_version_matches":len(possible_versions),"europe_pmc_only_units":len(epmc_only),"europe_pmc_only_preprint_units":sum({o.publication_status for o in u["occurrences"]}=={"PREPRINT"} for u in epmc_only),"europe_pmc_versions_of_primary_units":len(epmc_versioned_with_primary),"europe_pmc_audited_candidates_still_new":len(epmc_candidate_units),"prisma":{"records_identified":len(occurrences),"records_after_global_deduplication":len(units),"already_screened_historical":status_counts["ALREADY_SCREENED_HISTORICAL"],"unresolved_identity_or_duplicate":unresolved_units,"new_units_prescreened":len(new_units)},"promoted_to_screening":0}
    source_manifest=[]
    for export in exports:
        originals=[]
        for original in export.original_paths:
            originals.append({"path":str(original),"sha256":sha256_file(original)})
        source_manifest.append({**asdict(export),"path":str(export.path),"original_paths":[str(p) for p in export.original_paths],"originals":originals,"sha256":sha256_file(export.path)})
    manifest={"run_id":run_id,"fingerprint":fingerprint,"parser_version":PARSER_VERSION,"created_at":datetime.now().astimezone().isoformat(timespec="seconds"),"historical":{"path":str(historical_path),"sha256":sha256_file(historical_path),"records":2299},"sources":source_manifest,"report":report}
    (temporary/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    os.replace(temporary,run_dir)
    return report
