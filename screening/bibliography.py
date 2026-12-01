"""Bibliographic import and normalization without third-party dependencies."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


DOI_PATTERN = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
PMID_PATTERN = re.compile(r"\b(?:PMID\s*[:=]?\s*)?(\d{5,10})\b", re.IGNORECASE)
YEAR_PATTERN = re.compile(r"\b(19\d{2}|20\d{2})\b")


def clean(value: object) -> str:
    """Collapse whitespace and convert an arbitrary value to text."""

    return " ".join(str(value or "").replace("\x00", "").split())


def normalize_header(value: object) -> str:
    """Normalize a source header for alias matching."""

    text = unicodedata.normalize("NFKD", clean(value).casefold())
    text = "".join(character for character in text if not unicodedata.combining(character))
    return re.sub(r"[^a-z0-9]+", "", text)


def normalize_text(value: object) -> str:
    """Normalize bibliographic text while retaining word order."""

    text = unicodedata.normalize("NFKD", clean(value).casefold())
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def normalize_doi(value: object) -> str:
    """Return a canonical lower-case DOI without resolver/prefix decoration."""

    text = clean(value).strip()
    text = re.sub(r"^(?:https?://)?(?:dx\.)?doi\.org/", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^doi\s*:\s*", "", text, flags=re.IGNORECASE)
    match = DOI_PATTERN.search(text)
    if not match:
        return ""
    doi = match.group(0).casefold().strip()
    return doi.rstrip(".,;:)]}")


def normalize_pmid(value: object) -> str:
    """Return a numeric PMID when the source value contains one."""

    text = clean(value)
    if text.isdigit() and 5 <= len(text) <= 10:
        return text
    match = PMID_PATTERN.search(text)
    return match.group(1) if match else ""


def normalize_year(value: object) -> str:
    """Extract a four-digit publication year."""

    match = YEAR_PATTERN.search(clean(value))
    return match.group(1) if match else ""


def author_tokens(value: object) -> set[str]:
    """Produce conservative surname-like tokens for duplicate comparison."""

    normalized = normalize_text(value)
    ignored = {
        "and",
        "et",
        "al",
        "jr",
        "sr",
        "the",
        "group",
        "collaboration",
        "consortium",
    }
    return {
        token
        for token in normalized.split()
        if len(token) > 2 and token not in ignored and not token.isdigit()
    }


def title_block(value: object) -> str:
    """Return a blocking key used only to find possible title matches."""

    ignored = {"a", "an", "the", "of", "in", "on", "for", "and", "with"}
    tokens = [token for token in normalize_text(value).split() if token not in ignored]
    return " ".join(tokens[:3])


def sha256_file(path: Path) -> str:
    """Calculate a file SHA-256 without modifying it."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_text(path: Path) -> str:
    """Read common bibliographic encodings deterministically."""

    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnicodeError(f"No se pudo decodificar {path.name} como UTF-8 o CP1252")


@dataclass(frozen=True)
class BibliographicRecord:
    """One source record before cross-database deduplication."""

    title: str
    abstract: str
    authors: str
    year: str
    journal: str
    doi: str
    pmid: str
    publication_types: str
    url: str
    source_database: str
    source_record_id: str
    retrieval_date: str
    source_file: str
    input_order: int

    @property
    def normalized_title(self) -> str:
        return normalize_text(self.title)

    @property
    def normalized_journal(self) -> str:
        return normalize_text(self.journal)

    @property
    def normalized_doi(self) -> str:
        return normalize_doi(self.doi)

    @property
    def normalized_pmid(self) -> str:
        return normalize_pmid(self.pmid)

    @property
    def author_token_set(self) -> set[str]:
        return author_tokens(self.authors)


ALIASES = {
    "title": {
        "title",
        "articletitle",
        "documenttitle",
        "titulo",
        "ti",
        "t1",
    },
    "abstract": {
        "abstract",
        "abstractnote",
        "abstracts",
        "resumen",
        "ab",
        "n2",
    },
    "authors": {
        "authors",
        "author",
        "authorfullnames",
        "authornames",
        "autores",
        "au",
        "a1",
    },
    "year": {
        "year",
        "publicationyear",
        "pubyear",
        "ano",
        "date",
        "publicationdate",
        "fechadepublicacion",
        "py",
        "y1",
    },
    "journal": {
        "journal",
        "sourcetitle",
        "journaltitle",
        "journalbook",
        "revista",
        "source",
        "jo",
        "jf",
        "t2",
    },
    "doi": {
        "doi",
        "digitalobjectidentifierdoi",
        "digitalobjectidentifier",
        "lid",
        "aid",
        "do",
    },
    "pmid": {
        "pmid",
        "pubmedid",
        "pubmedidentifier",
        "medlinepmid",
        "c5",
    },
    "publication_types": {
        "publicationtype",
        "publicationtypes",
        "documenttype",
        "sourcetype",
        "tiposdepublicacion",
        "pt",
        "m3",
        "ty",
    },
    "url": {
        "url",
        "link",
        "recordurl",
        "urlpubmed",
        "ur",
        "l2",
    },
    "source_record_id": {
        "sourcerecordid",
        "recordid",
        "eid",
        "embaseaccessionid",
        "embaseid",
        "accessionnumber",
        "uniquearticleidentifier",
        "utuniqueid",
        "utwosuniqueid",
        "ut",
        "an",
        "id",
        "pmcid",
        "u2",
    },
}


def _alias_map(row: dict[str, str]) -> dict[str, str]:
    mapped: dict[str, str] = {}
    normalized_row = {normalize_header(key): clean(value) for key, value in row.items()}
    for canonical, aliases in ALIASES.items():
        for alias in aliases:
            value = normalized_row.get(normalize_header(alias), "")
            if value:
                mapped[canonical] = value
                break
    return mapped


def _extract_doi(*values: object) -> str:
    for value in values:
        doi = normalize_doi(value)
        if doi:
            return doi
    return ""


def _extract_pmid(*values: object) -> str:
    for value in values:
        pmid = normalize_pmid(value)
        if pmid:
            return pmid
    return ""


def _build_record(
    mapped: dict[str, str],
    *,
    source_database: str,
    source_file: str,
    retrieval_date: str,
    input_order: int,
) -> BibliographicRecord:
    title = clean(mapped.get("title", ""))
    abstract = clean(mapped.get("abstract", ""))
    authors = clean(mapped.get("authors", ""))
    year = normalize_year(mapped.get("year", ""))
    journal = clean(mapped.get("journal", ""))
    doi = _extract_doi(mapped.get("doi", ""))
    pmid = _extract_pmid(mapped.get("pmid", ""))
    publication_types = clean(mapped.get("publication_types", ""))
    url = clean(mapped.get("url", ""))
    source_record_id = clean(mapped.get("source_record_id", ""))
    if not source_record_id:
        source_record_id = pmid or doi or f"{source_database}-{input_order:07d}"
    return BibliographicRecord(
        title=title,
        abstract=abstract,
        authors=authors,
        year=year,
        journal=journal,
        doi=doi,
        pmid=pmid,
        publication_types=publication_types,
        url=url,
        source_database=clean(source_database),
        source_record_id=source_record_id,
        retrieval_date=clean(retrieval_date),
        source_file=Path(source_file).name,
        input_order=input_order,
    )


def _detect_delimiter(text: str, path: Path) -> str:
    if path.suffix.casefold() == ".tsv":
        return "\t"
    sample = text[:65536]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;").delimiter
    except csv.Error:
        return ","


def parse_tabular(
    path: Path, source_database: str, retrieval_date: str
) -> list[BibliographicRecord]:
    """Parse CSV or TSV using documented field aliases."""

    text = read_text(path)
    delimiter = _detect_delimiter(text, path)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError(f"{path.name}: missing tabular header")
    records = []
    for order, row in enumerate(reader, start=1):
        mapped = _alias_map({str(key): value or "" for key, value in row.items()})
        records.append(
            _build_record(
                mapped,
                source_database=source_database,
                source_file=path.name,
                retrieval_date=retrieval_date,
                input_order=order,
            )
        )
    return records


def _parse_tagged_records(text: str, end_tag: str) -> list[dict[str, list[str]]]:
    records: list[dict[str, list[str]]] = []
    current: dict[str, list[str]] = {}
    last_tag = ""
    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue
        match = re.match(r"^([A-Z0-9]{2,5})\s*-\s?(.*)$", raw_line)
        if match:
            tag, value = match.group(1).upper(), match.group(2).strip()
            if tag == end_tag:
                if current:
                    records.append(current)
                current = {}
                last_tag = ""
                continue
            current.setdefault(tag, []).append(value)
            last_tag = tag
        elif last_tag and current.get(last_tag):
            current[last_tag][-1] = clean(current[last_tag][-1] + " " + raw_line)
    if current:
        records.append(current)
    return records


def _first(tags: dict[str, list[str]], *names: str) -> str:
    for name in names:
        values = tags.get(name, [])
        if values:
            return clean(values[0])
    return ""


def _joined(tags: dict[str, list[str]], *names: str) -> str:
    values: list[str] = []
    for name in names:
        values.extend(clean(value) for value in tags.get(name, []) if clean(value))
    return "; ".join(dict.fromkeys(values))


def parse_ris(
    path: Path, source_database: str, retrieval_date: str
) -> list[BibliographicRecord]:
    """Parse RIS records, including files exported with a .txt suffix."""

    tagged = _parse_tagged_records(read_text(path), "ER")
    records = []
    for order, tags in enumerate(tagged, start=1):
        identifier_values = tuple(
            value
            for tag in ("PMID", "C5", "AN", "ID", "N1", "U2")
            for value in tags.get(tag, [])
        )
        mapped = {
            "title": _first(tags, "TI", "T1", "CT"),
            "abstract": _first(tags, "AB", "N2"),
            "authors": _joined(tags, "AU", "A1"),
            "year": _first(tags, "PY", "Y1", "DA"),
            "journal": _first(tags, "JO", "JF", "T2", "JA"),
            "doi": _first(tags, "DO", "L2"),
            "pmid": _first(tags, "PMID", "C5"),
            "publication_types": _joined(tags, "M3", "TY"),
            "url": _first(tags, "UR", "L1", "LK"),
            "source_record_id": _first(tags, "AN", "ID", "U2", "UT"),
        }
        if not mapped["pmid"]:
            explicitly_labeled = next(
                (
                    match.group(1)
                    for value in identifier_values
                    for match in [re.search(r"\bPMID\s*[:=]?\s*(\d{5,10})\b", value, re.IGNORECASE)]
                    if match
                ),
                "",
            )
            mapped["pmid"] = explicitly_labeled
        records.append(
            _build_record(
                mapped,
                source_database=source_database,
                source_file=path.name,
                retrieval_date=retrieval_date,
                input_order=order,
            )
        )
    return records


def parse_nbib(
    path: Path, source_database: str, retrieval_date: str
) -> list[BibliographicRecord]:
    """Parse PubMed/NLM tagged NBIB records."""

    text = read_text(path)
    chunks = re.split(r"\n\s*\n(?=PMID\s*-)", text.strip()) if text.strip() else []
    records = []
    for order, chunk in enumerate(chunks, start=1):
        tags = _parse_tagged_records(chunk, "__NO_END_TAG__")
        tag_map = tags[0] if tags else {}
        mapped = {
            "title": _first(tag_map, "TI", "BTI"),
            "abstract": _first(tag_map, "AB"),
            "authors": _joined(tag_map, "FAU", "AU", "CN"),
            "year": _first(tag_map, "DP", "DEP", "EDAT"),
            "journal": _first(tag_map, "JT", "TA", "BTI"),
            "doi": _first(tag_map, "LID", "AID"),
            "pmid": _first(tag_map, "PMID"),
            "publication_types": _joined(tag_map, "PT"),
            "url": "",
            "source_record_id": _first(tag_map, "PMID", "PMCID"),
        }
        records.append(
            _build_record(
                mapped,
                source_database=source_database,
                source_file=path.name,
                retrieval_date=retrieval_date,
                input_order=order,
            )
        )
    return records


def _bib_entries(text: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    position = 0
    while True:
        match = re.search(r"@([A-Za-z]+)\s*[{(]", text[position:])
        if not match:
            break
        entry_type = match.group(1)
        start = position + match.end()
        opener = text[position + match.end() - 1]
        closer = "}" if opener == "{" else ")"
        depth = 1
        in_quote = False
        cursor = start
        while cursor < len(text) and depth:
            char = text[cursor]
            if char == '"' and (cursor == 0 or text[cursor - 1] != "\\"):
                in_quote = not in_quote
            elif not in_quote:
                if char == opener:
                    depth += 1
                elif char == closer:
                    depth -= 1
            cursor += 1
        if depth:
            raise ValueError("Entrada BibTeX sin cierre")
        entries.append((entry_type, text[start : cursor - 1]))
        position = cursor
    return entries


def _split_bib_fields(body: str) -> tuple[str, dict[str, str]]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    in_quote = False
    for char in body:
        if char == '"':
            in_quote = not in_quote
        elif not in_quote:
            if char == "{":
                depth += 1
            elif char == "}":
                depth = max(0, depth - 1)
        if char == "," and depth == 0 and not in_quote:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current).strip())
    key = clean(parts[0]) if parts else ""
    fields: dict[str, str] = {}
    for part in parts[1:]:
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        value = value.strip().strip(",").strip()
        if (value.startswith("{") and value.endswith("}")) or (
            value.startswith('"') and value.endswith('"')
        ):
            value = value[1:-1]
        value = re.sub(r"[{}]", "", value)
        fields[normalize_header(name)] = clean(value)
    return key, fields


def parse_bibtex(
    path: Path, source_database: str, retrieval_date: str
) -> list[BibliographicRecord]:
    """Parse ordinary BibTeX entries without evaluating TeX commands."""

    records = []
    for order, (entry_type, body) in enumerate(_bib_entries(read_text(path)), start=1):
        key, fields = _split_bib_fields(body)
        mapped = {
            "title": fields.get("title", ""),
            "abstract": fields.get("abstract", ""),
            "authors": fields.get("author", ""),
            "year": fields.get("year", fields.get("date", "")),
            "journal": fields.get("journal", fields.get("booktitle", "")),
            "doi": fields.get("doi", ""),
            "pmid": fields.get("pmid", fields.get("pubmedid", "")),
            "publication_types": entry_type,
            "url": fields.get("url", ""),
            "source_record_id": fields.get("eid", fields.get("ut", key)),
        }
        records.append(
            _build_record(
                mapped,
                source_database=source_database,
                source_file=path.name,
                retrieval_date=retrieval_date,
                input_order=order,
            )
        )
    return records


def detect_format(path: Path, requested: str | None = None) -> str:
    """Resolve a supported import format without relying only on extensions."""

    if requested:
        normalized = requested.casefold().lstrip(".")
        if normalized in {"csv", "tsv", "ris", "bib", "bibtex", "nbib"}:
            return "bibtex" if normalized in {"bib", "bibtex"} else normalized
        raise ValueError(f"Formato no compatible: {requested}")
    suffix = path.suffix.casefold()
    if suffix in {".csv", ".tsv", ".ris", ".nbib", ".bib", ".bibtex"}:
        return {
            ".bib": "bibtex",
            ".bibtex": "bibtex",
        }.get(suffix, suffix.lstrip("."))
    text = read_text(path)[:4096]
    if re.search(r"^TY\s*-", text, re.MULTILINE):
        return "ris"
    if re.search(r"^PMID\s*-", text, re.MULTILINE):
        return "nbib"
    if re.search(r"@[A-Za-z]+\s*[{(]", text):
        return "bibtex"
    return "tsv" if "\t" in text.partition("\n")[0] else "csv"


def load_records(
    path: Path,
    source_database: str,
    retrieval_date: str = "",
    requested_format: str | None = None,
    allow_empty: bool = False,
) -> list[BibliographicRecord]:
    """Load one bibliographic export into the common record model."""

    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Bibliographic file not found: {path}")
    source_database = clean(source_database)
    if not source_database:
        raise ValueError("The source database cannot be empty")
    file_format = detect_format(path, requested_format)
    if file_format in {"csv", "tsv"}:
        records = parse_tabular(path, source_database, retrieval_date)
    elif file_format == "ris":
        records = parse_ris(path, source_database, retrieval_date)
    elif file_format == "nbib":
        records = parse_nbib(path, source_database, retrieval_date)
    elif file_format == "bibtex":
        records = parse_bibtex(path, source_database, retrieval_date)
    else:  # pragma: no cover - protected by detect_format
        raise ValueError(f"Formato no compatible: {file_format}")
    if not records and not allow_empty:
        raise ValueError(f"{path.name}: contains no bibliographic records")
    empty = [record.input_order for record in records if not record.title and not (record.pmid or record.doi)]
    if empty:
        preview = ", ".join(str(value) for value in empty[:10])
        raise ValueError(
            f"{path.name}: records without title, PMID or DOI at positions {preview}"
        )
    return records
