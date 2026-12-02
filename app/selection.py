"""Human selection policies and append-only, stage-specific decision provenance.

No existing decision or original reason is translated during schema setup.
"""
from __future__ import annotations
import json
import re
from datetime import datetime

STAGES = ('screening', 'fulltext')
GENERIC_REASONS = {
    'POPULATION': 'Population does not meet criteria',
    'INDEX_TEST': 'Intervention, exposure or index test does not meet criteria',
    'COMPARATOR': 'Comparator does not meet criteria',
    'OUTCOME': 'Outcome does not meet criteria',
    'STUDY_DESIGN': 'Design does not meet criteria',
    'DOCUMENT_TYPE': 'Ineligible document type',
    'INSUFFICIENT_INFORMATION': 'Insufficient information',
    'OTHER': 'Other (justify)',
}
# Recovered verbatim from the original blind_validation.py EXCLUSION_REASONS.
# The numeric IDs are NOT mapped to the later v2 descriptive IDs.
ORIGINAL_REASONS = {
    '1': 'Evalúa pronóstico, supervivencia, recurrencia o progresión, no diagnóstico.',
    '2': 'Evalúa respuesta terapéutica o seguimiento posterior al tratamiento, no diagnóstico.',
    '3': 'El miRNA aparece únicamente como mecanismo molecular y no se evalúa directamente como biomarcador.',
    '4': 'El biomarcador principal es otro tipo de molécula, no un miRNA.',
    '5': 'No es un estudio primario elegible: revisión, editorial, protocolo u otro tipo no primario.',
    '6': 'No presenta una cohorte clínica humana pertinente o es principalmente experimental.',
    '7': 'No utiliza una muestra compatible con biopsia líquida para el objetivo de MIRIPS.',
    '8': 'No estudia cáncer gástrico de forma pertinente.',
    '9': 'No evalúa miRNAs de forma pertinente.',
}
V2_REASONS = (
    'NON_ORIGINAL', 'REVIEW_METAANALYSIS', 'CONFERENCE_ABSTRACT_ONLY', 'NON_HUMAN',
    'NON_GASTRIC_CANCER', 'NON_MIRNA', 'NON_BLOOD_MATRIX', 'TISSUE_ONLY',
    'NON_DIAGNOSTIC_ENDPOINT', 'PROGNOSIS_ONLY', 'THERAPY_RESPONSE_ONLY',
    'TREATMENT_RESISTANCE_ONLY', 'PRECLINICAL_ONLY', 'INSUFFICIENT_INFORMATION', 'OTHER',
)
TRACKING_FIELDS = (
    'retrieval_sought_at', 'retrieval_closed_at', 'retrieval_closed_by',
    'retrieval_closure_note', 'fulltext_assessed_at',
)

def stamp():
    return datetime.now().astimezone().isoformat(timespec='microseconds')

class SelectionProject:
    def _initialize_selection(self, db):
        db.executescript('''
        CREATE TABLE IF NOT EXISTS reason_catalog (
            stage TEXT NOT NULL, reason_id TEXT NOT NULL, label TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1, origin TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY(stage, reason_id));
        CREATE TABLE IF NOT EXISTS selection_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL,
            event_type TEXT NOT NULL, stage TEXT NOT NULL, created_at TEXT NOT NULL,
            reviewer TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL,
            reason_snapshot_json TEXT NOT NULL DEFAULT '{}');
        CREATE TRIGGER IF NOT EXISTS selection_events_no_update
        BEFORE UPDATE ON selection_events BEGIN
            SELECT RAISE(ABORT, 'Selection history is append-only'); END;
        CREATE TRIGGER IF NOT EXISTS selection_events_no_delete
        BEFORE DELETE ON selection_events BEGIN
            SELECT RAISE(ABORT, 'Selection history is append-only'); END;
        ''')
        for table in ('records', 'historical_records'):
            columns = {r['name'] for r in db.execute('PRAGMA table_info('+table+')')}
            for name in TRACKING_FIELDS:
                if name not in columns:
                    db.execute('ALTER TABLE '+table+' ADD COLUMN '+name+" TEXT NOT NULL DEFAULT ''")
        if not db.execute('SELECT 1 FROM reason_catalog LIMIT 1').fetchone():
            profile = db.execute("SELECT value FROM meta WHERE key='project_profile'").fetchone()
            generic = profile is not None and profile[0] == 'GENERIC'
            for stage in STAGES:
                reasons = GENERIC_REASONS if generic or stage == 'fulltext' else {
                    **{k: k for k in V2_REASONS}, **ORIGINAL_REASONS,
                }
                for rid, label in reasons.items():
                    origin = 'GENERIC_TEMPLATE' if generic or stage == 'fulltext' else ('ORIGINAL_V1_VERBATIM' if rid in ORIGINAL_REASONS else 'EXISTING_V2_ID')
                    db.execute('INSERT INTO reason_catalog VALUES(?,?,?,?,?,?)', (stage, rid, label, 1, origin, stamp()))

    @property
    def is_generic(self):
        return self.get_meta('project_profile', 'MIRIPS_LEGACY') == 'GENERIC'

    def reason_options(self, stage):
        if stage not in STAGES:
            raise ValueError('Invalid stage')
        with self.connection() as db:
            return [dict(r) for r in db.execute('SELECT * FROM reason_catalog WHERE stage=? AND active=1 ORDER BY reason_id', (stage,))]

    def save_reason(self, stage, reason_id, label, active=True):
        if stage not in STAGES or not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', reason_id or '') or not label.strip():
            raise ValueError('Provide stage, ID and definition.')
        with self.connection() as db:
            old = db.execute('SELECT * FROM reason_catalog WHERE stage=? AND reason_id=?', (stage, reason_id)).fetchone()
            if old and old['label'] != label.strip():
                raise ValueError('An existing ID cannot change meaning. Create a new ID and deactivate the previous one.')
            if reason_id == 'OTHER' and not active:
                raise ValueError('Other must remain available.')
            db.execute('INSERT INTO reason_catalog VALUES(?,?,?,?,?,?) ON CONFLICT(stage,reason_id) DO UPDATE SET active=excluded.active', (stage, reason_id, label.strip(), int(active), 'PROJECT_CUSTOM', stamp()))
            db.execute('INSERT INTO activity(event_type,detail,created_at) VALUES(?,?,?)', ('REASON_CATALOG_CHANGED', json.dumps({'stage':stage,'reason_id':reason_id,'label':label.strip(),'active':bool(active)},ensure_ascii=False), stamp()))

    def validate_exclusion(self, stage, reason, comment, record=None):
        reason = reason.strip()
        if not reason:
            raise ValueError('Select an explicit reason.')
        known = {r['reason_id'] for r in self.reason_options(stage)}
        field = 'exclusion_reason' if stage == 'screening' else 'final_exclusion_reason'
        if reason not in known and not (record and reason == record.get(field)):
            raise ValueError('Reason not in catalogue.')
        if reason == 'OTHER' and not comment.strip():
            raise ValueError('Other needs justification.')

    def _selection_event(self, db, event_type, before, values):
        stage = {'SCREENING_DECISION':'screening','FINAL_DECISION':'fulltext','FULLTEXT_STATUS':'retrieval','FULLTEXT_ATTEMPT_STARTED':'retrieval','RETRIEVAL_CLOSURE':'retrieval'}.get(event_type)
        if not stage:
            return
        after = {**before, **values}
        reason = after.get('exclusion_reason' if stage == 'screening' else 'final_exclusion_reason', '')
        snapshot = {}
        if stage in STAGES and reason:
            row = db.execute('SELECT * FROM reason_catalog WHERE stage=? AND reason_id=?', (stage,reason)).fetchone()
            snapshot = dict(row) if row else {'reason_id':reason,'label':reason,'origin':'HISTORICAL_UNMAPPED'}
        reviewer = after.get('screening_reviewer' if stage == 'screening' else 'final_reviewer', '') or after.get('retrieval_closed_by','')
        db.execute('INSERT INTO selection_events(record_id,event_type,stage,created_at,reviewer,before_json,after_json,reason_snapshot_json) VALUES(?,?,?,?,?,?,?,?)', (before['record_id'],event_type,stage,stamp(),reviewer,json.dumps(before,ensure_ascii=False),json.dumps(after,ensure_ascii=False),json.dumps(snapshot,ensure_ascii=False)))

    def begin_fulltext_attempt(self, record_id, note='Open-source attempt'):
        record = self.get_record(record_id)
        if not record or record.get('screening_status') == 'EXCLUDE':
            raise ValueError('Excluded record cannot be retrieved.')
        self._update_record(record_id, {'retrieval_sought_at':record.get('retrieval_sought_at') or stamp()}, 'FULLTEXT_ATTEMPT_STARTED', note+'; recorded now, not recovery.')

    def close_retrieval(self, record_id, reviewer, note):
        record = self.get_record(record_id)
        if not record or record.get('fulltext_status') != 'NOT_FOUND' or not record.get('retrieval_sought_at'):
            raise ValueError('Closure needs documented attempt.')
        if not reviewer.strip() or not note.strip():
            raise ValueError('Closure requires a reviewer and the scope of documented attempts.')
        self._update_record(record_id, {'retrieval_closed_at':stamp(),'retrieval_closed_by':reviewer.strip(),'retrieval_closure_note':note.strip()}, 'RETRIEVAL_CLOSURE', 'Closure, not scientific exclusion.')

    def selection_history(self, record_id=None):
        with self.connection() as db:
            sql = 'SELECT * FROM selection_events'
            params = ()
            if record_id:
                sql += ' WHERE record_id=?';params=(record_id,)
            return [dict(r) for r in db.execute(sql+' ORDER BY event_id',params)]

    def set_eligibility_criteria(self, text):
        self.set_meta('eligibility_criteria', text.strip())
        self.log('PROJECT_CRITERIA_CHANGED', 'Criterios configurados por el investigador; decisiones anteriores no modificadas.')

