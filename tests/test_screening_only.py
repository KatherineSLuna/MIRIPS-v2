"""Topic-neutral workflows and opaque preservation of pre-existing project data."""
import hashlib,json,sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from app.project import ReviewProject
from app.importer import SourceSpec
from app import fulltext
from app.api_clients import default_queries
from app.project_io import restore_review

ROOT=Path(__file__).resolve().parents[1]

class ScreeningOnlyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.project=ReviewProject.create(self.root/'review','Education review','Synthetic reviewer')
    def tearDown(self):self.temp.cleanup()

    def import_records(self):
        source=self.root/'sources.csv'
        source.write_text('Title,Authors,Publication Year,Abstract\nFictional learning evaluation across primary schools,Example A,2026,Fictional education record only\nInvented teacher retention policy comparison,Example B,2025,Fictional education record only\n')
        self.project.append_search_batch(*self.project.prepare_corpus_sources([SourceSpec('Other',source)]))
        return self.project.list_records('screening')

    def test_no_topic_specific_or_scoring_modules_are_shipped(self):
        for name in ('evidence.py','evidence_ui.py','results.py','results_ui.py','analysis_pipeline.py','global_staging.py','identity_reconciliation.py','review_queues.py'):
            self.assertFalse((ROOT/'app'/name).exists(),name)
        for name in ('mirips_core','extended_core'):
            self.assertEqual([],list((ROOT/'app'/name).glob('*.py')))
        self.assertTrue(all(not value for value in default_queries().values()))

    def test_full_workflow_for_a_nonmedical_topic_and_custom_criteria(self):
        p=self.project
        criteria='Include education policy comparisons; exclude reports without the selected learning outcome.'
        p.set_eligibility_criteria(criteria)
        p.save_reason('screening','EDUCATION_OUTCOME','Selected learning outcome is not assessed')
        records=self.import_records();self.assertEqual(2,len(records))
        p.save_screening_decision(records[0]['record_id'],'EXCLUDE','Synthetic reviewer','EDUCATION_OUTCOME')
        rid=records[1]['record_id'];p.save_screening_decision(rid,'INCLUDE','Synthetic reviewer')
        source=self.root/'fictional_report.txt';source.write_text('Fictional education comparison for testing. No real publication or clinical data.')
        result=fulltext.attach_document(p.folder,rid,source)
        p.update_fulltext(rid,result.status,result.path,result.source)
        p.save_final_decision(rid,'INCLUDE','Synthetic reviewer')
        self.assertEqual(criteria,p.get_meta('eligibility_criteria'))
        self.assertEqual(1,p.dashboard_stats()['final_include'])
        exports=p.export_all(self.root/'exports')
        self.assertTrue(any(path.name=='decisiones_texto_completo.csv' for path in exports))
        self.assertFalse(any('MIRIPS_' in path.name or 'scoring' in path.name or 'calculo' in path.name for path in exports))
        with p.connection() as db:
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence'").fetchone())
        self.assertNotIn('mirna_mentions',result.document)
        self.assertNotIn('snippets',result.document)

    def seed_existing_legacy_data(self):
        p=self.project;rid=self.import_records()[0]['record_id']
        payload=json.dumps({'MIRIPS_TOTAL':'45.5','canonical_miRNA':'SAVED_LITERAL','unknown':{'keep':'NR'}},ensure_ascii=False)
        with p.connection() as db:
            db.execute('CREATE TABLE evidence(evidence_id TEXT PRIMARY KEY,record_id TEXT,data_json TEXT,status TEXT)')
            db.execute('INSERT INTO evidence VALUES(?,?,?,?)',('OLD1',rid,payload,'CONFIRMED'))
            db.execute('CREATE TABLE evidence_history(revision_id INTEGER PRIMARY KEY,snapshot_json TEXT)')
            db.execute('INSERT INTO evidence_history VALUES(?,?)',(1,payload))
        p.set_meta('extraction_complete:'+rid,'original literal metadata')
        old=p.folder/'analyses/old_result.csv';old.parent.mkdir();old.write_text('already existing private result; keep unchanged\n')
        return payload,old

    def test_legacy_rows_and_saved_outputs_survive_open_export_and_backup(self):
        payload,old=self.seed_existing_legacy_data()
        before=hashlib.sha256(old.read_bytes()).hexdigest()
        reopened=ReviewProject(self.project.folder)
        with reopened.connection() as db:
            self.assertEqual(payload,db.execute('SELECT data_json FROM evidence').fetchone()[0])
            self.assertEqual(payload,db.execute('SELECT snapshot_json FROM evidence_history').fetchone()[0])
        files=reopened.export_all(self.root/'exports')
        saved=json.loads(next(p for p in files if p.name=='legacy_project_data.json').read_text())
        self.assertEqual(payload,saved['tables']['evidence'][0]['data_json'])
        self.assertEqual(before,hashlib.sha256(old.read_bytes()).hexdigest())
        restored=restore_review(reopened.backup(),self.root/'restored')
        with restored.connection() as db:
            self.assertEqual(payload,db.execute('SELECT data_json FROM evidence').fetchone()[0])
        self.assertEqual(before,hashlib.sha256((restored.folder/'analyses/old_result.csv').read_bytes()).hexdigest())

    def test_regenerating_text_does_not_erase_unknown_legacy_metadata(self):
        source=self.root/'sample.txt';source.write_text('Fictional report text retained for compatibility testing.')
        first=fulltext.attach_document(self.project.folder,'TEST',source)
        path=Path(first.path).parent/'extraction.json'
        content=json.loads(path.read_text());content['legacy_user_field']={'keep':'exact literal'}
        path.write_text(json.dumps(content))
        second=fulltext.attach_document(self.project.folder,'TEST',source)
        self.assertEqual({'keep':'exact literal'},second.document['legacy_user_field'])

    def test_windows_package_does_not_require_research_inputs(self):
        spec=(ROOT/'MIRIPS v2.spec').read_text()
        for token in ('scoring_v1','GOLDEN_OUTPUTS','analysis_v1','.csv','MIRIPS_SCORE'):
            self.assertNotIn(token,spec)
