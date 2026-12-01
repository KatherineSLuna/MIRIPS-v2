"""Read-only integrity/count/hash check. Does not print research records."""
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from contextlib import closing

path = Path(os.environ["APPDATA"]) / "MIRIPS Evidence Review" / "v2_revision_mirna_cancer_gastrico" / "mirips_review.db"
with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
    print("INTEGRITY", db.execute("PRAGMA integrity_check").fetchone()[0])
    for table in ("records", "historical_records", "evidence", "evidence_history"):
        rows = db.execute("SELECT * FROM " + table + " ORDER BY 1").fetchall()
        print(table, len(rows), hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest())
    print("FINAL", db.execute("SELECT final_status,COUNT(*) FROM records WHERE archived=0 GROUP BY final_status").fetchall())
