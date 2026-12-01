"""Synthetic-only coverage for required reasons, stage provenance and project isolation."""
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch
from app.project import ReviewProject
from app.importer import SourceSpec
from app.overview import selection_overview, export_overview
from app.project_io import restore_review
from app.fulltext import retrieve_fulltext

CSV='PMID,Title,Authors,Publication Year,DOI,Abstract\n99009901,Synthetic unrelated review example,Tester A,2026,10.9999/test.alpha,Synthetic data only\n99009902,Synthetic second screening example,Tester B,2026,10.9999/test.beta,Synthetic data only\n'

class SelectionOverviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.p=ReviewProject.create(self.root/'review','Synthetic independent project','Tester')
        src=self.root/'synthetic.csv';src.write_text(CSV)
        self.p.append_search_batch(*self.p.prepare_corpus_sources([SourceSpec('PubMed',src)]))
        self.ids=[r['record_id'] for r in self.p.list_records('screening')]
    def tearDown(self):self.temp.cleanup()
    def report(self,**kwargs):return selection_overview(self.p,**kwargs)
    def test_new_generic_project_has_no_scientific_corpus(self):
        self.assertTrue(self.p.is_generic);self.assertEqual(0,self.p.historical_count())
        self.assertNotIn('NON_GASTRIC_CANCER',{r['reason_id'] for r in self.p.reason_options('screening')})
        self.assertEqual(2,len(self.ids))
    def test_exclusion_requires_explicit_active_reason_and_other_note(self):
        for reason,comment in [('', ''),('UNKNOWN',''),('OTHER','')]:
            with self.assertRaises(ValueError):self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester',reason,comment)
        self.assertEqual('PENDING',self.p.get_record(self.ids[0])['screening_status'])
        self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester','OTHER','Explicit protocol-based explanation')
        self.assertEqual(1,len(self.p.selection_history()))
    def test_fulltext_reason_is_required_in_all_projects(self):
        rid=self.ids[0];self.p.save_screening_decision(rid,'INCLUDE','Tester')
        self.p.update_fulltext(rid,'OBTAINED',source='Synthetic source explicitly attached')
        with self.assertRaises(ValueError):self.p.save_final_decision(rid,'EXCLUDE','Tester')
        self.p.save_final_decision(rid,'EXCLUDE','Tester','POPULATION')
        self.assertEqual(1,self.report()['metrics']['fulltext_exclude'])
    def test_selection_is_not_attempt_or_recovery_or_assessment(self):
        self.p.save_screening_decision(self.ids[0],'INCLUDE','Tester')
        m=self.report()['metrics'];self.assertEqual(1,m['selected_for_retrieval'])
        for key in ('retrieval_attempt_documented','recovered_documented','assessed_documented','not_retrieved_closed'):self.assertEqual(0,m[key])
    def test_not_found_is_not_closed_non_retrieval(self):
        rid=self.ids[0];self.p.save_screening_decision(rid,'INCLUDE','Tester')
        self.p.update_fulltext(rid,'NOT_FOUND')
        with self.assertRaises(ValueError):self.p.close_retrieval(rid,'Tester','No actual attempt yet')
        self.p.begin_fulltext_attempt(rid);self.p.close_retrieval(rid,'Tester','Synthetic provider attempt documented; no universal claim')
        self.assertEqual(1,self.report()['metrics']['not_retrieved_closed'])
        self.assertEqual('',self.p.get_record(rid)['final_status'])
    def test_uncertain_skipped_are_not_exclusions(self):
        self.p.save_screening_decision(self.ids[0],'UNCERTAIN','Tester')
        self.p.save_screening_decision(self.ids[1],'SKIPPED','Tester')
        m=self.report()['metrics'];self.assertEqual(0,m['screening_exclude']);self.assertEqual(1,m['screening_skipped'])
        self.assertEqual(1,self.p.dashboard_stats()['screen_pending'])
    def test_stage_denominator_and_filters(self):
        a,b=self.ids;self.p.save_screening_decision(a,'EXCLUDE','Tester','POPULATION')
        self.p.save_screening_decision(b,'INCLUDE','Tester');self.p.update_fulltext(b,'OBTAINED',source='Synthetic source')
        self.p.save_final_decision(b,'EXCLUDE','Tester','OUTCOME')
        r=self.report();self.assertEqual([1,1],[row['denominator_confirmed_stage_exclusions'] for row in r['reasons']])
        self.assertEqual([100.,100.],[row['percent'] for row in r['reasons']])
        self.assertEqual(1,len(self.report(stage='fulltext')['reasons']))
        self.assertEqual([],self.report(source='Scopus')['records'])
        self.assertEqual([],self.report(since='2099-01-01')['reasons'])
    def test_events_append_only_and_no_historical_backfill(self):
        self.assertEqual([],self.p.selection_history())
        self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester','POPULATION')
        event=self.p.selection_history()[0];self.assertEqual('POPULATION',json.loads(event['reason_snapshot_json'])['reason_id'])
        with self.assertRaises(sqlite3.IntegrityError):
            with self.p.connection() as db:db.execute('DELETE FROM selection_events')
        with self.assertRaises(sqlite3.IntegrityError):
            with self.p.connection() as db:db.execute("UPDATE selection_events SET reviewer='Other'")
    def test_catalog_changes_do_not_rewrite_decisions(self):
        self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester','POPULATION')
        before=self.p.selection_history()
        with self.assertRaises(ValueError):self.p.save_reason('screening','POPULATION','Different meaning')
        self.p.save_reason('screening','NEW_REASON','A separate protocol-specific reason')
        self.assertEqual(before,self.p.selection_history())
    def test_legacy_literal_reason_preserved_without_recoding(self):
        rid=self.ids[0]
        with self.p.connection() as db:db.execute("UPDATE records SET screening_status='EXCLUDE',exclusion_reason='Original human literal' WHERE record_id=?",(rid,))
        self.p.save_screening_decision(rid,'EXCLUDE','Tester','Original human literal')
        self.assertEqual('Original human literal',self.p.get_record(rid)['exclusion_reason'])
        self.assertEqual('Original human literal',self.report()['reasons'][0]['reason_id'])
    def test_projects_are_isolated_and_exports_reproducible(self):
        q=ReviewProject.create(self.root/'other','Other topic')
        self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester','POPULATION')
        self.assertEqual([],q.selection_history());self.assertEqual([],q.list_records('all'))
        out=self.root/'exports';out.mkdir();export_overview(self.report(),out)
        loaded=json.loads((out/'screening_overview.json').read_text());self.assertEqual(1,loaded['metrics']['screening_exclude'])
        self.assertTrue((out/'screening_reasons.csv').is_file())
    def test_repeat_import_preserves_decisions(self):
        self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester','POPULATION')
        before=self.p.selection_history()
        self.p.append_search_batch(*self.p.prepare_corpus_sources([SourceSpec('Scopus',self.root/'synthetic.csv')]))
        self.assertEqual(2,len(self.p.list_records('all')));self.assertEqual(before,self.p.selection_history())
        self.assertEqual(4,self.report()['metrics']['imported_occurrences'])
    def test_backup_restore_is_separate_and_keeps_audit(self):
        self.p.save_screening_decision(self.ids[0],'EXCLUDE','Tester','POPULATION')
        dest=self.root/'restored';restore_review(self.p.backup(),dest)
        q=ReviewProject(dest);self.assertEqual(self.p.selection_history(),q.selection_history())
        with self.assertRaises(FileExistsError):restore_review(self.p.backup(),dest)
    def test_archive_traversal_rejected(self):
        archive=self.root/'bad.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('../outside.txt','unsafe')
        with self.assertRaises(ValueError):restore_review(archive,self.root/'restored')
        self.assertFalse((self.root/'outside.txt').exists())
    def test_no_identifier_or_cancel_is_not_attempt(self):
        callback=Mock()
        retrieve_fulltext({},self.p.folder,on_attempt=callback);callback.assert_not_called()
        with self.assertRaises(Exception):retrieve_fulltext({'pmid':'99009901'},self.p.folder,cancelled=lambda:True,on_attempt=callback)
        callback.assert_not_called()
    def test_attempt_is_called_before_network(self):
        seen=[]
        with patch('app.fulltext._get',side_effect=lambda *args:(seen.append('network') or b'{"resultList":{"result":[]}}')):
            retrieve_fulltext({'pmid':'99009901'},self.p.folder,on_attempt=lambda:seen.append('attempt'))
        self.assertEqual(['attempt','network'],seen)

