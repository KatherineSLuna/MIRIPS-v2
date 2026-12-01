"""Full-text retrieval through official APIs and local, source-linked extraction.

No clinical values are silently adjudicated. Suggestions remain literal excerpts.
Documents and derivatives stay on the reviewer's computer.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

from defusedxml import ElementTree as ET
from pypdf import PdfReader

from screening.bibliography import normalize_doi, normalize_pmid

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
OAI = "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/"
MAX_BYTES = 30 * 1024 * 1024
TIMEOUT = 25


class FulltextError(RuntimeError):
    pass


class RetrievalCancelled(FulltextError):
    pass


@dataclass
class Document:
    blocks: list[dict[str, str]]
    identifiers: dict[str, str] = field(default_factory=dict)
    title: str = ""
    license: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class RetrievalResult:
    status: str
    path: str = ""
    source: str = ""
    message: str = ""
    document: dict | None = None


def _text(node) -> str:
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def read_xml(raw: bytes) -> Document:
    try:
        root = ET.fromstring(raw)
    except Exception as error:
        raise FulltextError('Invalid full-text XML.') from error
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    article = root if root.tag == "article" else root.find(".//article")
    if article is None or article.find("body") is None:
        raise FulltextError('Metadata only, not full text.')
    ids = {
        node.get("pub-id-type", ""): _text(node)
        for node in article.findall("front/article-meta/article-id")
    }
    blocks: list[dict[str, str]] = []

    def walk(node, section: str) -> None:
        if node.tag in {"ref-list", "ref", "permissions"}:
            return
        if node.tag == "sec":
            section = _text(node.find("title")) or section
        if node.tag == "table-wrap":
            label = _text(node.find("label")) or node.get("id", "Tabla")
            caption = _text(node.find("caption"))
            lines = [" | ".join(_text(cell) for cell in row if cell.tag in {"td", "th"})
                     for row in node.findall(".//tr")]
            value = "\n".join([label, caption, *lines, _text(node.find("table-wrap-foot"))]).strip()
            if value:
                blocks.append({"location": f"{section} · {label}", "text": value})
            return
        if node.tag == "p":
            value = _text(node)
            if value:
                blocks.append({"location": f"{section} · paragraph {len(blocks) + 1}", "text": value})
            return
        for child in node:
            walk(child, section)

    walk(article.find("body"), 'Full text')
    if not blocks:
        raise FulltextError('No readable paragraphs or tables.')
    return Document(
        blocks, ids, _text(article.find("front/article-meta/title-group/article-title")),
        _text(article.find("front/article-meta/permissions")),
        ['Check tables and supplements against the original.'],
    )


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1
        elif tag in {"p", "div", "br", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.ignored = max(0, self.ignored - 1)

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def read_document(path: Path) -> Document:
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise FulltextError("Select an existing document up to 30 MB.")
    suffix = path.suffix.lower()
    if suffix == ".xml":
        return read_xml(path.read_bytes())
    if suffix == ".pdf":
        try:
            reader = PdfReader(path)
            if reader.is_encrypted and not reader.decrypt(""):
                raise FulltextError('Protected PDF.')
            if len(reader.pages) > 500:
                raise FulltextError('PDF exceeds 500 pages.')
            blocks = []
            empty = []
            for page_no, page in enumerate(reader.pages, 1):
                value = (page.extract_text() or "").strip()
                if len(value) < 30:
                    empty.append(page_no)
                if value:
                    blocks.append({"location": f"Page {page_no}", "text": value})
            warnings = ["PDF: check tables and separate cohorts and panels before confirming data."]
            if empty:
                warnings.append('Pages with little text: ' + ", ".join(map(str, empty)))
            if sum(len(b["text"]) for b in blocks) < 100:
                warnings.append('NECESITA_OCR: scanned PDF retained.')
            return Document(blocks, warnings=warnings)
        except FulltextError:
            raise
        except Exception as error:
            raise FulltextError('Unreadable PDF.') from error
    if suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_BYTES:
                raise FulltextError("The uncompressed document is too large.")
            root = ET.fromstring(archive.read(info))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        blocks = []
        for i, paragraph in enumerate(root.findall(".//w:p", ns), 1):
            value = "".join(n.text or "" for n in paragraph.findall(".//w:t", ns))
            if value.strip():
                blocks.append({"location": f"Paragraph {i}", "text": value.strip()})
        return Document(blocks, warnings=['Check table layout.'])
    if suffix not in {".txt", ".html", ".htm"}:
        raise FulltextError("Attach PDF, XML, DOCX, TXT or HTML.")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        text = raw.decode("cp1252", errors="replace")
    if suffix in {".html", ".htm"}:
        parser = _HTMLText()
        parser.feed(text)
        text = "".join(parser.parts)
    return Document([{"location": f"Bloque {i}", "text": part.strip()}
                     for i, part in enumerate(re.split(r"\n\s*\n", text), 1) if part.strip()])


MIRNA = re.compile(r"\b(?:(?:hsa|mmu|rno)-)?(?:miR(?:NA)?-?\d+[a-z]?(?:-\d+)?(?:-[35]p)?|let-7[a-z]?(?:-\d+)?(?:-[35]p)?)\b", re.I)
TOPICS = {
    'Diagnostic performance': r"\bAUC\b|area under|sensitivity|specificity",
    "Participantes / controles": r"\bpatients?\b|\bcontrols?\b|cohort|participants|subjects",
    'Validation / design': r"validat|prospective|retrospective|blinded|longitudinal",
    'Early cancer / timing': r"early.stage|early gastric|prediagnos|pretreatment|preoperative|before treatment",
    'Matrix / direction': r"serum|plasma|blood|exosom|up.regulat|down.regulat|increased|decreased",
}


def suggest_evidence(document: Document) -> dict:
    """Find literal candidate passages; never infer a study-level clinical value."""
    snippets = []
    names: set[str] = set()
    for block in document.blocks:
        for match in MIRNA.finditer(block["text"]):
            names.add(match.group(0))
        # Paragraphs/pages can contain several cohorts. Keep each sentence tied
        # to the original location, without assigning its numbers to a miRNA.
        for sentence in re.split(r"(?<=[.!?])\s+|\n", block["text"]):
            topics = [name for name, pattern in TOPICS.items() if re.search(pattern, sentence, re.I)]
            if topics and len(sentence.strip()) > 25:
                snippets.append({"location": block["location"], "topics": topics,
                                 "text": sentence.strip(), "verified": False})
    return {"mirna_mentions": sorted(names, key=str.casefold), "snippets": snippets,
            "method": "LOCAL_LITERAL_PASSAGES_V1", "status": "PENDING_REVIEW"}


def _check_cancel(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise RetrievalCancelled('Retrieval cancelled.')


def _get(url: str, cancelled: Callable[[], bool]) -> bytes:
    _check_cancel(cancelled)
    request = urllib.request.Request(url, headers={"User-Agent": "MIRIPS-Evidence-Review/2.0", "Accept": "application/xml,application/json"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            chunks, size = [], 0
            while True:
                _check_cancel(cancelled)
                if time.monotonic() - start > 60:
                    raise FulltextError('Retrieval timed out.')
                chunk = response.read(65536)
                if not chunk:
                    return b"".join(chunks)
                size += len(chunk)
                if size > MAX_BYTES:
                    raise FulltextError('Document exceeds 30 MB.')
                chunks.append(chunk)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise FulltextError('Service unavailable; retry or attach.') from error


def _validate_identity(doc: Document, record: dict) -> None:
    expected_pmid = normalize_pmid(record.get("pmid"))
    expected_doi = normalize_doi(record.get("doi"))
    actual_pmid = normalize_pmid(doc.identifiers.get("pmid"))
    actual_doi = normalize_doi(doc.identifiers.get("doi"))
    if (expected_pmid and actual_pmid and expected_pmid != actual_pmid) or (
        expected_doi and actual_doi and expected_doi != actual_doi
    ):
        raise FulltextError('Wrong identity; not attached.')
    if not ((expected_pmid and expected_pmid == actual_pmid) or (expected_doi and expected_doi == actual_doi)):
        raise FulltextError('Identity unverified; review manually.')


def store_document(project_folder: Path, record_id: str, raw: bytes, suffix: str,
                   document: Document, source: str, identity_verified: bool) -> RetrievalResult:
    digest = hashlib.sha256(raw).hexdigest()
    record_key = hashlib.sha256(record_id.encode()).hexdigest()[:20]
    folder = project_folder / "fulltexts" / record_key / digest[:16]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("original" + suffix)
    path.write_bytes(raw)
    content = {"sha256": digest, "source": source, "identity_verified": identity_verified,
               "title": document.title, "identifiers": document.identifiers,
               "license": document.license, "warnings": document.warnings,
               "blocks": document.blocks, **suggest_evidence(document)}
    (folder / "extraction.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    text_path = folder / "texto_extraido.txt"
    text_path.write_text("\n\n".join(f"[{b['location']}]\n{b['text']}" for b in document.blocks), encoding="utf-8")
    return RetrievalResult("OBTAINED", str(path), source,
                           'Retrieved; ready for review.', content)


def attach_document(project_folder: Path, record_id: str, path: Path, source: str = "Archivo de la investigadora") -> RetrievalResult:
    doc = read_document(path)
    return store_document(project_folder, record_id, path.read_bytes(), path.suffix.lower(), doc, source, False)


def retrieve_fulltext(record: dict, project_folder: Path, progress: Callable[[str], None] = lambda _: None,
                      cancelled: Callable[[], bool] = lambda: False,
                      on_attempt: Callable[[], None] = lambda: None) -> RetrievalResult:
    pmid, doi = normalize_pmid(record.get("pmid")), normalize_doi(record.get("doi"))
    query = f"EXT_ID:{pmid} AND SRC:MED" if pmid else f'DOI:"{doi}"' if doi else ""
    if not query:
        return RetrievalResult("NOT_FOUND", message='Missing identifier; attach manually.')
    if cancelled():
        raise RetrievalCancelled('Cancelled before retrieval started.')
    on_attempt()
    progress("Localizando el texto completo…")
    payload = json.loads(_get(EPMC + "/search?" + urllib.parse.urlencode(
        {"query": query, "format": "json", "resultType": "core", "pageSize": 5}), cancelled))
    items = payload.get("resultList", {}).get("result", [])
    matched = [item for item in items if (pmid and normalize_pmid(item.get("pmid") or (item.get("id") if item.get("source") == "MED" else "")) == pmid)
               or (doi and normalize_doi(item.get("doi")) == doi)]
    candidates = list(dict.fromkeys(item.get("pmcid", "") for item in matched if re.fullmatch(r"PMC\d+", item.get("pmcid", ""))))
    errors = []
    for pmcid in candidates:
        urls = [EPMC + f"/{pmcid}/fullTextXML", OAI + "?" + urllib.parse.urlencode(
            {"verb": "GetRecord", "identifier": "oai:pubmedcentral.nih.gov:" + pmcid[3:], "metadataPrefix": "pmc"})]
        for url in urls:
            _check_cancel(cancelled)
            progress(f"Recuperando {pmcid}…")
            try:
                raw = _get(url, cancelled)
                doc = read_xml(raw)
                _validate_identity(doc, record)
                _check_cancel(cancelled)
                return store_document(project_folder, str(record["record_id"]), raw, ".xml", doc, url, True)
            except RetrievalCancelled:
                raise
            except FulltextError as error:
                errors.append(str(error))
    links = []
    for item in matched:
        for link in item.get("fullTextUrlList", {}).get("fullTextUrl", []):
            if str(link.get("availabilityCode", "")).upper() == "OA" and str(link.get("url", "")).startswith("https://"):
                links.append(link["url"])
    message = 'Not retrieved automatically; use library access.'
    if errors:
        message += " " + errors[-1]
    return RetrievalResult("NOT_FOUND", source=links[0] if links else "", message=message)


def load_extraction(path: str) -> dict:
    if not path:
        return {}
    candidate = Path(path).parent / "extraction.json"
    try:
        return json.loads(candidate.read_text(encoding="utf-8")) if candidate.is_file() else {}
    except (OSError, ValueError):
        return {}
