"""Opaque preservation of existing project data, without domain interpretation."""
from __future__ import annotations
import json
from pathlib import Path

TABLES=('evidence','evidence_history')

def export_legacy_data(project,destination: Path):
    """Never create, validate, update or calculate these historical records."""
    payload={}
    with project.connection() as db:
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in TABLES:
            if table in tables:
                payload[table]=[dict(row) for row in db.execute('SELECT * FROM '+table+' ORDER BY rowid')]
        metadata=[dict(row) for row in db.execute("SELECT key,value FROM meta WHERE key LIKE 'extraction_complete:%' ORDER BY key")]
        if metadata:payload['metadata']=metadata
    if not payload:return []
    path=destination/'legacy_project_data.json'
    path.write_text(json.dumps({'policy':'Opaque historical data; retained without interpretation or recalculation.',
                                'tables':payload},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return [path]
