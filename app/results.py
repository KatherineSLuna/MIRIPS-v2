"""Versioned local analyses: protected original, adjudicated extension, comparison."""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .analysis_pipeline import analysis_assets, run_pipeline, result_rows, SETS
from .corpus_project import is_new_evidence_eligible
from .evidence import export_evidence, assets_folder, TRACE_NAME, CONTEXT_NAME
from .mirips_core.io import read_csv, write_csv, sha256

ENGINE_VERSION = "full-analysis-2.1.0"
METRICS = {
    "MIRIPS_TOTAL": 'Legacy MIRIPS', "RANK": 'Rank', "TIER": "Nivel de evidencia",
    "K_TESTED": "Cohortes evaluadas", "K_SUPPORT": "Cohortes de apoyo",
    "N_EFF_TOTAL": 'Effective size', "AUC_MIRIPS": "AUC adjudicada",
    "K_SUPPORT_PUBLICATIONS": "Publicaciones de apoyo",
    "PUBLICATION_ADJUSTED_MIRIPS": 'Score by publication',
    "PUBLICATION_ADJUSTED_RANK": 'Publication rank',
    "SUPPORT_COUNTRIES": 'Supporting countries', "N_SUPPORT_CONTINENTS": "Regiones de apoyo",
    "GEOGRAPHIC_ROBUSTNESS_CLASS": 'Geographic coverage',
    "HAS_MEXICO_SUPPORT": 'Evidence in Mexico', "HAS_LATAM_SUPPORT": 'Evidence in Latin America',
    "LOPO_STRUCTURAL_ROBUSTNESS": 'Report removal robustness',
    "MAX_N_EFF_SHARE_ONE_PUBLICATION": 'Largest sample share',
    "CORE_ROBUST_CLINICAL_SHORTLIST": 'Robustness selection',
}


def input_fingerprint(project) -> str:
    # Read the DB as one transaction. Files are checked again after computation.
    with project.connection() as db:
        db.execute("BEGIN")
        records = [dict(row) for row in db.execute("SELECT record_id,pmid,doi,final_status,duplicate_status,historical_origin,historical_status,archived,fulltext_path,fulltext_status,updated_at FROM records ORDER BY record_id")]
        evidence = [dict(row) for row in db.execute("SELECT * FROM evidence ORDER BY evidence_id")]
        complete = [tuple(row) for row in db.execute("SELECT key,value FROM meta WHERE key LIKE 'extraction_complete:%' ORDER BY key")]
    documents = {}
    for row in records:
        if row["final_status"] == "INCLUDE" and is_new_evidence_eligible(row):
            path = Path(row["fulltext_path"] or ".")
            documents[row["record_id"]] = sha256(path) if path.is_file() else "MISSING"
    assets = analysis_assets()
    hashes = {str(p.relative_to(assets)): sha256(p) for p in sorted(assets.rglob("*")) if p.is_file()}
    payload = [ENGINE_VERSION, records, evidence, complete, documents, hashes]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def compare(original: dict, updated: dict | None) -> dict:
    result = {}
    for aset in SETS:
        old = {r["canonical_miRNA"]: r for r in original[aset]}
        new = {r["canonical_miRNA"]: r for r in updated[aset]} if updated else {}
        keys = list(new or old)
        rows = []
        for name in keys:
            before, after = old.get(name, {}), new.get(name, {})
            changed = [key for key in METRICS if str(before.get(key, "")) != str(after.get(key, ""))] if updated else []
            rows.append({"miRNA": name, "before": before, "after": after, "changed": changed,
                         "state": ("Nuevo" if not before else 'Changed' if changed else "Sin cambio") if updated else "Original"})
        result[aset] = rows
    return result


def calculate(project, progress=lambda message: None) -> dict:
    fingerprint = input_fingerprint(project)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8]
    folder = project.folder / "analyses" / run_id
    folder.mkdir(parents=True, exist_ok=False)
    try:
        original_groups = run_pipeline(folder / "original", progress=progress)
        progress("Comprobando extracciones confirmadas…")
        inputs = folder / "inputs"
        inputs.mkdir()
        export_evidence(project, inputs)
        status = json.loads((inputs / "estado_calculo_MIRIPS.json").read_text(encoding="utf-8"))
        trace = inputs / "evidencia_para_scoring.csv"
        base_trace = analysis_assets() / "inputs" / TRACE_NAME
        if any(sha256(analysis_assets() / "inputs" / name) != sha256(assets_folder() / name) for name in (TRACE_NAME, CONTEXT_NAME)):
            raise ValueError('Copies differ.')
        new_rows = len(read_csv(trace)) - len(read_csv(base_trace)) if trace.is_file() else 0
        pending = read_csv(inputs / "extraccion_pendiente.csv")
        updated_groups = None
        if pending:
            state = "PENDING_EXTRACTION"
        elif new_rows > 0:
            updated_groups = run_pipeline(folder / "actualizado", trace=trace, baseline=original_groups, progress=progress)
            state = "READY"
        else:
            state = "ORIGINAL_ONLY"
        original = result_rows(original_groups)
        updated = result_rows(updated_groups) if updated_groups else None
        comparison = compare(original, updated)
        files = {"original": [str(p.relative_to(folder)) for group in original_groups.values() for p in group.values()]}
        if updated_groups:
            files["actualizado"] = [str(p.relative_to(folder)) for group in updated_groups.values() for p in group.values()]
        long_rows = [{"analysis_set": aset, "miRNA": r["miRNA"], "metric": key, "label": label,
            "original": r["before"].get(key, ""), "updated": r["after"].get(key, ""),
            "changed": "YES" if key in r["changed"] else "NO" if updated else "NOT_CALCULATED"}
            for aset in SETS for r in comparison[aset] for key, label in METRICS.items()]
        write_csv(folder / "comparacion.csv", long_rows, ["analysis_set", "miRNA", "metric", "label", "original", "updated", "changed"])
        # Package the exact inputs required to reproduce this run locally.
        for name in (TRACE_NAME, CONTEXT_NAME):
            shutil.copy2(analysis_assets() / "inputs" / name, inputs / name)
        for name in ("MIRIPS_SCORE_MAIN_BASELINE99_GEO_v1.2.csv", "MIRIPS_SCORE_HIGH_CONFIDENCE_BASELINE99_GEO_v1.2.csv", "MIRIPS_HISTORICAL_ROBUSTNESS_REFERENCE_PUBLIC_v1.csv", "frozen_source_hashes.json"):
            shutil.copy2(analysis_assets() / "inputs" / name, inputs / name)
        shutil.copytree(analysis_assets() / "protocol", inputs / "protocol")
        if input_fingerprint(project) != fingerprint:
            raise ValueError('Project changed.')
        warnings = []
        if updated:
            affected = sorted({r["canonical_miRNA"] for rows in updated.values() for r in rows if r.get("LOPO_STRUCTURAL_ROBUSTNESS") == "NOT_EVALUABLE_MISSING_DATA"})
            if affected:
                warnings.append('Missing robustness inputs: ' + ", ".join(affected))
        report = {"state": state, "engine": ENGINE_VERSION, "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "folder": str(folder), "fingerprint": fingerprint, "verified_outputs": 30,
            "included_articles": status["included_articles"], "confirmed_rows": status["confirmed_rows"],
            "new_scoring_rows": new_rows, "pending": pending, "warnings": warnings,
            "comparison": comparison, "files": files}
        report["output_sha256"] = {str(p.relative_to(folder)): sha256(p) for p in folder.rglob("*") if p.is_file()}
        (folder / "resultados.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        pointer = project.folder / "analyses" / "latest.json"
        temporary = pointer.with_suffix(".tmp")
        temporary.write_text(json.dumps({"run": run_id}), encoding="utf-8")
        temporary.replace(pointer)
        return report
    except Exception as error:
        (folder / "error.txt").write_text(str(error), encoding="utf-8")
        raise


def load_latest(project) -> dict | None:
    root = project.folder / "analyses"
    try:
        run = json.loads((root / "latest.json").read_text(encoding="utf-8"))["run"]
        folder = (root / run).resolve()
        if folder.parent != root.resolve():
            return None
        report = json.loads((folder / "resultados.json").read_text(encoding="utf-8"))
        report["folder"] = str(folder)
        report["stale"] = report["fingerprint"] != input_fingerprint(project)
        for relative, digest in report["output_sha256"].items():
            path = (folder / relative).resolve()
            if not path.is_relative_to(folder) or not path.is_file() or sha256(path) != digest:
                report["stale"] = True
                break
        return report
    except (OSError, ValueError, KeyError):
        return None


def export_zip(project, report: dict, destination: Path) -> Path:
    if report["fingerprint"] != input_fingerprint(project):
        raise ValueError('Stale results.')
    folder = Path(report["folder"]).resolve()
    if folder.parent != (project.folder / "analyses").resolve():
        raise ValueError('Analysis path mismatch.')
    paths = []
    for relative, digest in report["output_sha256"].items():
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder) or not path.is_file() or sha256(path) != digest:
            raise ValueError('Analysis file changed.')
        paths.append((path, relative))
    # Exclusive creation prevents silently replacing an earlier research export.
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, relative in paths:
            archive.write(path, relative)
        archive.write(folder / "resultados.json", "resultados.json")
        archive.writestr("LEEME.txt", "MIRIPS v2 legacy export.\nBlank is not zero. Names retain compatibility.\nNo clinical validation or v1.4.6 equivalence is implied.\n")
    return destination
