"""Local screening-corpus integration, separate from original MIRIPS evidence."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict, replace
from pathlib import Path

from screening.deduplication import build_historical_index
from .historical_corpus import (
    AUTHORIZED_CORPUS, AUTHORIZED_EVIDENCE, CorpusSpec, EvidenceSpec,
    audit_libraries, load_original_evidence, load_screening_corpus, match_record,
    outside_repository,
)

CORPUS_FIELDS = ("original_mirips_evidence", "original_evidence_ids", "corpus_match_ids", "corpus_match_basis")

# A blank historical status is retained for pre-corpus legacy reviews. Once the
# corpus is configured, automatic classification uses NOT_IN_HISTORICAL_CORPUS;
# a human decision that two ambiguous records are distinct uses
# HUMAN_CONFIRMED_DISTINCT. All eligibility gates share this single policy.
NEW_EVIDENCE_HISTORICAL_STATUSES = (
    "", "NEW_RECORD", "NOT_IN_HISTORICAL_CORPUS", "HUMAN_CONFIRMED_DISTINCT",
)


def is_new_evidence_eligible(record) -> bool:
    """Return whether an identity-resolved, active record can enter screening."""

    return bool(
        record
        and not int(record.get("historical_origin", 0) or 0)
        and record.get("duplicate_status") == "NEW_RECORD"
        and record.get("historical_status", "") in NEW_EVIDENCE_HISTORICAL_STATUSES
        and not int(record.get("archived", 0) or 0)
    )


def new_evidence_sql() -> str:
    """SQL equivalent of is_new_evidence_eligible for records-table queries."""

    statuses = ",".join(repr(value) for value in NEW_EVIDENCE_HISTORICAL_STATUSES)
    return (
        "archived = 0 AND historical_origin = 0 "
        "AND duplicate_status = 'NEW_RECORD' "
        f"AND historical_status IN ({statuses})"
    )


class CorpusProject:
    def _initialize_corpus(self, connection):
        connection.execute("""CREATE TABLE IF NOT EXISTS screening_corpus (
            record_id TEXT PRIMARY KEY, pmid TEXT NOT NULL, doi TEXT NOT NULL, payload TEXT NOT NULL)""")
        connection.execute("CREATE INDEX IF NOT EXISTS corpus_pmid ON screening_corpus(pmid)")
        connection.execute("CREATE INDEX IF NOT EXISTS corpus_doi ON screening_corpus(doi)")
        columns = {r["name"] for r in connection.execute("PRAGMA table_info(records)")}
        for field in CORPUS_FIELDS:
            if field not in columns:
                connection.execute(f"ALTER TABLE records ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")

    def verified_corpus(self):
        outside_repository(self.db_path)
        config = self.get_meta("screening_corpus_config")
        if not config:
            raise ValueError('Configure historical corpus.')
        config = json.loads(config)
        return load_screening_corpus(Path(config["path"]), CorpusSpec(**config["spec"]))

    def verified_original_evidence(self):
        config = self.get_meta("original_evidence_config")
        if not config:
            raise ValueError(
                "Select the authorised ORIGINAL_MIRIPS_EVIDENCE CSV once "
                "(142 publications)."
            )
        config = json.loads(config)
        return load_original_evidence(Path(config["path"]), EvidenceSpec(**config["spec"]))

    def configure_original_evidence(self, path, spec=AUTHORIZED_EVIDENCE):
        """Validate and remember the external 142-publication library locally."""

        path = outside_repository(Path(path))
        records, stats = load_original_evidence(path, spec)
        from .importer import load_historical_index
        _records, rows, summary = load_historical_index(
            path, spec.records, "KNOWN_MIRIPS_V1_EVIDENCE"
        )
        current = self.historical_count()
        if current not in (0, spec.records):
            raise ValueError(
                'Unexpected ORIGINAL_MIRIPS_EVIDENCE: '
                f"count {current} records; unchanged."
            )
        if not current:
            self.seed_historical_index(rows, {
                **summary,
                "library_kind": "ORIGINAL_MIRIPS_EVIDENCE",
                "policy": "AUTHORIZED_142_READ_ONLY",
            })
        else:
            with self.connection() as connection:
                stored_pmids = {
                    str(row[0]) for row in connection.execute(
                        "SELECT pmid FROM historical_records WHERE pmid != ''"
                    )
                }
            selected_pmids = {record.normalized_pmid for record in records}
            if stored_pmids != selected_pmids:
                raise ValueError(
                    "The selected CSV does not match the 142 records already "
                    'stored; no membership replaced.'
                )
        config = {"path": str(path), "spec": asdict(spec), **stats}
        self.set_meta("original_evidence_config", json.dumps(config, ensure_ascii=False))
        self.log("ORIGINAL_EVIDENCE_CONFIGURED", json.dumps(stats, ensure_ascii=False))
        return records, stats

    def _evidence_records(self):
        with self.connection() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM historical_records")]
        if not rows:
            raise ValueError('Original library missing.')
        return [replace(self._bibliographic(r), source_file=str(r.get("source_files", "")),
                        retrieval_date=str(r.get("retrieval_dates", ""))) for r in rows]

    @staticmethod
    def _memberships(record, corpus_index, evidence_index):
        status, ids, basis = match_record(record, corpus_index)
        evidence_status, evidence_ids, _ = match_record(record, evidence_index)
        return dict(historical_status=status if status != "NEW_RECORD" else "NOT_IN_HISTORICAL_CORPUS",
                    corpus_match_ids=ids, corpus_match_basis=basis,
                    original_mirips_evidence=("YES" if evidence_status == "ALREADY_SCREENED"
                                             else "UNCONFIRMED" if evidence_status == "POSSIBLE_DUPLICATE" else "NO"),
                    original_evidence_ids=evidence_ids), status, ids, basis

    def configure_screening_corpus(self, path, spec=AUTHORIZED_CORPUS):
        """Rebuild a local index atomically. Preserve all existing human decisions."""
        outside_repository(self.db_path)
        records, stats = load_screening_corpus(Path(path), spec)
        evidence = self._evidence_records()
        if spec == AUTHORIZED_CORPUS and len(evidence) != 142:
            raise ValueError("The exact authorised legacy library of 142 MIRIPS publications is required; it cannot be substituted or reconstructed.")
        corpus_index, evidence_index = build_historical_index(records), build_historical_index(evidence)
        report = audit_libraries(evidence, records)
        from .project import now_iso
        stamp = now_iso()
        preserved = []
        with self.connection() as db:
            db.execute("DELETE FROM screening_corpus")
            for record in records:
                rid = "CORPUS-" + record.normalized_pmid
                membership, _, _, _ = self._memberships(record, corpus_index, evidence_index)
                row = {**asdict(record), **membership, "record_id": rid,
                       "historical_origin": 1, "library_kind": "HISTORICAL_SCREENING_CORPUS",
                       "source_databases": "HISTORICAL_SCREENING_CORPUS | PubMed",
                       "screening_status": "", "final_status": ""}
                db.execute("INSERT INTO screening_corpus VALUES(?,?,?,?)",
                           (rid, record.normalized_pmid, record.normalized_doi, json.dumps(row, ensure_ascii=False)))
            for stored in db.execute("SELECT * FROM records").fetchall():
                row = dict(stored)
                membership, status, ids, basis = self._memberships(self._bibliographic(row), corpus_index, evidence_index)
                updates = dict(membership)
                if row["duplicate_resolution"]:
                    # Explicit human identity decisions survive index rebuilds.
                    updates = {}
                decided = row["screening_status"] not in ("", "PENDING") or bool(row["final_status"] or row["duplicate_resolution"])
                if status != "NEW_RECORD":
                    if decided:
                        preserved.append(row["record_id"])
                    else:
                        updates.update(duplicate_status=status, matched_historical_id=ids,
                                       duplicate_basis=basis, screening_status="", screening_order="")
                if updates:
                    db.execute("UPDATE records SET " + ",".join(k + "=?" for k in updates) + " WHERE record_id=?",
                               [*updates.values(), row["record_id"]])
            report["existing_decisions_preserved"] = preserved
            config = {"path": str(Path(path).expanduser().resolve()), "spec": asdict(spec), **stats}
            for key, value in (("screening_corpus_config", config), ("screening_corpus_audit", report)):
                db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (key, json.dumps(value, ensure_ascii=False)))
            db.execute("INSERT INTO activity(event_type,detail,created_at) VALUES(?,?,?)",
                       ("SCREENING_CORPUS_CONFIGURED", json.dumps({**stats, "existing_decisions_preserved": preserved,
                         "evidence_memberships_changed": False}, ensure_ascii=False), stamp))
        self.sync_working_csv()
        return report

    def prepare_corpus_sources(self, sources, progress=None):
        """All UI imports use this gate; no fallback to the 142 evidence rows."""
        from .demonstration import reject_demo_sources_in_research
        reject_demo_sources_in_research(self,sources)
        if self.is_generic and not self.get_meta('screening_corpus_config'):
            from .importer import prepare_initial_import, preserve_sources
            return prepare_initial_import(None, preserve_sources(sources, self.folder), progress,
                                          historical_status="PROJECT_IMPORT_NO_LEGACY_CORPUS")
        records, stats = self.verified_corpus()
        config = json.loads(self.get_meta("screening_corpus_config"))
        from .importer import prepare_initial_import, preserve_sources
        # This argument only loads the external CSV. It is never preserved/copied.
        _, rows, imports, summary = prepare_initial_import(
            Path(config["path"]), preserve_sources(sources, self.folder), progress,
            expected_historical_count=len(records), historical_status="ALREADY_SCREENED")
        self.verified_corpus()
        corpus_index = build_historical_index(records)
        evidence_index = build_historical_index(self._evidence_records())
        for row in rows:
            membership, _, _, _ = self._memberships(self._bibliographic(row), corpus_index, evidence_index)
            row.update(membership)
        return [], rows, imports, {**summary, "screening_corpus_sha256": stats["sha256"],
                                  "policy": "HISTORICAL_SCREENING_CORPUS", "original_evidence_unchanged": True}

    def _validate_corpus_batch(self, rows, summary):
        if not self.get_meta("screening_corpus_config"):
            # Legacy synthetic callers remain supported; the desktop always uses
            # prepare_corpus_sources and requires the authorized corpus.
            return
        records, stats = self.verified_corpus()
        if summary.get("screening_corpus_sha256") != stats["sha256"]:
            raise ValueError('Import was not validated against the configured corpus.')
        # Reclassify before committing, never trust callers' membership flags.
        ci, ei = build_historical_index(records), build_historical_index(self._evidence_records())
        for row in rows:
            membership, status, ids, basis = self._memberships(self._bibliographic(row), ci, ei)
            row.update(membership)
            if status != "NEW_RECORD":
                row.update(duplicate_status=status, matched_historical_id=ids, duplicate_basis=basis,
                           screening_status="", screening_order="")

    def corpus_candidates(self, identifiers):
        found = {}
        with self.connection() as db:
            for identity in identifiers:
                for r in db.execute("SELECT payload FROM screening_corpus WHERE record_id=? OR pmid=? OR doi=?",
                                    (identity, identity, identity.lower())):
                    row = json.loads(r[0]); found[row["record_id"]] = row
        return found

    def export_corpus_audit(self, destination):
        """Private local export, independent of scientific assets/calculation."""
        self.verified_corpus()
        destination = outside_repository(Path(destination) / "screening_corpus_audit.json").parent
        destination.mkdir(parents=True, exist_ok=True)
        report = json.loads(self.get_meta("screening_corpus_audit"))
        path = destination / "screening_corpus_audit.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        with self.connection() as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM screening_corpus ORDER BY pmid")]
        fields = ("record_id", "title", "pmid", "doi", "historical_status", "original_mirips_evidence", "source_databases")
        with (destination / "historical_screening_corpus_index.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader(); writer.writerows(rows)
        return path
