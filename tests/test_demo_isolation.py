"""New normal projects stay empty; optional examples remain project-scoped."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app.project import ReviewProject
from app.importer import SourceSpec
from app.overview import selection_overview,export_overview
from app.demonstration import create_demo_project,is_demo_project,TITLE_PREFIX
from app.project_io import restore_review

class DemoIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.real=ReviewProject.create(self.root/'research','Research review')
    def tearDown(self):self.temp.cleanup()
    def test_new_normal_project_is_empty_even_with_legacy_demo_env(self):
        with patch.dict('os.environ',{'MIRIPS_DEMO_MODE':'1'}):
            self.assertFalse(is_demo_project(self.real))
            self.assertEqual([],self.real.list_records('all'))
            self.assertEqual([],self.real.selection_history())
            self.assertTrue(all(n==0 for n in selection_overview(self.real)['metrics'].values()))
    def test_demo_is_explicit_and_never_changes_research_counts_or_exports(self):
        before=selection_overview(self.real)
        demo=create_demo_project(self.root/'training')
        self.assertTrue(is_demo_project(demo))
        self.assertEqual(12,len(demo.list_records('all')))
        self.assertNotEqual(demo.db_path,self.real.db_path)
        self.assertEqual(before,selection_overview(self.real))
        with patch('app.evidence.calculate_scores') as scoring:
            files=self.real.export_all(self.root/'exports')
            scoring.assert_not_called()
        for p in files:
            self.assertNotIn(TITLE_PREFIX,p.read_text(encoding='utf-8-sig'))
            self.assertNotIn('Fictional training decision',p.read_text(encoding='utf-8-sig'))
        self.assertEqual([],self.real.selection_history())
    def test_reimport_of_our_fictional_examples_into_research_is_blocked(self):
        demo=create_demo_project(self.root/'training')
        with self.assertRaisesRegex(ValueError,'Demonstration records'):
            self.real.append_search_batch(*self.real.prepare_corpus_sources([SourceSpec('Other',demo.folder/'FICTIONAL_DEMONSTRATION_ONLY.csv')]))
        self.assertEqual([],self.real.list_records('all'))
        self.assertEqual(0,selection_overview(self.real)['metrics']['imported_occurrences'])
        self.assertEqual([],list((self.real.folder/'imports').rglob('*.csv')))
    def test_backup_restored_demo_remains_marked_and_real_backup_stays_normal(self):
        demo=create_demo_project(self.root/'training')
        restored=restore_review(demo.backup(),self.root/'restored_demo')
        normal=restore_review(self.real.backup(),self.root/'restored_research')
        self.assertTrue(is_demo_project(restored));self.assertFalse(is_demo_project(normal))
        self.assertEqual(12,len(restored.list_records('all')))
        self.assertEqual([],normal.list_records('all'))
