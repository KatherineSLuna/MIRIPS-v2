"""Bounded live smoke checks / clearly synthetic desktop demo. Never opens user DB."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app.api_clients import default_queries, search_and_save
from app.fulltext import retrieve_fulltext, attach_document
from app.importer import SourceSpec, prepare_initial_import
from app.project import ReviewProject
from app.mirips_core.io import read_csv
from test_audit import XML


def live(folder):
    queries = default_queries()
    report = {}
    for provider in ("PubMed", "Europe PMC"):
        try:
            query = queries[provider] + (" AND OPEN_ACCESS:Y" if provider == "Europe PMC" else "")
            result = search_and_save(provider, query, folder, max_results=1, progress=print)
            report[provider] = {"downloaded": result.downloaded, "total": result.total_available, "endpoint": result.endpoint}
            if provider == "Europe PMC" and result.downloaded:
                row = read_csv(result.path)[0]
                record = {"pmid": row["PMID"], "doi": row["DOI"], "record_id": "LIVE_SMOKE"}
                text = retrieve_fulltext(record, folder, progress=print)
                report["fulltext"] = {"status": text.status, "message": text.message,
                    "path": text.path, "identity_verified": bool(text.document and text.document["identity_verified"]),
                    "blocks": len(text.document["blocks"]) if text.document else 0}
        except Exception as error:
            report[provider] = {"error": str(error)}
    (folder / "live_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))


def demo(folder):
    from app.demonstration import create_demo_project
    project = create_demo_project(folder)
    print(str(project.folder))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("live", "demo"))
    args = parser.parse_args()
    folder = ROOT / "audit_results" / (args.mode + "_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    folder.mkdir(parents=True, exist_ok=False)
    (live if args.mode == "live" else demo)(folder)
