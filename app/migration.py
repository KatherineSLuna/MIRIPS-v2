"""One-time local migration. The v1 database is only opened read-only."""
from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path


def copy_legacy_review(source: Path, destination: Path) -> bool:
    # Windows temporary/profile paths may use short (8.3) aliases. Compare
    # canonical paths so copied documents never keep an accidental v1 link.
    source, destination = source.resolve(), destination.resolve()
    if (destination / "mirips_review.db").exists() or not (source / "mirips_review.db").is_file():
        return False
    if destination.exists():
        raise FileExistsError('Folder exists without valid DB.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.with_name(destination.name + ".migration-" + uuid.uuid4().hex[:8])
    staging.mkdir()
    try:
        uri = (source / "mirips_review.db").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as original, closing(sqlite3.connect(staging / "mirips_review.db")) as copied:
            original.backup(copied)
        for name in ("fulltexts", "api_downloads", "imports", "exports"):
            if (source / name).is_dir():
                shutil.copytree(source / name, staging / name)
        with closing(sqlite3.connect(staging / "mirips_review.db")) as connection, connection:
            for table in ("records", "historical_records"):
                if not connection.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                    continue
                for rid, value in connection.execute(f"SELECT record_id,fulltext_path FROM {table} WHERE fulltext_path!=''").fetchall():
                    path = Path(value)
                    if path.is_absolute() and path.is_relative_to(source):
                        connection.execute(f"UPDATE {table} SET fulltext_path=? WHERE record_id=?", (str(path.relative_to(source)), rid))
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError('Integrity failed; original unchanged.')
        (staging / "migracion_desde_v1.json").write_text(json.dumps({
            "source": str(source), "copied_at": datetime.now().astimezone().isoformat(),
            "policy": "ONE_TIME_COPY_ORIGINAL_UNCHANGED", "credentials_copied": False,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        staging.rename(destination)
        return True
    except Exception:
        # Preserve partial copies for diagnosis; never remove the original or retry
        # over an existing review. A future attempt uses a different staging path.
        raise
