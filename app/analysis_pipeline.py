"""Run the published 30-output pipeline without touching its source data."""
from __future__ import annotations

import json
import hashlib
import sys
from pathlib import Path

from .evidence import TRACE_NAME, CONTEXT_NAME
from .mirips_core import scoring_v1 as scoring
from .mirips_core import publication_sensitivity, geographic_robustness, lopo
from .mirips_core import clinical_integration, manuscript_outputs
from .mirips_core.io import read_csv, sha256
from .mirips_core.reference import GOLDEN_OUTPUTS

SETS = ("MAIN", "HIGH_CONFIDENCE")


def canonical_hash(path: Path) -> str:
    # Git for Windows may check out text as CRLF; the publication used LF.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def analysis_assets() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "assets" / "analysis_v1"


def run_pipeline(output: Path, *, assets: Path | None = None, trace: Path | None = None,
                 baseline: dict | None = None, progress=lambda message: None) -> dict:
    root = assets or analysis_assets()
    inputs, protocol = root / "inputs", root / "protocol"
    extended = trace is not None
    if extended:
        from .extended_core import publication_sensitivity as publication
        from .extended_core import geographic_robustness as geography
        from .extended_core import manuscript_outputs as manuscript
    else:
        publication, geography, manuscript = publication_sensitivity, geographic_robustness, manuscript_outputs
    trace = trace or inputs / TRACE_NAME
    historical = inputs / "MIRIPS_HISTORICAL_ROBUSTNESS_REFERENCE_PUBLIC_v1.csv"
    progress("Calculando puntajes MIRIPS…")
    scores = scoring.run(trace, inputs / CONTEXT_NAME, output / "scoring",
        baseline["score"]["MAIN"] if baseline else inputs / "MIRIPS_SCORE_MAIN_BASELINE99_GEO_v1.2.csv",
        baseline["score"]["HIGH_CONFIDENCE"] if baseline else inputs / "MIRIPS_SCORE_HIGH_CONFIDENCE_BASELINE99_GEO_v1.2.csv")
    progress('Analysing publication support…')
    pubs = publication.run(trace, scores["MAIN"], scores["HIGH_CONFIDENCE"], output / "publication")
    progress('Analysing geography…')
    geo = geography.run(trace, scores["MAIN"], scores["HIGH_CONFIDENCE"], pubs["MAIN"], pubs["HIGH_CONFIDENCE"], historical, output / "geography")
    progress('Testing publication removal…')
    robustness = lopo.run(trace, scores["MAIN"], scores["HIGH_CONFIDENCE"], pubs["MAIN"], pubs["HIGH_CONFIDENCE"], geo["MAIN"], geo["HIGH_CONFIDENCE"], historical, output / "lopo")
    if extended:
        from .extended_core.audit import guard_missing_data
        guard_missing_data(trace, geo, robustness)
    progress("Integrating results and tables…")
    clinical = clinical_integration.run(scores["MAIN"], scores["HIGH_CONFIDENCE"], pubs["MAIN"], pubs["HIGH_CONFIDENCE"], geo["MAIN"], geo["HIGH_CONFIDENCE"], geo["MEXICO"], robustness["MAIN"], robustness["HIGH_CONFIDENCE"], output / "clinical")
    paths = {"mexico": geo["MEXICO"], "config": protocol / "MIRIPS_SCORE_CONFIG_v1.0.json",
        "spec": protocol / "MIRIPS_SCORE_SPEC_v1.0.md", "score_qa": protocol / "MIRIPS_EXTENDED146_DEFINITIVE_SCORE_QA_v1.txt"}
    for name, group in (("score", scores), ("pub", pubs), ("geo", geo), ("lopo", robustness), ("clinical", clinical)):
        paths.update({name + "_main": group["MAIN"], name + "_hc": group["HIGH_CONFIDENCE"]})
    if extended:
        from .extended_core.audit import update_audit_labels
        update_audit_labels(scores, pubs, geo, robustness, clinical, baseline)
    overrides = None if extended else json.loads((inputs / "frozen_source_hashes.json").read_text(encoding="utf-8"))
    if overrides is not None:
        overrides.update({paths[key].name: canonical_hash(paths[key]) for key in ("config", "spec")})
    tables = manuscript.run(paths, output / "manuscript", source_hash_overrides=overrides)
    groups = dict(score=scores, publication=pubs, geography=geo, lopo=robustness, clinical=clinical, tables=tables)
    files = [path for group in groups.values() for path in group.values()]
    if len(files) != 30 or {p.name for p in files} != set(GOLDEN_OUTPUTS):
        raise ValueError("The legacy engine did not produce the 30 expected outputs.")
    if not extended:
        mismatches = [p.name for p in files if canonical_hash(p) != canonical_hash(root / "reference" / p.name)]
        if mismatches:
            raise ValueError("The original results do not match the legacy reference: " + ", ".join(mismatches))
    return groups


def result_rows(groups: dict) -> dict:
    """One keyed row per microRNA, with all published analytical layers."""
    output = {}
    for aset in SETS:
        merged = {}
        for key in ("score", "publication", "geography", "lopo", "clinical"):
            for row in read_csv(groups[key][aset]):
                name = row["canonical_miRNA"]
                merged.setdefault(name, {}).update(row)
        output[aset] = list(merged.values())
    return output
