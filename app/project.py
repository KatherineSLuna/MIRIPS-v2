"""SQLite-backed state for a safe, resumable evidence review."""

from __future__ import annotations

import csv
import json
import shutil
import sqlite3
import threading
import uuid
import zipfile
from contextlib import contextmanager, closing
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator


from .corpus_project import (
    CorpusProject, CORPUS_FIELDS, is_new_evidence_eligible, new_evidence_sql,
)
from .selection import SelectionProject, TRACKING_FIELDS

SCHEMA_VERSION = "9"

# English public names; byte-identical aliases preserve existing integrations.
LEGACY_EXPORT_FILENAMES = {
    "historical_index_read_only.csv": "indice_historico_solo_lectura.csv",
    "new_records.csv": "registros_nuevos.csv",
    "duplicates_and_resolutions.csv": "duplicados_y_resoluciones.csv",
    "title_abstract_decisions.csv": "decisiones_titulo_resumen.csv",
    "full_text_tracking.csv": "seguimiento_textos_completos.csv",
    "full_text_decisions.csv": "decisiones_texto_completo.csv",
    "newly_included_reports.csv": "nuevos_incluidos_finales.csv",
    "audit_activity.csv": "actividad_auditoria.csv",
    "search_provenance.csv": "proveniencia_busquedas.csv",
    "prisma_summary.json": "resumen_prisma.json",
    "README.txt": "LEEME.txt",
}

MANUAL_SCREENING_EXCLUSION_REASONS = {
    "NON_ORIGINAL", "REVIEW_METAANALYSIS", "CONFERENCE_ABSTRACT_ONLY",
    "NON_HUMAN", "NON_GASTRIC_CANCER", "NON_MIRNA", "NON_BLOOD_MATRIX",
    "TISSUE_ONLY", "NON_DIAGNOSTIC_ENDPOINT", "PROGNOSIS_ONLY",
    "THERAPY_RESPONSE_ONLY", "TREATMENT_RESISTANCE_ONLY", "PRECLINICAL_ONLY",
    "INSUFFICIENT_INFORMATION", "OTHER",
}

HISTORICAL_RECORD_COLUMNS = (
    "record_id", "title", "abstract", "authors", "year", "journal",
    "doi", "pmid", "publication_types", "url", "source_databases",
    "source_record_ids", "retrieval_dates", "source_files",
    "historical_status", "rescue_suggested", "fulltext_status",
    "fulltext_path", "fulltext_source", "fulltext_notes", "fulltext_date",
    "created_at", "updated_at",
)

NEW_RECORD_COLUMNS = (
    "record_id", "title", "abstract", "authors", "year", "journal",
    "doi", "pmid", "publication_types", "url", "source_databases",
    "source_record_ids", "retrieval_dates", "source_files",
    "raw_record_count", "merge_basis", "duplicate_status",
    "matched_historical_id", "duplicate_basis", "duplicate_resolution",
    "duplicate_comment", "historical_origin", "historical_status",
    "rescue_suggested", "screening_order", "screening_status",
    "exclusion_reason", "screening_comment", "screening_reviewer",
    "screening_date", "fulltext_status", "fulltext_path",
    "fulltext_source", "fulltext_notes", "fulltext_date",
    "final_status", "final_exclusion_reason", "final_comment",
    "final_reviewer", "final_date", "archived", "archived_at",
    "archived_reason", "created_at", "updated_at",
)

NEW_RECORD_COLUMNS += CORPUS_FIELDS
NEW_RECORD_COLUMNS += TRACKING_FIELDS


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _safe_name(value: str) -> str:
    cleaned = "".join(
        character
        for character in value.strip()
        if character.isalnum() or character in "-_ "
    )
    return cleaned.strip() or 'MIRIPS review'


class ReviewProject(SelectionProject, CorpusProject):
    """One evidence review stored in a regular folder and SQLite file."""

    def __init__(self, folder: Path):
        self.folder = folder.expanduser().resolve()
        self.db_path = self.folder / "mirips_review.db"
        if not self.db_path.is_file():
            raise FileNotFoundError(f"Review missing: {self.folder}")
        self._csv_lock = threading.RLock()
        self.csv_warning = ""
        self._initialize()

    @classmethod
    def create(cls, folder: Path, name: str, reviewer: str = "", *, profile: str = "GENERIC") -> "ReviewProject":
        folder = folder.expanduser().resolve()
        folder.mkdir(parents=True, exist_ok=True)
        db_path = folder / "mirips_review.db"
        if db_path.exists():
            raise FileExistsError(f"Review exists: {folder}")
        if profile not in {'GENERIC', 'MIRIPS_LEGACY'}:
            raise ValueError('Invalid profile')
        with closing(sqlite3.connect(db_path)) as bootstrap, bootstrap:
            bootstrap.execute("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL DEFAULT '')")
            bootstrap.execute("INSERT INTO meta VALUES('project_profile',?)", (profile,))
        project = cls(folder)
        project.set_meta("project_name", _safe_name(name))
        project.set_meta("default_reviewer", reviewer.strip())
        project.set_meta("created_at", now_iso())
        project.set_meta("schema_version", SCHEMA_VERSION)
        project.log("REVIEW_CREATED", f"Review created: {_safe_name(name)}")
        return project

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "exports").mkdir(exist_ok=True)
        (self.folder / "backups").mkdir(exist_ok=True)
        # Keep a recoverable pre-migration snapshot when opening older reviews.
        with closing(sqlite3.connect(self.db_path)) as source:
            has_meta = source.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone()
            version = source.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() if has_meta else None
            if version and version[0] != SCHEMA_VERSION:
                backup = self.folder / "backups" / ("antes_migracion_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".db")
                with closing(sqlite3.connect(backup)) as target:
                    source.backup(target)
        with self.connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS imports (
                    import_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_database TEXT NOT NULL,
                    source_file TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    import_format TEXT NOT NULL,
                    search_date TEXT NOT NULL DEFAULT '',
                    retrieval_date TEXT NOT NULL DEFAULT '',
                    strategy_file TEXT NOT NULL DEFAULT '',
                    strategy_sha256 TEXT NOT NULL DEFAULT '',
                    records_retrieved INTEGER NOT NULL,
                    retrieval_method TEXT NOT NULL DEFAULT 'FILE_IMPORT',
                    query_text TEXT NOT NULL DEFAULT '',
                    total_available INTEGER NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    imported_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS records (
                    record_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    abstract TEXT NOT NULL DEFAULT '',
                    authors TEXT NOT NULL DEFAULT '',
                    year TEXT NOT NULL DEFAULT '',
                    journal TEXT NOT NULL DEFAULT '',
                    doi TEXT NOT NULL DEFAULT '',
                    pmid TEXT NOT NULL DEFAULT '',
                    publication_types TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    source_databases TEXT NOT NULL DEFAULT '',
                    source_record_ids TEXT NOT NULL DEFAULT '',
                    retrieval_dates TEXT NOT NULL DEFAULT '',
                    source_files TEXT NOT NULL DEFAULT '',
                    raw_record_count INTEGER NOT NULL DEFAULT 1,
                    merge_basis TEXT NOT NULL DEFAULT '',
                    duplicate_status TEXT NOT NULL DEFAULT '',
                    matched_historical_id TEXT NOT NULL DEFAULT '',
                    duplicate_basis TEXT NOT NULL DEFAULT '',
                    duplicate_resolution TEXT NOT NULL DEFAULT '',
                    duplicate_comment TEXT NOT NULL DEFAULT '',
                    historical_origin INTEGER NOT NULL DEFAULT 0,
                    historical_status TEXT NOT NULL DEFAULT '',
                    rescue_suggested INTEGER NOT NULL DEFAULT 0,
                    screening_order INTEGER,
                    screening_status TEXT NOT NULL DEFAULT '',
                    exclusion_reason TEXT NOT NULL DEFAULT '',
                    screening_comment TEXT NOT NULL DEFAULT '',
                    screening_reviewer TEXT NOT NULL DEFAULT '',
                    screening_date TEXT NOT NULL DEFAULT '',
                    fulltext_status TEXT NOT NULL DEFAULT 'NOT_TRACKED',
                    fulltext_path TEXT NOT NULL DEFAULT '',
                    fulltext_source TEXT NOT NULL DEFAULT '',
                    fulltext_notes TEXT NOT NULL DEFAULT '',
                    fulltext_date TEXT NOT NULL DEFAULT '',
                    final_status TEXT NOT NULL DEFAULT '',
                    final_exclusion_reason TEXT NOT NULL DEFAULT '',
                    final_comment TEXT NOT NULL DEFAULT '',
                    final_reviewer TEXT NOT NULL DEFAULT '',
                    final_date TEXT NOT NULL DEFAULT '',
                    archived INTEGER NOT NULL DEFAULT 0,
                    archived_at TEXT NOT NULL DEFAULT '',
                    archived_reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS historical_records (
                    record_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    abstract TEXT NOT NULL DEFAULT '',
                    authors TEXT NOT NULL DEFAULT '',
                    year TEXT NOT NULL DEFAULT '',
                    journal TEXT NOT NULL DEFAULT '',
                    doi TEXT NOT NULL DEFAULT '',
                    pmid TEXT NOT NULL DEFAULT '',
                    publication_types TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    source_databases TEXT NOT NULL DEFAULT 'HISTORICAL_PUBMED',
                    source_record_ids TEXT NOT NULL DEFAULT '',
                    retrieval_dates TEXT NOT NULL DEFAULT '',
                    source_files TEXT NOT NULL DEFAULT '',
                    historical_status TEXT NOT NULL DEFAULT 'PREVIOUSLY_SCREENED_NOT_RESCREENED',
                    rescue_suggested INTEGER NOT NULL DEFAULT 0,
                    fulltext_status TEXT NOT NULL DEFAULT 'NOT_TRACKED',
                    fulltext_path TEXT NOT NULL DEFAULT '',
                    fulltext_source TEXT NOT NULL DEFAULT '',
                    fulltext_notes TEXT NOT NULL DEFAULT '',
                    fulltext_date TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_records_duplicate
                    ON records(duplicate_status, duplicate_resolution);
                CREATE INDEX IF NOT EXISTS idx_records_screening
                    ON records(screening_status, screening_order);
                CREATE INDEX IF NOT EXISTS idx_records_fulltext
                    ON records(fulltext_status, historical_origin);
                CREATE INDEX IF NOT EXISTS idx_records_title
                    ON records(title);
                CREATE INDEX IF NOT EXISTS idx_historical_fulltext
                    ON historical_records(fulltext_status);
                CREATE INDEX IF NOT EXISTS idx_historical_title
                    ON historical_records(title);

                CREATE TABLE IF NOT EXISTS activity (
                    activity_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    record_id TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS screening_batches (
                    batch_id TEXT PRIMARY KEY,
                    batch_name TEXT NOT NULL UNIQUE,
                    source_file TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    authorized_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS screening_batch_records (
                    batch_id TEXT NOT NULL REFERENCES screening_batches(batch_id),
                    record_id TEXT NOT NULL REFERENCES records(record_id),
                    position INTEGER NOT NULL,
                    scientific_unit_id TEXT NOT NULL UNIQUE,
                    metadata_json TEXT NOT NULL,
                    audit_json TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY(batch_id, record_id)
                );
                CREATE INDEX IF NOT EXISTS screening_batch_record_id
                    ON screening_batch_records(record_id);
                """
            )
            import_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(imports)").fetchall()
            }
            migrations = {
                "retrieval_method": "TEXT NOT NULL DEFAULT 'FILE_IMPORT'",
                "query_text": "TEXT NOT NULL DEFAULT ''",
                "total_available": "INTEGER NOT NULL DEFAULT 0",
                "notes": "TEXT NOT NULL DEFAULT ''",
            }
            for column, definition in migrations.items():
                if column not in import_columns:
                    connection.execute(f"ALTER TABLE imports ADD COLUMN {column} {definition}")
            record_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(records)").fetchall()
            }
            record_migrations = {
                "duplicate_of_id": "TEXT NOT NULL DEFAULT ''",
                "archived": "INTEGER NOT NULL DEFAULT 0",
                "archived_at": "TEXT NOT NULL DEFAULT ''",
                "archived_reason": "TEXT NOT NULL DEFAULT ''",
            }
            for column, definition in record_migrations.items():
                if column not in record_columns:
                    connection.execute(f"ALTER TABLE records ADD COLUMN {column} {definition}")
            connection.execute(
                """
                INSERT OR IGNORE INTO historical_records(
                    record_id,title,abstract,authors,year,journal,doi,pmid,
                    publication_types,url,source_databases,source_record_ids,
                    retrieval_dates,source_files,historical_status,rescue_suggested,
                    fulltext_status,fulltext_path,fulltext_source,fulltext_notes,
                    fulltext_date,created_at,updated_at
                )
                SELECT
                    record_id,title,abstract,authors,year,journal,doi,pmid,
                    publication_types,url,source_databases,source_record_ids,
                    retrieval_dates,source_files,
                    'PREVIOUSLY_SCREENED_NOT_RESCREENED',rescue_suggested,
                    fulltext_status,fulltext_path,fulltext_source,fulltext_notes,
                    fulltext_date,created_at,updated_at
                FROM records WHERE historical_origin = 1
                """
            )
            connection.execute("DELETE FROM records WHERE historical_origin = 1")
            connection.execute(
                "UPDATE historical_records SET historical_status = "
                "'PREVIOUSLY_SCREENED_NOT_RESCREENED' WHERE historical_status = ''"
            )
            connection.execute(
                "INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (SCHEMA_VERSION,),
            )
            self._initialize_corpus(connection)
            self._initialize_selection(connection)

    @staticmethod
    def _bibliographic(row):
        from screening.bibliography import BibliographicRecord
        return BibliographicRecord(
            **{key: str(row.get(key, "") or "") for key in ("title", "abstract", "authors", "year", "journal", "doi", "pmid", "publication_types", "url")},
            source_database=str(row.get("source_databases", "")), source_record_id=str(row["record_id"]),
            retrieval_date="", source_file="", input_order=0,
        )

    def _prior_match(self, row, index):
        from screening.deduplication import confirmed_bibliographic_match, identifier_conflict, possible_bibliographic_match
        from screening.bibliography import title_block
        candidate = self._bibliographic(row)
        exact = set(index.by_pmid.get(candidate.normalized_pmid, ())) | set(index.by_doi.get(candidate.normalized_doi, ()))
        if len(exact) == 1 and not identifier_conflict(candidate, next(iter(exact))):
            return next(iter(exact)).source_record_id, []
        if exact:
            return "", sorted(r.source_record_id for r in exact)
        confirmed = [r for r in index.by_title.get(candidate.normalized_title, ()) if confirmed_bibliographic_match(candidate, r)]
        if len(confirmed) == 1:
            return confirmed[0].source_record_id, []
        possible = [r.source_record_id for r in index.by_block.get(title_block(candidate.title), ()) if possible_bibliographic_match(candidate, r)]
        return "", sorted(set(possible + [r.source_record_id for r in confirmed]))

    def get_meta(self, key: str, default: str = "") -> str:
        with self.connection() as connection:
            row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: object) -> None:
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    @property
    def name(self) -> str:
        return self.get_meta("project_name", self.folder.name)

    @property
    def reviewer(self) -> str:
        return self.get_meta("default_reviewer", "")

    def log(self, event_type: str, detail: str = "", record_id: str = "") -> None:
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO activity(event_type, record_id, detail, created_at) VALUES(?, ?, ?, ?)",
                (event_type, record_id, detail, now_iso()),
            )

    def has_import(self) -> bool:
        with self.connection() as connection:
            count = connection.execute("SELECT COUNT(*) AS n FROM imports").fetchone()["n"]
        return bool(count)

    @staticmethod
    def _attach_screening_batch_metadata(
        connection: sqlite3.Connection,
        records: list[dict[str, object]],
    ) -> list[dict[str, object]]:
        """Attach presentation-only batch metadata without changing decisions."""

        if not records:
            return records
        identifiers = [str(record["record_id"]) for record in records]
        placeholders = ",".join("?" for _ in identifiers)
        rows = connection.execute(
            f"""
            SELECT sbr.record_id,sbr.scientific_unit_id,sbr.metadata_json,
                   sb.batch_id,sb.batch_name
            FROM screening_batch_records sbr
            JOIN screening_batches sb USING(batch_id)
            WHERE sbr.record_id IN ({placeholders})
            """,
            identifiers,
        ).fetchall()
        metadata: dict[str, dict[str, object]] = {}
        for row in rows:
            try:
                payload = json.loads(row["metadata_json"])
            except (TypeError, json.JSONDecodeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            metadata[str(row["record_id"])] = {
                **payload,
                "scientific_unit_id": row["scientific_unit_id"],
                "screening_batch_id": row["batch_id"],
                "screening_batch_name": row["batch_name"],
            }
        return [{**record, **metadata.get(str(record["record_id"]), {})} for record in records]

    def create_manual_screening_batch(
        self,
        batch_name: str,
        rows: list[dict[str, object]],
        source_path: Path,
        source_sha256: str,
    ) -> dict[str, object]:
        """Install an explicitly authorized, identity-resolved human-screening batch."""

        batch_name = batch_name.strip()
        source_path = source_path.expanduser().resolve()
        if not batch_name:
            raise ValueError("The batch needs a name")
        if not rows:
            raise ValueError('Empty batch')
        scientific_ids = [str(row.get("scientific_unit_id", "")).strip() for row in rows]
        if any(not value for value in scientific_ids) or len(scientific_ids) != len(set(scientific_ids)):
            raise ValueError("Each scientific unit must appear exactly once")
        if any(row.get("identity_status") != "NEW_SCIENTIFIC_UNIT" for row in rows):
            raise ValueError('Unresolved batch')
        if any(str(row.get("identity_hold", "NO")).upper() != "NO" for row in rows):
            raise ValueError('Identity review pending')

        stamp = now_iso()
        batch_id = "BATCH-" + uuid.uuid5(uuid.NAMESPACE_URL, batch_name + "|" + source_sha256).hex[:20].upper()
        with self.connection() as connection:
            existing_batch = connection.execute(
                "SELECT * FROM screening_batches WHERE batch_name=?", (batch_name,)
            ).fetchone()
            if existing_batch:
                count = connection.execute(
                    "SELECT COUNT(*) FROM screening_batch_records WHERE batch_id=?",
                    (existing_batch["batch_id"],),
                ).fetchone()[0]
                if existing_batch["source_sha256"] == source_sha256 and count == len(rows):
                    return {
                        "batch_id": existing_batch["batch_id"], "batch_name": batch_name,
                        "tasks": count, "already_installed": True,
                    }
                raise ValueError("A batch with that name and different content already exists")

            placeholders = ",".join("?" for _ in scientific_ids)
            collisions = connection.execute(
                f"SELECT record_id FROM records WHERE record_id IN ({placeholders})", scientific_ids
            ).fetchall()
            if collisions:
                raise ValueError('Existing scientific_unit_id')

            for row in rows:
                pmids = [value.strip() for value in str(row.get("pmid", "")).split("|") if value.strip()]
                dois = [value.strip().casefold() for value in str(row.get("doi", "")).split("|") if value.strip()]
                historical = []
                if pmids:
                    marks = ",".join("?" for _ in pmids)
                    historical.extend(connection.execute(
                        f"SELECT record_id FROM screening_corpus WHERE pmid IN ({marks})", pmids
                    ).fetchall())
                if dois:
                    marks = ",".join("?" for _ in dois)
                    historical.extend(connection.execute(
                        f"SELECT record_id FROM screening_corpus WHERE lower(doi) IN ({marks})", dois
                    ).fetchall())
                if historical:
                    raise ValueError(
                        f"{row['scientific_unit_id']} matches history; not promoted"
                    )

            connection.execute(
                "INSERT INTO screening_batches VALUES(?,?,?,?,?,?,?)",
                (batch_id, batch_name, source_path.name, str(source_path), source_sha256, len(rows), stamp),
            )
            connection.execute(
                """
                INSERT INTO imports(
                    source_database,source_file,source_path,source_sha256,import_format,
                    records_retrieved,retrieval_method,notes,imported_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (batch_name, source_path.name, str(source_path), source_sha256, "CSV",
                 len(rows), "AUTHORIZED_POST_IDENTITY_MANUAL_BATCH",
                 f"{len(rows)} units for human review; "
                 'prescreening not a decision.', stamp),
            )
            next_order = int(connection.execute(
                "SELECT COALESCE(MAX(screening_order),0) FROM records"
            ).fetchone()[0])
            columns = NEW_RECORD_COLUMNS
            insert = f"INSERT INTO records({','.join(columns)}) VALUES({','.join('?' for _ in columns)})"
            for position, row in enumerate(rows, 1):
                next_order += 1
                source_ids = " | ".join(value for value in (
                    str(row.get("pubmed_id", "")).strip(), str(row.get("scopus_eid", "")).strip(),
                    str(row.get("embase_pui", "")).strip(), str(row.get("embase_accession", "")).strip(),
                    str(row.get("wos_ut", "")).strip(), str(row.get("europe_pmc_id", "")).strip(),
                ) if value)
                prepared = {
                    "record_id": row["scientific_unit_id"], "title": row.get("title", ""),
                    "abstract": row.get("abstract", ""), "authors": row.get("authors", ""),
                    "year": row.get("year", ""), "journal": row.get("journal", ""),
                    "doi": row.get("doi", ""), "pmid": row.get("pmid", ""),
                    "publication_types": row.get("document_type", ""), "url": "",
                    "source_databases": row.get("sources", ""), "source_record_ids": source_ids,
                    "retrieval_dates": "", "source_files": source_path.name,
                    "raw_record_count": max(1, len([value for value in str(row.get("sources", "")).split("|") if value.strip()])),
                    "merge_basis": "POST_IDENTITY_AUTHORIZED_MANUAL_BATCH",
                    "duplicate_status": "NEW_RECORD", "matched_historical_id": "",
                    "duplicate_basis": "", "duplicate_resolution": "", "duplicate_comment": "",
                    "historical_origin": 0, "historical_status": "NEW_RECORD", "rescue_suggested": 0,
                    "screening_order": next_order, "screening_status": "PENDING",
                    "exclusion_reason": "", "screening_comment": "", "screening_reviewer": "",
                    "screening_date": "", "fulltext_status": "NOT_TRACKED", "fulltext_path": "",
                    "fulltext_source": "", "fulltext_notes": "", "fulltext_date": "",
                    "final_status": "", "final_exclusion_reason": "", "final_comment": "",
                    "final_reviewer": "", "final_date": "", "archived": 0,
                    "archived_at": "", "archived_reason": "", "created_at": stamp, "updated_at": stamp,
                    "duplicate_of_id": "", "original_mirips_evidence": "NO",
                    "original_evidence_ids": "", "corpus_match_ids": "", "corpus_match_basis": "",
                }
                connection.execute(insert, [prepared.get(column, "") for column in columns])
                metadata = {
                    key: row.get(key, "") for key in (
                        "pmcid", "pubmed_id", "scopus_eid", "embase_pui", "embase_accession",
                        "wos_ut", "europe_pmc_id", "publication_status", "preferred_version",
                        "all_version_ids", "has_alternative_versions", "provenance",
                        "merged_from_scientific_unit_ids",
                    )
                }
                audit = {
                    key: row.get(key, "") for key in row
                    if key.startswith("assistant_") or key.startswith("current_prescreen_")
                }
                connection.execute(
                    "INSERT INTO screening_batch_records VALUES(?,?,?,?,?,?)",
                    (batch_id, row["scientific_unit_id"], position, row["scientific_unit_id"],
                     json.dumps(metadata, ensure_ascii=False), json.dumps(audit, ensure_ascii=False)),
                )
            summary = {
                "batch_id": batch_id, "batch_name": batch_name, "tasks": len(rows),
                "source_sha256": source_sha256, "all_pending": True,
            }
            connection.execute(
                "INSERT INTO meta(key,value) VALUES('active_screening_batch',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (batch_id,),
            )
            connection.execute(
                "INSERT INTO meta(key,value) VALUES('last_batch_summary',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(summary, ensure_ascii=False),),
            )
            connection.execute(
                "INSERT INTO activity(event_type,detail,created_at) VALUES(?,?,?)",
                ("AUTHORIZED_MANUAL_SCREENING_BATCH_CREATED", json.dumps(summary, ensure_ascii=False), stamp),
            )
        self.sync_working_csv()
        return {**summary, "already_installed": False}

    def historical_count(self) -> int:
        with self.connection() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM historical_records").fetchone()[0])

    def seed_historical_index(
        self,
        historical_rows: list[dict[str, object]],
        summary: dict[str, object],
    ) -> bool:
        """Install the bundled MIRIPS v1 evidence index once, without creating a search batch."""

        if self.historical_count():
            return False
        stamp = now_iso()
        placeholders = ",".join("?" for _ in HISTORICAL_RECORD_COLUMNS)
        sql = (
            f"INSERT INTO historical_records({','.join(HISTORICAL_RECORD_COLUMNS)}) "
            f"VALUES({placeholders})"
        )
        with self.connection() as connection:
            for row in historical_rows:
                values = [row.get(column, "") for column in HISTORICAL_RECORD_COLUMNS]
                values[HISTORICAL_RECORD_COLUMNS.index("created_at")] = stamp
                values[HISTORICAL_RECORD_COLUMNS.index("updated_at")] = stamp
                connection.execute(sql, values)
            connection.execute(
                "INSERT INTO meta(key, value) VALUES('historical_index_summary', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(summary, ensure_ascii=False),),
            )
            connection.execute(
                "INSERT INTO activity(event_type, detail, created_at) VALUES(?, ?, ?)",
                ("MIRIPS_V1_INDEX_INSTALLED", json.dumps(summary, ensure_ascii=False), stamp),
            )
        return True

    @staticmethod
    def _pipe_union(left: object, right: object) -> str:
        values = {
            value.strip()
            for text in (str(left or ""), str(right or ""))
            for value in text.split("|")
            if value.strip()
        }
        return " | ".join(sorted(values))

    def append_search_batch(
        self,
        historical_rows: list[dict[str, object]],
        result_rows: list[dict[str, object]],
        import_rows: list[dict[str, object]],
        summary: dict[str, object],
    ) -> None:
        """Append a new search batch while preserving every prior human decision."""

        self._validate_corpus_batch(result_rows, summary)
        from .demonstration import reject_demo_rows_in_research
        reject_demo_rows_in_research(self,[*historical_rows,*result_rows])
        stamp = now_iso()
        with self.connection() as connection:
            from screening.deduplication import build_historical_index
            prior_rows = [dict(row) for row in connection.execute("SELECT * FROM records")]
            prior_index = build_historical_index([self._bibliographic(row) for row in prior_rows])
            historical_count = int(
                connection.execute("SELECT COUNT(*) FROM historical_records").fetchone()[0]
            )
            if not historical_count and summary.get("policy") != "HISTORICAL_SCREENING_CORPUS":
                placeholders = ",".join("?" for _ in HISTORICAL_RECORD_COLUMNS)
                sql = (
                    f"INSERT INTO historical_records({','.join(HISTORICAL_RECORD_COLUMNS)}) "
                    f"VALUES({placeholders})"
                )
                for row in historical_rows:
                    values = [row.get(column, "") for column in HISTORICAL_RECORD_COLUMNS]
                    values[HISTORICAL_RECORD_COLUMNS.index("created_at")] = stamp
                    values[HISTORICAL_RECORD_COLUMNS.index("updated_at")] = stamp
                    connection.execute(sql, values)

            for row in import_rows:
                connection.execute(
                    """
                    INSERT INTO imports(
                        source_database, source_file, source_path, source_sha256,
                        import_format, search_date, retrieval_date, strategy_file,
                        strategy_sha256, records_retrieved, retrieval_method,
                        query_text, total_available, notes, imported_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row.get("source_database", ""), row.get("source_file", ""),
                        row.get("source_path", ""), row.get("source_sha256", ""),
                        row.get("import_format", ""), row.get("search_date", ""),
                        row.get("retrieval_date", ""), row.get("strategy_file", ""),
                        row.get("strategy_sha256", ""), int(row.get("records_retrieved", 0)),
                        row.get("retrieval_method", "FILE_IMPORT"), row.get("query_text", ""),
                        int(row.get("total_available", 0)), row.get("notes", ""), stamp,
                    ),
                )

            next_order = int(
                connection.execute(
                    "SELECT COALESCE(MAX(CAST(NULLIF(screening_order, '') AS INTEGER)), 0) "
                    "FROM records"
                ).fetchone()[0]
            )
            placeholders = ",".join("?" for _ in NEW_RECORD_COLUMNS)
            insert_sql = (
                f"INSERT INTO records({','.join(NEW_RECORD_COLUMNS)}) VALUES({placeholders})"
            )
            added = 0
            refreshed = 0
            for row in result_rows:
                row = dict(row)
                existing = connection.execute(
                    "SELECT * FROM records WHERE record_id = ?", (row.get("record_id", ""),)
                ).fetchone()
                if existing:
                    from screening.deduplication import identifier_conflict
                    if identifier_conflict(self._bibliographic(dict(existing)), self._bibliographic(row)):
                        import hashlib
                        row["record_id"] = str(row["record_id"]) + "-" + hashlib.sha256(
                            (str(row.get("pmid", "")) + "|" + str(row.get("doi", "")) + "|" + str(row.get("title", ""))).encode()).hexdigest()[:8]
                        existing = connection.execute("SELECT * FROM records WHERE record_id=?", (row["record_id"],)).fetchone()
                if not existing:
                    matched_id, possible = self._prior_match(row, prior_index)
                    if matched_id:
                        existing = connection.execute("SELECT * FROM records WHERE record_id=?", (matched_id,)).fetchone()
                        row["record_id"] = matched_id
                    elif possible and row.get("duplicate_status") == "NEW_RECORD":
                        row.update(duplicate_status="POSSIBLE_DUPLICATE", matched_historical_id=" | ".join(possible),
                                   duplicate_basis="PRIOR_BATCH_POSSIBLE_MATCH", screening_status="", screening_order="")
                if existing:
                    current = dict(existing)
                    updates: dict[str, object] = {
                        field: self._pipe_union(current.get(field, ""), row.get(field, ""))
                        for field in (
                            "source_databases", "source_record_ids", "retrieval_dates",
                            "source_files", "merge_basis",
                        )
                    }
                    for field in (
                        "title", "abstract", "authors", "journal", "publication_types", "url",
                    ):
                        candidate = str(row.get(field, "") or "")
                        if len(candidate) > len(str(current.get(field, "") or "")):
                            updates[field] = candidate
                    for field in ("year", "doi", "pmid"):
                        if not current.get(field) and row.get(field):
                            updates[field] = row[field]
                    updates["raw_record_count"] = int(current.get("raw_record_count", 1)) + int(
                        row.get("raw_record_count", 1)
                    )
                    if summary.get("policy") == "HISTORICAL_SCREENING_CORPUS" and not current.get("duplicate_resolution"):
                        updates.update({k: row.get(k, "") for k in (*CORPUS_FIELDS, "historical_status")})
                        # A less complete retrieval must not erase a confirmed
                        # membership of the same unambiguously merged identity.
                        if current.get("historical_status") == "ALREADY_SCREENED":
                            updates.update({k: current.get(k, "") for k in
                                            ("historical_status", "corpus_match_ids", "corpus_match_basis")})
                        if current.get("original_mirips_evidence") == "YES":
                            updates.update({k: current.get(k, "") for k in
                                            ("original_mirips_evidence", "original_evidence_ids")})
                        if (current.get("screening_status") in ("", "PENDING")
                                and not current.get("final_status") and not current.get("duplicate_resolution")
                                and row.get("historical_status") in ("ALREADY_SCREENED", "POSSIBLE_DUPLICATE")):
                            updates.update({k: row.get(k, "") for k in
                                ("duplicate_status", "matched_historical_id", "duplicate_basis", "screening_status", "screening_order")})
                    updates["updated_at"] = stamp
                    assignments = ", ".join(f"{field} = ?" for field in updates)
                    connection.execute(
                        f"UPDATE records SET {assignments} WHERE record_id = ?",
                        [*updates.values(), row["record_id"]],
                    )
                    refreshed += 1
                    continue
                prepared = dict(row)
                if prepared.get("duplicate_status") == "NEW_RECORD":
                    next_order += 1
                    prepared["screening_order"] = next_order
                prepared["archived"] = 0
                prepared["created_at"] = stamp
                prepared["updated_at"] = stamp
                values = [prepared.get(column, "") for column in NEW_RECORD_COLUMNS]
                connection.execute(insert_sql, values)
                added += 1

            batch_summary = {**summary, "records_added": added, "records_refreshed": refreshed}
            connection.execute(
                "INSERT INTO meta(key, value) VALUES('last_batch_summary', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(batch_summary, ensure_ascii=False),),
            )
            connection.execute(
                "INSERT INTO activity(event_type, detail, created_at) VALUES(?, ?, ?)",
                ("SEARCH_BATCH_APPENDED", json.dumps(batch_summary, ensure_ascii=False), stamp),
            )
        self.sync_working_csv()

    def replace_initial_import(
        self,
        historical_rows: list[dict[str, object]],
        result_rows: list[dict[str, object]],
        import_rows: list[dict[str, object]],
        summary: dict[str, object],
    ) -> None:
        """Write the first phase-zero import as one transaction."""

        if self.has_import():
            raise RuntimeError(
                'Review already contains an import.'
            )
        from .demonstration import reject_demo_rows_in_research
        reject_demo_rows_in_research(self,[*historical_rows,*result_rows])
        stamp = now_iso()
        with self.connection() as connection:
            for row in import_rows:
                connection.execute(
                    """
                    INSERT INTO imports(
                        source_database, source_file, source_path, source_sha256,
                        import_format, search_date, retrieval_date, strategy_file,
                        strategy_sha256, records_retrieved, retrieval_method,
                        query_text, total_available, notes, imported_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row.get("source_database", ""),
                        row.get("source_file", ""),
                        row.get("source_path", ""),
                        row.get("source_sha256", ""),
                        row.get("import_format", ""),
                        row.get("search_date", ""),
                        row.get("retrieval_date", ""),
                        row.get("strategy_file", ""),
                        row.get("strategy_sha256", ""),
                        int(row.get("records_retrieved", 0)),
                        row.get("retrieval_method", "FILE_IMPORT"),
                        row.get("query_text", ""),
                        int(row.get("total_available", 0)),
                        row.get("notes", ""),
                        stamp,
                    ),
                )
            historical_columns = HISTORICAL_RECORD_COLUMNS
            historical_placeholders = ",".join("?" for _ in historical_columns)
            historical_sql = (
                f"INSERT INTO historical_records({','.join(historical_columns)}) "
                f"VALUES({historical_placeholders})"
            )
            for row in historical_rows:
                values = [row.get(column, "") for column in historical_columns]
                values[historical_columns.index("created_at")] = stamp
                values[historical_columns.index("updated_at")] = stamp
                connection.execute(historical_sql, values)

            columns = NEW_RECORD_COLUMNS
            placeholders = ",".join("?" for _ in columns)
            sql = f"INSERT INTO records({','.join(columns)}) VALUES({placeholders})"
            for row in result_rows:
                values = [row.get(column, "") for column in columns]
                values[columns.index("archived")] = int(row.get("archived", 0) or 0)
                values[columns.index("created_at")] = stamp
                values[columns.index("updated_at")] = stamp
                connection.execute(sql, values)
            connection.execute(
                "INSERT INTO meta(key, value) VALUES('phase_zero_summary', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(summary, ensure_ascii=False),),
            )
            connection.execute(
                "INSERT INTO activity(event_type, detail, created_at) VALUES(?, ?, ?)",
                ("PHASE_ZERO_IMPORTED", json.dumps(summary, ensure_ascii=False), stamp),
            )
        self.sync_working_csv()

    _HISTORICAL_DISPLAY_FIELDS = (
        "title", "abstract", "authors", "year", "journal", "doi", "pmid",
        "publication_types", "url",
    )

    @staticmethod
    def _corpus_metadata_by_pmid(
        connection: sqlite3.Connection, pmids: Iterable[object]
    ) -> dict[str, dict[str, object]]:
        """Load presentation metadata for exact PMID matches without changing either library."""

        values = sorted({str(pmid).strip() for pmid in pmids if str(pmid).strip()})
        if not values:
            return {}
        placeholders = ",".join("?" for _ in values)
        rows = connection.execute(
            f"SELECT pmid, payload FROM screening_corpus WHERE pmid IN ({placeholders})",
            values,
        ).fetchall()
        result: dict[str, dict[str, object]] = {}
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(payload, dict) and str(payload.get("pmid", "")).strip() == str(row["pmid"]):
                result[str(row["pmid"])] = payload
        return result

    def get_record(self, record_id: str) -> dict[str, object] | None:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM records WHERE record_id = ?", (record_id,)).fetchone()
            if row:
                enriched = self._attach_screening_batch_metadata(connection, [dict(row)])[0]
                return self._resolved_paths(enriched)
            historical = connection.execute(
                "SELECT * FROM historical_records WHERE record_id = ?", (record_id,)
            ).fetchone()
            corpus_metadata = self._corpus_metadata_by_pmid(
                connection, [historical["pmid"]] if historical else []
            )
        if historical:
            return self._resolved_paths(
                self._historical_record(
                    dict(historical), corpus_metadata.get(str(historical["pmid"]))
                )
            )
        return self.corpus_candidates([record_id]).get(record_id)

    def _historical_record(
        self,
        row: dict[str, object],
        corpus_metadata: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Present MIRIPS membership with bibliographic data from its exact corpus PMID."""

        displayed = dict(row)
        if corpus_metadata and str(row.get("pmid", "")).strip() == str(corpus_metadata.get("pmid", "")).strip():
            for field in self._HISTORICAL_DISPLAY_FIELDS:
                if not str(displayed.get(field, "") or "").strip():
                    displayed[field] = corpus_metadata.get(field, "")
            displayed["source_databases"] = self._pipe_union(
                "ORIGINAL_MIRIPS_EVIDENCE",
                self._pipe_union(
                    str(displayed.get("source_databases", "")),
                    str(corpus_metadata.get("source_databases", "")),
                ),
            )
            displayed["bibliographic_metadata_source"] = "HISTORICAL_SCREENING_CORPUS"

        return {
            **displayed,
            "historical_origin": 1,
            "library_kind": "ORIGINAL_MIRIPS_EVIDENCE",
            "original_mirips_evidence": "YES",
            "duplicate_status": "HISTORICAL_INDEX",
            "duplicate_resolution": "PREVIOUSLY_SCREENED",
            "duplicate_basis": "",
            "matched_historical_id": "",
            "screening_status": "",
            "final_status": "",
        }

    def list_records(
        self,
        stage: str,
        search: str = "",
        limit: int = 5000,
    ) -> list[dict[str, object]]:
        if stage in {"historical", "fulltext", "fulltext_obtained"}:
            return self._list_fulltext_records(stage, search, limit)

        clauses: list[str] = []
        params: list[object] = []
        order = "COALESCE(screening_order, 999999), title"
        if stage == "archived":
            clauses.append("archived = 1")
            order = "archived_at DESC, title"
        else:
            clauses.append("archived = 0")
        if stage == "possible_duplicates":
            clauses.append("duplicate_status = 'POSSIBLE_DUPLICATE' AND duplicate_resolution = ''")
            order = "title"
        elif stage == "screening":
            clauses.append(new_evidence_sql())
            order = "CASE screening_status WHEN 'PENDING' THEN 0 WHEN 'UNCERTAIN' THEN 1 ELSE 2 END, screening_order"
        elif stage == "screening_pending":
            clauses.append(new_evidence_sql() + " AND screening_status IN ('PENDING','SKIPPED')")
        elif stage == "final_review":
            clauses.append(new_evidence_sql() + " AND fulltext_status = 'OBTAINED' AND screening_status IN ('INCLUDE','UNCERTAIN')")
            order = "CASE WHEN final_status = '' THEN 0 ELSE 1 END, title"
        elif stage == "final_pending":
            clauses.append(new_evidence_sql() + " AND fulltext_status = 'OBTAINED' AND final_status = '' AND screening_status IN ('INCLUDE','UNCERTAIN')")
        elif stage == "already_screened":
            clauses.append("duplicate_status = 'ALREADY_SCREENED'")
            order = "title"
        elif stage not in {"all", "archived"}:
            raise ValueError(f"Unknown stage: {stage}")
        if search.strip():
            query = f"%{search.strip()}%"
            clauses.append("(title LIKE ? OR authors LIKE ? OR journal LIKE ? OR doi LIKE ? OR pmid LIKE ?)")
            params.extend([query] * 5)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(limit)
        with self.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM records{where} ORDER BY {order} LIMIT ?", params
            ).fetchall()
            enriched = self._attach_screening_batch_metadata(
                connection, [dict(row) for row in rows]
            )
        return [self._resolved_paths(row) for row in enriched]

    def _resolved_paths(self, row: dict) -> dict:
        value = str(row.get("fulltext_path", ""))
        if value and not Path(value).is_absolute():
            row["fulltext_path"] = str(self.folder / value)
        return row

    def _list_fulltext_records(
        self, stage: str, search: str, limit: int
    ) -> list[dict[str, object]]:
        search_sql = ""
        search_params: list[object] = []
        if search.strip():
            query = f"%{search.strip()}%"
            search_sql = " AND (title LIKE ? OR authors LIKE ? OR journal LIKE ? OR doi LIKE ? OR pmid LIKE ?)"
            search_params = [query] * 5
        if stage == "historical":
            new_condition = "0"
            historical_condition = "1"
        elif stage == "fulltext_obtained":
            new_condition = new_evidence_sql() + " AND fulltext_status = 'OBTAINED'"
            historical_condition = "fulltext_status = 'OBTAINED'"
        else:
            new_condition = new_evidence_sql() + " AND fulltext_status IN ('PENDING','REQUESTED','NOT_FOUND')"
            historical_condition = "fulltext_status IN ('TO_RESCUE','PENDING','REQUESTED','NOT_FOUND')"
        with self.connection() as connection:
            new_rows = []
            if new_condition != "0":
                new_rows = [
                    dict(row)
                    for row in connection.execute(
                        f"SELECT * FROM records WHERE {new_condition}{search_sql}",
                        search_params,
                    ).fetchall()
                ]
            historical_db_rows = [
                dict(row)
                for row in connection.execute(
                    f"SELECT * FROM historical_records WHERE {historical_condition}"
                ).fetchall()
            ]
            corpus_metadata = self._corpus_metadata_by_pmid(
                connection, [row.get("pmid", "") for row in historical_db_rows]
            )
            historical_rows = [
                self._historical_record(row, corpus_metadata.get(str(row.get("pmid", ""))))
                for row in historical_db_rows
            ]
        if search.strip():
            query = search.strip().casefold()
            historical_rows = [
                row for row in historical_rows
                if any(
                    query in str(row.get(field, "") or "").casefold()
                    for field in ("title", "authors", "journal", "doi", "pmid")
                )
            ]
        rows = new_rows + historical_rows
        status_order = {"TO_RESCUE": 0, "PENDING": 1, "REQUESTED": 2, "NOT_FOUND": 3, "OBTAINED": 4}
        rows.sort(
            key=lambda row: (
                status_order.get(str(row.get("fulltext_status", "")), 9),
                -int(row.get("historical_origin", 0)),
                str(row.get("title", "")).casefold(),
            )
        )
        return [self._resolved_paths(row) for row in rows[:limit]]

    def _update_record(self, record_id: str, values: dict[str, object], event: str, detail: str) -> None:
        if not values:
            return
        values = dict(values)
        values["updated_at"] = now_iso()
        assignments = ", ".join(f"{key} = ?" for key in values)
        params = list(values.values()) + [record_id]
        with self.connection() as connection:
            table = "records"
            exists = connection.execute(
                "SELECT 1 FROM records WHERE record_id = ?", (record_id,)
            ).fetchone()
            if not exists:
                historical = connection.execute(
                    "SELECT 1 FROM historical_records WHERE record_id = ?", (record_id,)
                ).fetchone()
                if not historical:
                    raise KeyError(f"Record not found: {record_id}")
                allowed = {
                    "fulltext_status", "fulltext_path", "fulltext_source",
                    "fulltext_notes", "fulltext_date", "updated_at",
                }
                allowed.update(TRACKING_FIELDS)
                if not set(values).issubset(allowed):
                    raise ValueError(
                        'Read-only history; only update '
                        'retrieval.'
                    )
                table = "historical_records"
            before = dict(connection.execute(f"SELECT * FROM {table} WHERE record_id=?", (record_id,)).fetchone())
            cursor = connection.execute(
                f"UPDATE {table} SET {assignments} WHERE record_id = ?", params
            )
            if cursor.rowcount != 1:
                raise KeyError(f"Record not found: {record_id}")
            connection.execute(
                "INSERT INTO activity(event_type, record_id, detail, created_at) VALUES(?, ?, ?, ?)",
                (event, record_id, json.dumps({"decision": detail, "before": {key: before.get(key) for key in values}, "after": values}, ensure_ascii=False), now_iso()),
            )
            self._selection_event(connection, event, before, values)
        self.sync_working_csv()

    def duplicate_candidates(self, record_id: str) -> list[dict[str, object]]:
        """Resolve the stored candidate identifiers, never silently guess a match."""
        record = self.get_record(record_id)
        if not record:
            return []
        identifiers = [s.strip() for s in str(record.get("matched_historical_id", "")).split("|") if s.strip()]
        found = self.corpus_candidates(identifiers)
        with self.connection() as connection:
            for identity in identifiers:
                for table in ("historical_records", "records"):
                    rows = connection.execute(f"SELECT * FROM {table} WHERE record_id=? OR pmid=? OR lower(doi)=lower(?)", (identity, identity, identity)).fetchall()
                    for row in rows:
                        value = dict(row)
                        if value["record_id"] == record_id:
                            continue
                        if table == "historical_records":
                            corpus_metadata = self._corpus_metadata_by_pmid(
                                connection, [value.get("pmid", "")]
                            )
                            value = self._historical_record(
                                value, corpus_metadata.get(str(value.get("pmid", "")))
                            )
                        found[value["record_id"]] = self._resolved_paths(value)
        return sorted(found.values(), key=lambda value: (-int(value.get("historical_origin", 0)), str(value.get("title", ""))))

    def save_review_note(self, record_id: str, stage: str, note: str) -> None:
        record = self.get_record(record_id)
        if not record or record.get("historical_origin") or record.get("archived"):
            raise ValueError("New notes require an active new record.")
        field = {"screening": "screening_comment", "final": "final_comment"}.get(stage)
        if not field:
            raise ValueError('Invalid stage')
        self._update_record(record_id, {field: note.strip()}, "REVIEW_NOTE", stage)

    def resolve_duplicate(self, record_id: str, resolution: str, comment: str = "", matched_id: str = "") -> None:
        if resolution not in {"EXISTING", "TREAT_AS_NEW"}:
            raise ValueError('Invalid duplicate resolution')
        record = self.get_record(record_id)
        if not record or record.get("historical_origin") or record.get("archived") or record.get("duplicate_status") != "POSSIBLE_DUPLICATE":
            raise ValueError("Only pending matches for new records can be resolved.")
        candidates = self.duplicate_candidates(record_id)
        if resolution == "EXISTING":
            if not matched_id and len(candidates) == 1:
                matched_id = str(candidates[0]["record_id"])
            if not matched_id or matched_id not in {r["record_id"] for r in candidates}:
                raise ValueError('Select the exact candidate.')
            seen = {record_id}
            parent = self.get_record(matched_id)
            while parent:
                if parent["record_id"] in seen:
                    raise ValueError('Circular duplicate link.')
                seen.add(parent["record_id"])
                parent = self.get_record(str(parent["duplicate_of_id"])) if parent.get("duplicate_of_id") else None
        values: dict[str, object] = {
            "duplicate_resolution": resolution,
            "duplicate_comment": comment.strip(),
            "duplicate_of_id": matched_id if resolution == "EXISTING" else "",
        }
        if resolution == "EXISTING":
            target = self.get_record(matched_id)
            values.update(duplicate_status="ALREADY_SCREENED", screening_status="")
            if target and target.get("library_kind") == "HISTORICAL_SCREENING_CORPUS":
                values.update(historical_status="ALREADY_SCREENED", corpus_match_ids=matched_id,
                              corpus_match_basis="HUMAN_CONFIRMED",
                              original_mirips_evidence=target.get("original_mirips_evidence", "UNCONFIRMED"),
                              original_evidence_ids=target.get("original_evidence_ids", ""))
            elif target and target.get("library_kind") == "ORIGINAL_MIRIPS_EVIDENCE" and self.get_meta("screening_corpus_config"):
                from screening.deduplication import build_historical_index
                corpus, _ = self.verified_corpus()
                membership, _, _, _ = self._memberships(self._bibliographic(target),
                    build_historical_index(corpus), build_historical_index(self._evidence_records()))
                values.update(membership)
            elif target:
                values.update({key: target.get(key, "") for key in (*CORPUS_FIELDS, "historical_status")})
        else:
            with self.connection() as connection:
                maximum = connection.execute(
                    "SELECT COALESCE(MAX(CAST(NULLIF(screening_order, '') AS INTEGER)), 0) AS n "
                    "FROM records"
                ).fetchone()["n"]
            values.update(
                duplicate_status="NEW_RECORD",
                historical_status="HUMAN_CONFIRMED_DISTINCT",
                screening_status="PENDING",
                screening_order=int(maximum) + 1,
            )
        self._update_record(record_id, values, "DUPLICATE_RESOLVED", resolution)

    def archive_new_record(self, record_id: str, reason: str = "") -> None:
        record = self.get_record(record_id)
        if not record or int(record.get("historical_origin", 0)):
            raise ValueError("Only new records can be archived")
        self._update_record(
            record_id,
            {
                "archived": 1,
                "archived_at": now_iso(),
                "archived_reason": reason.strip(),
            },
            "NEW_RECORD_ARCHIVED",
            reason.strip(),
        )

    def restore_new_record(self, record_id: str) -> None:
        record = self.get_record(record_id)
        if not record or int(record.get("historical_origin", 0)):
            raise ValueError("Only new records can be restored")
        self._update_record(
            record_id,
            {"archived": 0, "archived_at": "", "archived_reason": ""},
            "NEW_RECORD_RESTORED",
            'Restored',
        )

    def save_screening_decision(
        self,
        record_id: str,
        status: str,
        reviewer: str,
        reason: str = "",
        comment: str = "",
    ) -> None:
        if self.get_meta("screening_corpus_config"):
            self.verified_corpus()
        if status not in {"INCLUDE", "EXCLUDE", "UNCERTAIN", "SKIPPED"}:
            raise ValueError('Invalid screening decision')
        record = self.get_record(record_id)
        if record and record.get("historical_origin"):
            raise ValueError('Historical index is read-only')
        if not is_new_evidence_eligible(record):
            raise ValueError('Resolve identity first.')
        if status == 'EXCLUDE':
            self.validate_exclusion('screening', reason, comment, record)
        values: dict[str, object] = {
            "screening_status": status,
            "exclusion_reason": reason.strip() if status == "EXCLUDE" else "",
            "screening_comment": comment.strip(),
            "screening_reviewer": reviewer.strip(),
            "screening_date": now_iso(),
        }
        if status in {"INCLUDE", "UNCERTAIN"}:
            values["fulltext_status"] = record["fulltext_status"] if record["fulltext_status"] != "NOT_TRACKED" else ("OBTAINED" if record.get("fulltext_path") else "PENDING")
        elif status == 'EXCLUDE':
            values["fulltext_status"] = "NOT_TRACKED"
        if status != record.get("screening_status"):
            values.update(final_status="", final_exclusion_reason="", final_comment="", final_date="", final_reviewer="")
        self._update_record(record_id, values, "SCREENING_DECISION", status)

    def add_historical_to_rescue(self, record_id: str, note: str = "") -> None:
        record = self.get_record(record_id)
        if not record or not int(record["historical_origin"]):
            raise ValueError('Historical record required')
        self._update_record(
            record_id,
            {
                "fulltext_status": "TO_RESCUE",
                "fulltext_notes": note.strip(),
                "fulltext_date": now_iso(),
            },
            "HISTORICAL_RESCUE_ADDED",
            note.strip(),
        )

    def update_fulltext(
        self,
        record_id: str,
        status: str,
        path: str = "",
        source: str = "",
        notes: str = "",
    ) -> None:
        allowed = {"TO_RESCUE", "PENDING", "REQUESTED", "NOT_FOUND", "OBTAINED"}
        if status not in allowed:
            raise ValueError('Invalid retrieval state')
        if status == "OBTAINED" and not (path.strip() or source.strip()):
            raise ValueError('Provide file or source')
        if path.strip():
            file_path = Path(path).expanduser()
            if not file_path.is_file():
                raise ValueError('File missing; attach again.')
            try:
                path = str(file_path.resolve().relative_to(self.folder))
            except ValueError:
                path = str(file_path.resolve())
        record = self.get_record(record_id)
        # A late network response may arrive after the reviewer excluded an item.
        if record and not record.get("historical_origin") and record.get("screening_status") == "EXCLUDE":
            status = "NOT_TRACKED"
        self._update_record(
            record_id,
            {
                "fulltext_status": status,
                "fulltext_path": path.strip(),
                "fulltext_source": source.strip(),
                "fulltext_notes": notes.strip(),
                "fulltext_date": now_iso(),
            },
            "FULLTEXT_STATUS",
            status,
        )

    def save_final_decision(
        self,
        record_id: str,
        status: str,
        reviewer: str,
        reason: str = "",
        comment: str = "",
    ) -> None:
        if status not in {"INCLUDE", "EXCLUDE", "UNCERTAIN"}:
            raise ValueError('Invalid final decision')
        record = self.get_record(record_id)
        if (not is_new_evidence_eligible(record) or record.get("fulltext_status") != "OBTAINED" or
            record.get("screening_status") not in {"INCLUDE", "UNCERTAIN"}):
            raise ValueError('New report with full text required.')
        if status == 'EXCLUDE':
            self.validate_exclusion('fulltext', reason, comment, record)
        self._update_record(
            record_id,
            {
                "final_status": status,
                "final_exclusion_reason": reason.strip() if status == "EXCLUDE" else "",
                "final_comment": comment.strip(),
                "final_reviewer": reviewer.strip(),
                "final_date": now_iso(),
                "fulltext_assessed_at": now_iso(),
            },
            "FINAL_DECISION",
            status,
        )

    def dashboard_stats(self) -> dict[str, int]:
        queries = {
            "raw_new": "SELECT COALESCE(SUM(records_retrieved), 0) FROM imports WHERE source_database != 'HISTORICAL'",
            "already": "SELECT COUNT(*) FROM records WHERE archived = 0 AND (duplicate_status = 'ALREADY_SCREENED' OR historical_status = 'ALREADY_SCREENED')",
            "possible": "SELECT COUNT(*) FROM records WHERE archived = 0 AND duplicate_status = 'POSSIBLE_DUPLICATE' AND duplicate_resolution = ''",
            "new": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql(),
            "archived": "SELECT COUNT(*) FROM records WHERE archived = 1",
            "screen_pending": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND screening_status IN ('PENDING','SKIPPED')",
            "screen_include": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND screening_status = 'INCLUDE'",
            "screen_exclude": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND screening_status = 'EXCLUDE'",
            "screen_uncertain": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND screening_status = 'UNCERTAIN'",
            "fulltext_pending": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND fulltext_status IN ('PENDING','REQUESTED','NOT_FOUND')",
            "fulltext_obtained": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND fulltext_status = 'OBTAINED'",
            "new_fulltext_obtained": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND fulltext_status = 'OBTAINED'",
            "final_pending": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND fulltext_status = 'OBTAINED' AND final_status = ''",
            "final_include": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND final_status = 'INCLUDE'",
            "final_exclude": "SELECT COUNT(*) FROM records WHERE " + new_evidence_sql() + " AND final_status = 'EXCLUDE'",
        }
        with self.connection() as connection:
            stats = {
                key: int(connection.execute(sql).fetchone()[0])
                for key, sql in queries.items()
            }
            stats["historical"] = int(
                connection.execute("SELECT COUNT(*) FROM historical_records").fetchone()[0]
            )
            stats["fulltext_pending"] += int(
                connection.execute(
                    "SELECT COUNT(*) FROM historical_records WHERE "
                    "fulltext_status IN ('TO_RESCUE','PENDING','REQUESTED','NOT_FOUND')"
                ).fetchone()[0]
            )
            stats["fulltext_obtained"] += int(
                connection.execute(
                    "SELECT COUNT(*) FROM historical_records WHERE fulltext_status = 'OBTAINED'"
                ).fetchone()[0]
            )
        return stats

    def progress_for(self, stage: str) -> tuple[int, int]:
        stats = self.dashboard_stats()
        if stage == "duplicates":
            unresolved = stats["possible"]
            with self.connection() as connection:
                total = connection.execute(
                    "SELECT COUNT(*) FROM records WHERE archived = 0 AND duplicate_basis != '' AND "
                    "(duplicate_status = 'POSSIBLE_DUPLICATE' OR duplicate_resolution != '')"
                ).fetchone()[0]
            return int(total) - unresolved, int(total)
        if stage == "screening":
            return stats["new"] - stats["screen_pending"], stats["new"]
        if stage == "final":
            return (
                stats["new_fulltext_obtained"] - stats["final_pending"],
                stats["new_fulltext_obtained"],
            )
        return 0, 0

    def sync_working_csv(self) -> Path:
        """Atomically refresh the user-facing CSV for new records only."""

        destination = self.folder / "exports" / "estado_actual_screening.csv"
        with self._csv_lock:
            return self._sync_working_csv(destination)

    def _sync_working_csv(self, destination: Path) -> Path:
        temporary = destination.with_suffix(".csv.tmp")
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM records ORDER BY archived, COALESCE(screening_order, 999999), title"
            ).fetchall()
            fieldnames = [row["name"] for row in connection.execute("PRAGMA table_info(records)")]
        with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(dict(row))
        try:
            temporary.replace(destination)
            self.csv_warning = ""
        except PermissionError:
            self.csv_warning = 'Saved; close CSV in Excel.'
        return destination

    def backup(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        destination = self.folder / "backups" / f"mirips_review_{stamp}.zip"
        snapshot = self.folder / "backups" / f"mirips_review_{stamp}.db"
        with self.connection() as source:
            target = sqlite3.connect(snapshot)
            try:
                source.backup(target)
            finally:
                target.close()
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            # Old releases stored external document paths. Rebase only the backup
            # snapshot so it remains usable on another computer.
            import hashlib
            with closing(sqlite3.connect(snapshot)) as snapshot_db, snapshot_db:
                for table in ("records", "historical_records"):
                    for record_id, value in snapshot_db.execute(f"SELECT record_id,fulltext_path FROM {table} WHERE fulltext_path != ''").fetchall():
                        path = Path(value)
                        if not path.is_absolute():
                            continue
                        if not path.is_file():
                            archive.writestr(f"faltantes/{table}_{record_id}.txt", f"Document missing: {value}")
                            continue
                        relative = Path("fulltexts") / "legacy" / hashlib.sha256(value.encode()).hexdigest()[:20] / path.name
                        archive.write(path, str(relative))
                        for derivative in ("extraction.json", "texto_extraido.txt"):
                            extra = path.parent / derivative
                            if extra.is_file():
                                archive.write(extra, str(relative.parent / derivative))
                        snapshot_db.execute(f"UPDATE {table} SET fulltext_path=? WHERE record_id=?", (str(relative), record_id))
            archive.write(snapshot, "mirips_review.db")
            for directory in ("fulltexts", "api_downloads", "imports", "exports", "analyses"):
                folder = self.folder / directory
                if folder.is_dir():
                    for path in folder.rglob("*"):
                        if path.is_file():
                            archive.write(path, str(path.relative_to(self.folder)))
            archive.writestr("RESTAURAR.txt", "Extract into a new folder, start MIRIPS v2, then choose Open existing project.\nAPI credentials are not included.\n")
        self.log("PROJECT_BACKUP", destination.name)
        return destination

    def export_all(self, destination: Path) -> list[Path]:
        from .legacy_storage import export_legacy_data
        if self.get_meta("screening_corpus_config"):
            from .historical_corpus import outside_repository
            outside_repository(destination / "export")
            self.verified_corpus()
        destination = destination.expanduser().resolve() / ("revision_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
        destination.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []
        exports = {
            "historical_index_read_only.csv": (
                "SELECT record_id,title,authors,year,journal,doi,pmid,publication_types,url,"
                "historical_status,rescue_suggested,fulltext_status,fulltext_source,fulltext_notes "
                "FROM historical_records ORDER BY title",
                None,
            ),
            "new_records.csv": ("SELECT * FROM records ORDER BY title", None),
            "duplicates_and_resolutions.csv": (
                "SELECT record_id,title,doi,pmid,source_databases,historical_status,original_mirips_evidence,original_evidence_ids,corpus_match_ids,corpus_match_basis,duplicate_status,matched_historical_id,duplicate_basis,duplicate_resolution,duplicate_comment,duplicate_of_id FROM records WHERE duplicate_basis != '' ORDER BY title",
                None,
            ),
            "title_abstract_decisions.csv": (
                "SELECT record_id,title,doi,pmid,source_databases,screening_status,exclusion_reason,screening_comment,screening_reviewer,screening_date FROM records WHERE screening_status != '' ORDER BY screening_order",
                None,
            ),
            "full_text_tracking.csv": (
                "SELECT record_id,title,doi,pmid,0 AS historical_origin,fulltext_status,fulltext_path,fulltext_source,fulltext_notes,fulltext_date "
                "FROM records WHERE fulltext_status != 'NOT_TRACKED' UNION ALL "
                "SELECT record_id,title,doi,pmid,1 AS historical_origin,fulltext_status,fulltext_path,fulltext_source,fulltext_notes,fulltext_date "
                "FROM historical_records WHERE fulltext_status != 'NOT_TRACKED' ORDER BY title",
                None,
            ),
            "full_text_decisions.csv": (
                "SELECT record_id,title,doi,pmid,0 AS historical_origin,final_status,final_exclusion_reason,final_comment,final_reviewer,final_date FROM records WHERE final_status != '' ORDER BY title",
                None,
            ),
            "newly_included_reports.csv": (
                "SELECT record_id,title,abstract,authors,year,journal,doi,pmid,publication_types,url,source_databases,final_status,final_comment FROM records WHERE "
                + new_evidence_sql() + " AND final_status = 'INCLUDE' ORDER BY title",
                None,
            ),
            "audit_activity.csv": (
                "SELECT activity_id,event_type,record_id,detail,created_at FROM activity ORDER BY activity_id",
                None,
            ),
            "search_provenance.csv": (
                "SELECT * FROM imports ORDER BY import_id",
                None,
            ),
        }
        with self.connection() as connection:
            for filename, (sql, params) in exports.items():
                rows = connection.execute(sql, params or ()).fetchall()
                path = destination / filename
                fieldnames = list(rows[0].keys()) if rows else self._columns_for_query(sql)
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fieldnames)
                    writer.writeheader()
                    for row in rows:
                        writer.writerow(dict(row))
                files.append(path)
        if self.get_meta("screening_corpus_config"):
            self.export_corpus_audit(destination)
            files.extend([destination / "screening_corpus_audit.json", destination / "historical_screening_corpus_index.csv"])
        summary = {
            "screening_corpus": json.loads(self.get_meta("screening_corpus_config", "{}")),
            "project_name": self.name,
            "exported_at": now_iso(),
            "frozen_historical_policy": "PROJECT_SCOPED_NO_LEGACY_CORPUS" if self.is_generic else "KNOWN_MIRIPS_V1_EVIDENCE_142_READ_ONLY",
            "counts": self.dashboard_stats(),
        }
        summary_path = destination / "prisma_summary.json"
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        files.append(summary_path)
        readme = destination / "README.txt"
        readme.write_text(
            "MIRIPS export\nHistorical decisions are retained.\n"
            "Archived records and duplicate links remain traceable.\n"
            "English file names are primary. Historical file names are identical compatibility copies, not additional records.\n"
            "Project records and decisions only; no biomarker scoring or prioritisation.\n\n"
            "English file name -> historical compatibility name\n"
            + "".join(f"{english} -> {legacy}\n" for english, legacy in LEGACY_EXPORT_FILENAMES.items()),
            encoding="utf-8",
        )
        files.append(readme)
        for english, legacy in LEGACY_EXPORT_FILENAMES.items():
            alias = destination / legacy
            alias.write_bytes((destination / english).read_bytes())
            files.append(alias)
        files.extend(export_legacy_data(self, destination))
        self.log("PROJECT_EXPORTED", str(destination))
        return files

    def _columns_for_query(self, sql: str) -> list[str]:
        """Return headers even when a filtered export has zero rows."""

        with self.connection() as connection:
            cursor = connection.execute(f"SELECT * FROM ({sql}) LIMIT 0")
            return [column[0] for column in cursor.description or []]
