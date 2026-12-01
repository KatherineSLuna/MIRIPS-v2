"""Human-adjudicated clinical evidence and versioned MIRIPS recalculation."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .fulltext import load_extraction
from .corpus_project import is_new_evidence_eligible
from .mirips_core.scoring_v1 import calculate_scores, SCORE_FIELDS, VALIDATION_POINTS
from .mirips_core.io import read_csv, write_csv


TRACE_NAME = "MIRIPS_SCORE_COHORT_TRACE_EXTENDED146_DEFINITIVE_v1.csv"
CONTEXT_NAME = "MIRIPS_EXTENDED146_CONTEXT_LINEAGE_LEDGER_v1.csv"

# The label is user-facing; the key/value is the original MIRIPS schema.
FIELDS = [
    ("canonical_miRNA", 'miRNA (canonical name)', None),
    ("COHORT_CLUSTER_ID", 'Independent cohort · unique ID', None),
    ("SOURCE_PHASE_ID", "Study phase", None),
    ("SITE_EFFECTIVE_FOR_SCORE", "Site · retain the same name when repeated", None),
    ("COUNTRIES_EFFECTIVE_FOR_SCORE", 'Countries (semicolon-separated)', None),
    ("N_EFF", 'Effective size: minimum(cases, controls), or NA', None),
    ("COHORT_AUC_AGGREGATE", "Adjudicated individual AUC (0–1), or NA", None),
    ("DIRECTION", 'Effect direction', {"Undetermined": "NO_REPORTADO", "Increase": "UP", "Decrease": "DOWN", 'Borderline increase': "UP_BORDERLINE", "Mixed / null": "MIXED"}),
    ("VALIDATION_LEVEL", 'Validation', {"Not reported": "NO_REPORTADO", 'No separate validation': "NO_SEPARATE_VALIDATION", "Internal combined phase": "INTERNAL_COMBINED_PHASE", 'Internal split': "INTERNAL_SPLIT", "Independent phase": "INDEPENDENT_SAME_STUDY_PHASE", "Independent, same site": "INDEPENDENT_SAME_CENTER", 'External, same region': "EXTERNAL_SAME_REGION", 'Blinded assessment': "BLINDED_VERIFICATION"}),
    ("HEALTHY_COMPARATOR", "Healthy comparator", {"Not documented": "NO", 'Yes': "YES"}),
    ("BENIGN_PREMALIGNANT_COMPARATOR", "Benign or premalignant comparator", {"Not documented": "NO", 'Yes': "YES"}),
    ("PREMALIGNANT_COMPARATOR", "Includes premalignant comparator", {"Not documented": "NO", 'Yes': "YES"}),
    ("CLINICAL_NON_GC_COMPARATOR", 'Non-GC comparator', {"Not documented": "NO", 'Yes': "YES"}),
    ("EARLY_GC", 'Direct early cancer evidence', {"Not documented": "NO", 'Yes': "YES"}),
    ("FORMAL_EARLY_GC_ROC", 'Early cancer ROC', {"Not documented": "NO", 'Yes': "YES"}),
    ("TIMING_SCORE_EFFECTIVE", "Sample timing", {"Not reported / other": "0", 'Pretreatment / preoperative': "2", 'Prediagnostic': "4"}),
    ("DESIGN_SCORE_EFFECTIVE", 'Clinical design', {"Retrospective / not reported": "0", 'Prospective recruitment / validation': "2", 'Longitudinal / prediagnostic': "3"}),
    ("COUNTS_TO_K_TESTED_EFFECTIVE", "Counts as an independently tested cohort", {'Yes': "YES", "Context only / reused cohort": "NO"}),
    ("COUNTS_TO_SUPPORT_EFFECTIVE", "Supports the individual miRNA", {"No": "NO", 'Yes': "YES"}),
    ("COUNTS_TO_N_EFF_EFFECTIVE", 'Participants counted once', {'Yes': "YES", "No (reused)": "NO"}),
    ("PANEL_AUC_CONTEXT_ONLY", "Panel AUC (context only, optional)", None),
    ("notes", 'Independence / clinical notes', None),
]


def assets_folder() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "assets" / "scoring_v1"


def initialize(connection) -> None:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS evidence (
            evidence_id TEXT PRIMARY KEY, record_id TEXT NOT NULL REFERENCES records(record_id),
            data_json TEXT NOT NULL, status TEXT NOT NULL, reviewer TEXT NOT NULL DEFAULT '',
            verified_at TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_evidence_record ON evidence(record_id);
        CREATE TABLE IF NOT EXISTS evidence_history (
            revision_id INTEGER PRIMARY KEY AUTOINCREMENT, evidence_id TEXT NOT NULL,
            record_id TEXT NOT NULL, snapshot_json TEXT NOT NULL, status TEXT NOT NULL,
            reviewer TEXT NOT NULL, changed_at TEXT NOT NULL
        );
    """)


def list_evidence(project, record_id: str | None = None) -> list[dict]:
    with project.connection() as connection:
        sql = "SELECT * FROM evidence"
        params = ()
        if record_id:
            sql += " WHERE record_id = ?"
            params = (record_id,)
        rows = connection.execute(sql + " ORDER BY created_at,evidence_id", params).fetchall()
    return [{**dict(row), "data": json.loads(row["data_json"])} for row in rows]


def included_new_records(project) -> dict[str, dict]:
    """Final includes that are eligible to contribute new MIRIPS evidence."""

    return {
        record["record_id"]: record
        for record in project.list_records("all", limit=1000000)
        if record["final_status"] == "INCLUDE" and is_new_evidence_eligible(record)
    }


def _number(value: str, label: str, integer: bool = False) -> None:
    if value == "NA":
        return
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{label}: enter number or NA.") from error
    if not number.is_finite() or number < 0 or (integer and number != int(number)) or (not integer and number > 1):
        raise ValueError(f"{label}: value outside the permitted range.")


def validate(data: dict) -> None:
    for key in ("canonical_miRNA", "COHORT_CLUSTER_ID", "SOURCE_PHASE_ID", "source_location", "source_excerpt"):
        if not str(data.get(key, "")).strip():
            raise ValueError('Complete the evidence fields.')
    if not re.fullmatch(r"(?:hsa-)?(?:miR-\d+[a-z]?(?:-\d+)?(?:-[35]p)?|let-7[a-z]?(?:-\d+)?(?:-[35]p)?)", data["canonical_miRNA"]):
        raise ValueError('Keep the reported arm.')
    if not data.get("identity_confirmed") or not data.get("independence_confirmed"):
        raise ValueError('Check identity and overlap.')
    _number(str(data.get("N_EFF", "")), 'Effective size', True)
    _number(str(data.get("COHORT_AUC_AGGREGATE", "")), "AUC individual")
    if data.get("PANEL_AUC_CONTEXT_ONLY"):
        _number(data["PANEL_AUC_CONTEXT_ONLY"], "Panel AUC")
    for key, label, choices in FIELDS:
        if choices and data.get(key) not in choices.values():
            raise ValueError(f"Select valid value: {label}.")
    if data["COUNTS_TO_K_TESTED_EFFECTIVE"] == "NO" and data["COUNTS_TO_SUPPORT_EFFECTIVE"] == "YES":
        raise ValueError('Context cannot count as replication.')
    if data["PREMALIGNANT_COMPARATOR"] == "YES" and data["BENIGN_PREMALIGNANT_COMPARATOR"] != "YES":
        raise ValueError('Check comparator.')
    if data["FORMAL_EARLY_GC_ROC"] == "YES" and data["EARLY_GC"] != "YES":
        raise ValueError('Early ROC requires direct evidence.')


def save_evidence(project, record_id: str, data: dict, reviewer: str,
                  confirm: bool = False, evidence_id: str = "") -> str:
    from .project import now_iso
    record = project.get_record(record_id)
    if not is_new_evidence_eligible(record):
        raise ValueError('New eligible report required.')
    data = dict(data)
    data["canonical_miRNA"] = str(data.get("canonical_miRNA", "")).removeprefix("hsa-").strip()
    for field in ("COHORT_CLUSTER_ID", "SITE_EFFECTIVE_FOR_SCORE", "COUNTRIES_EFFECTIVE_FOR_SCORE"):
        data[field] = str(data.get(field, "")).strip().upper()
    for field in ("SITE_EFFECTIVE_FOR_SCORE", "COUNTRIES_EFFECTIVE_FOR_SCORE"):
        if data[field] in {"NA", "N/A", "NO_REPORTADO", "DESCONOCIDO", "UNKNOWN"}:
            data[field] = ""
    extraction = load_extraction(str(record.get("fulltext_path", "")))
    if confirm:
        if record.get("fulltext_status") != "OBTAINED" or not extraction:
            raise ValueError('Attach before confirming.')
        if not reviewer.strip():
            raise ValueError('Enter reviewer.')
        validate(data)
        if data.get("high_confidence") and not data.get("notes", "").strip():
            raise ValueError('Justify high confidence.')
        fulltext = Path(str(record["fulltext_path"]))
        if not fulltext.is_file() or hashlib.sha256(fulltext.read_bytes()).hexdigest() != extraction["sha256"]:
            raise ValueError('Document changed or missing.')
    data["document_sha256"] = extraction.get("sha256", "")
    data["document_path"] = record.get("fulltext_path", "")
    stamp, status = now_iso(), "CONFIRMED" if confirm else "DRAFT"
    identity = evidence_id or "EV-" + uuid.uuid4().hex
    with project.connection() as connection:
        current = connection.execute("SELECT record_id FROM evidence WHERE evidence_id=?", (identity,)).fetchone()
        if evidence_id and (not current or current[0] != record_id):
            raise ValueError('Evidence row not found.')
        if confirm and data["COUNTS_TO_K_TESTED_EFFECTIVE"] == "YES":
            peers = list_evidence(project)
            base = read_csv(assets_folder() / TRACE_NAME)
            for peer in base + [e["data"] for e in peers if e["status"] == "CONFIRMED" and e["evidence_id"] != identity]:
                if (peer.get("canonical_miRNA") == data["canonical_miRNA"] and
                    peer.get("COHORT_CLUSTER_ID") == data["COHORT_CLUSTER_ID"] and
                    peer.get("COUNTS_TO_K_TESTED_EFFECTIVE") == "YES"):
                    raise ValueError('Potential duplicate evidence.')
        payload = json.dumps(data, ensure_ascii=False)
        connection.execute("""INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(evidence_id) DO UPDATE SET data_json=excluded.data_json,status=excluded.status,
            reviewer=excluded.reviewer,verified_at=excluded.verified_at,updated_at=excluded.updated_at""",
            (identity, record_id, payload, status, reviewer.strip(), stamp if confirm else "", stamp, stamp))
        connection.execute("INSERT INTO evidence_history(evidence_id,record_id,snapshot_json,status,reviewer,changed_at) VALUES(?,?,?,?,?,?)",
                           (identity, record_id, payload, status, reviewer.strip(), stamp))
        connection.execute("INSERT INTO activity(event_type,record_id,detail,created_at) VALUES(?,?,?,?)",
                           ("EVIDENCE_" + status, record_id, identity, stamp))
        complete = json.dumps({"sha256": data["document_sha256"], "reviewer": reviewer.strip(), "date": stamp}) if confirm and data.get("article_complete") else ""
        connection.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           ("extraction_complete:" + record_id, complete))
    return identity


def export_evidence(project, destination: Path) -> list[Path]:
    """Export frozen results plus a reproducible extension only when adjudicated."""
    if project.is_generic:
        status=destination/'estado_calculo_MIRIPS.json'
        status.write_text(json.dumps({'status':'NOT_APPLICABLE_GENERIC_PROJECT',
            'scoring_performed':False,'pending_articles':None,
            'reason':'Generic project export; legacy scoring is not applied.'},indent=2)+'\n',encoding='utf-8')
        records=destination/'evidencia_clinica.json'
        records.write_text(json.dumps(list_evidence(project),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        return [status,records]
    root = assets_folder()
    trace, context = read_csv(root / TRACE_NAME), read_csv(root / CONTEXT_NAME)
    original = calculate_scores(trace, context)
    files = []
    for aset in ("MAIN", "HIGH_CONFIDENCE"):
        expected = read_csv(root / f"MIRIPS_SCORE_{aset}_EXTENDED146_DEFINITIVE_v1.csv")
        calculated = [{field: str(row.get(field, "")) for field in SCORE_FIELDS} for row in original[aset]]
        if calculated != expected:
            raise ValueError('Legacy verification failed.')
        path = destination / f"MIRIPS_original_v1_{aset}.csv"
        write_csv(path, original[aset], SCORE_FIELDS)
        files.append(path)
    evidence = list_evidence(project)
    included = included_new_records(project)
    pending = []
    accepted = []
    for record_id, record in included.items():
        entries = [e for e in evidence if e["record_id"] == record_id]
        reason = ""
        if not entries or any(e["status"] != "CONFIRMED" for e in entries):
            reason = 'Extraction pending'
        else:
            doc = Path(str(record["fulltext_path"]))
            digest = hashlib.sha256(doc.read_bytes()).hexdigest() if doc.is_file() else ""
            if record["fulltext_status"] != "OBTAINED" or not digest or any(e["data"].get("document_sha256") != digest for e in entries):
                reason = 'Document changed'
            elif not project.get_meta("extraction_complete:" + record_id):
                reason = 'Confirm completeness'
        if reason:
            pending.append({"record_id": record_id, "title": record["title"], "reason": reason})
        else:
            accepted.extend((record, e) for e in entries)
    all_path = destination / "evidencia_clinica.json"
    all_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
    files.append(all_path)
    path = destination / "extraccion_pendiente.csv"
    write_csv(path, pending, ["record_id", "title", "reason"])
    files.append(path)
    with project.connection() as connection:
        history = [dict(row) for row in connection.execute("SELECT * FROM evidence_history ORDER BY revision_id")]
    path = destination / "auditoria_extraccion.csv"
    write_csv(path, history, ["revision_id", "evidence_id", "record_id", "snapshot_json", "status", "reviewer", "changed_at"])
    files.append(path)
    status = {"status": "PENDING_EXTRACTION" if pending else "READY", "included_articles": len(included),
              "pending_articles": len(pending), "confirmed_rows": len(accepted),
              "engine": "MIRIPS v1 (sin cambios)",
              "interpretation": 'MIRIPS prioritises evidence; it does not validate a biomarker.',
              "input_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in (TRACE_NAME, CONTEXT_NAME)}}
    if not pending:
        extended = list(trace)
        for record, entry in accepted:
            data = entry["data"]
            if data["COUNTS_TO_K_TESTED_EFFECTIVE"] != "YES":
                continue
            for aset in (["MAIN", "HIGH_CONFIDENCE"] if data.get("high_confidence") else ["MAIN"]):
                publication = record["pmid"] or ("DOI:" + str(record["doi"]) if record["doi"] else str(record["record_id"]))
                extended.append({**data, "ANALYSIS_SET": aset, "SOURCE_PMID": publication,
                                 "PMIDs_CONTRIBUTING": publication, "COMPARATOR_CLASS": "REVIEWER_ADJUDICATED"})
        updated = calculate_scores(extended, context)
        path = destination / "evidencia_para_scoring.csv"
        write_csv(path, extended, list(trace[0]))
        files.append(path)
        for aset in ("MAIN", "HIGH_CONFIDENCE"):
            path = destination / f"MIRIPS_actualizado_{aset}.csv"
            write_csv(path, updated[aset], SCORE_FIELDS)
            files.append(path)
        comparison = []
        for aset in ("MAIN", "HIGH_CONFIDENCE"):
            before = {r["canonical_miRNA"]: r for r in original[aset]}
            for row in updated[aset]:
                old = before.get(row["canonical_miRNA"], {})
                comparison.append({"analysis_set": aset, "miRNA": row["canonical_miRNA"],
                    "original_score": old.get("MIRIPS_TOTAL", ""), "updated_score": row["MIRIPS_TOTAL"],
                    "delta_score": row["MIRIPS_TOTAL"] - old["MIRIPS_TOTAL"] if old else "NEW",
                    "original_rank": old.get("RANK", ""), "updated_rank": row["RANK"],
                    "original_tier": old.get("TIER", ""), "updated_tier": row["TIER"]})
        path = destination / "comparacion_MIRIPS.csv"
        write_csv(path, comparison, list(comparison[0]))
        files.append(path)
    path = destination / "estado_calculo_MIRIPS.json"
    path.write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")
    files.append(path)
    return files
