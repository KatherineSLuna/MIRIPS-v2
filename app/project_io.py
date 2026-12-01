"""Restore a portable review into a new folder, never into an existing review."""
from __future__ import annotations
import json
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath


def restore_review(archive_path, destination):
    destination = Path(destination).expanduser().absolute()
    if destination.exists():
        raise FileExistsError('Choose a new folder.')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent,prefix='.mirips-restore-') as temp:
        folder = Path(temp)
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            if len(members) > 20000 or sum(m.file_size for m in members) > 2_000_000_000:
                raise ValueError('Archive exceeds limits.')
            names = set()
            for m in members:
                p = PurePosixPath(m.filename)
                if (p.is_absolute() or '..' in p.parts or '\\' in m.filename or ':' in m.filename
                    or stat.S_ISLNK(m.external_attr >> 16) or m.filename in names):
                    raise ValueError('The backup contains unsafe or repeated paths.')
                names.add(m.filename)
                if m.is_dir():
                    (folder/m.filename).mkdir(parents=True,exist_ok=True)
                else:
                    target = folder/m.filename
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with archive.open(m) as src, target.open('wb') as dst:
                        shutil.copyfileobj(src,dst)
        db_path = folder/'mirips_review.db'
        if not db_path.is_file():
            raise ValueError('Missing database.')
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute('PRAGMA trusted_schema=OFF')
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('The backup database failed its integrity check.')
            # Disable executable schema objects from untrusted archives; our
            # own schema is rebuilt when the restored review is opened.
            objects = db.execute("SELECT name,type,sql FROM sqlite_master WHERE type IN ('trigger','view')").fetchall()
            def normalized(sql): return ' '.join(sql.replace('IF NOT EXISTS','').split()).rstrip(';')
            allowed = {f'selection_events_no_{op.lower()}': normalized(f"CREATE TRIGGER selection_events_no_{op.lower()} BEFORE {op} ON selection_events BEGIN SELECT RAISE(ABORT, 'Selection history is append-only'); END") for op in ('UPDATE','DELETE')}
            if any(kind == 'view' or name not in allowed or normalized(sql) != allowed[name] for name,kind,sql in objects):
                raise ValueError('Unrecognised schema objects.')
            for key in ('screening_corpus_config','original_evidence_config'):
                old = db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
                if old and old[0]:
                    db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('restored_external_reference:'+key,old[0]))
                    db.execute('DELETE FROM meta WHERE key=?',(key,))
            for table in ('records','historical_records'):
                for rid,path in db.execute('SELECT record_id,fulltext_path FROM '+table+" WHERE fulltext_path != ''"):
                    if Path(path).is_absolute() or '..' in Path(path).parts:
                        raise ValueError('External document path rejected.')
        shutil.move(str(folder),str(destination))
    from .project import ReviewProject
    review = ReviewProject(destination)
    review.log('PROJECT_RESTORED','Backup restored; relink external sources.')
    return review
