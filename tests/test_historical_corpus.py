"""Synthetic-only corpus, memberships and cross-source regression tests."""
import csv
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import evidence
from app.corpus_project import is_new_evidence_eligible
from app.historical_corpus import (
    CorpusSpec, EvidenceSpec, load_original_evidence, load_screening_corpus,
    audit_libraries, match_record,
)
from app.importer import SourceSpec, load_historical_index, prepare_initial_import, preserve_sources
from app.project import ReviewProject
from screening.deduplication import build_historical_index


FIELDS = ['PMID', 'Título', 'Año', 'Revista', 'DOI', 'Autores', 'Resumen',
          'Clasificación preliminar', 'Motivos de clasificación', 'Puntaje heurístico de prioridad']
SYNTHETIC = [
    ['99000001', 'Synthetic serum microRNA alpha for gastric disease detection', '2024', 'Synthetic Journal', '10.9999/alpha', 'Rivera Chen', 'Synthetic abstract alpha', 'INCLUDE', 'heuristic only', '100'],
    ['99000002', 'Synthetic plasma microRNA beta for gastric disease detection', '2023', 'Synthetic Journal', '', 'Garcia Smith', 'Synthetic abstract beta', 'EXCLUDE', 'heuristic only', '0'],
    ['99000003', 'Synthetic circulating microRNA gamma for gastric disease detection', '2022', 'Synthetic Journal', '10.9999/gamma', 'Nguyen Rossi', 'Synthetic abstract gamma', 'UNCERTAIN', 'heuristic only', '50'],
]


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f); writer.writerow(FIELDS); writer.writerows(rows)
    return path


class CorpusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.corpus = write_csv(self.root/'corpus.csv', SYNTHETIC)
        self.spec = CorpusSpec(hashlib.sha256(self.corpus.read_bytes()).hexdigest(), 3, 2)
        self.records, self.stats = load_screening_corpus(self.corpus, self.spec)
        self.index = build_historical_index(self.records)
        self.original = write_csv(self.root/'evidence.csv', SYNTHETIC[:1])
        _, evidence, summary = load_historical_index(self.original, 1, 'KNOWN_MIRIPS_V1_EVIDENCE')
        self.project = ReviewProject.create(self.root/'review', 'Synthetic corpus test',profile='MIRIPS_LEGACY')
        self.project.seed_historical_index(evidence, summary)

    def configure(self):
        return self.project.configure_screening_corpus(self.corpus, self.spec)

    def evidence_spec(self):
        return EvidenceSpec(hashlib.sha256(self.original.read_bytes()).hexdigest(), 1)

    def import_rows(self, rows, provider='PubMed', name='new.csv'):
        source = write_csv(self.root/name, rows)
        self.project.append_search_batch(*self.project.prepare_corpus_sources([SourceSpec(provider, source)]))
        return self.project.list_records('all')

    def test_exact_pmid(self):
        candidate = replace(self.records[0], title='Unrelated supplied title', doi='')
        self.assertEqual('ALREADY_SCREENED', match_record(candidate, self.index)[0])

    def test_exact_doi_without_pmid_and_decorations(self):
        for doi in ('10.9999/alpha', 'doi:10.9999/ALPHA', 'https://doi.org/10.9999/Alpha'):
            with self.subTest(doi=doi):
                self.assertEqual('ALREADY_SCREENED', match_record(replace(self.records[0], pmid='', doi=doi), self.index)[0])

    def test_historical_without_doi_matches_pmid(self):
        self.assertEqual('ALREADY_SCREENED', match_record(self.records[1], self.index)[0])

    def test_strong_bibliographic_match_without_identifiers(self):
        self.assertEqual('ALREADY_SCREENED', match_record(replace(self.records[0], pmid='', doi=''), self.index)[0])

    def test_title_alone_is_ambiguous(self):
        self.assertEqual('POSSIBLE_DUPLICATE', match_record(replace(self.records[0], pmid='', doi='', authors='', year=''), self.index)[0])

    def test_similar_title_is_ambiguous(self):
        r = replace(self.records[0], pmid='', doi='', title=self.records[0].title+' pilot')
        self.assertEqual('POSSIBLE_DUPLICATE', match_record(r, self.index)[0])

    def test_conflicting_identifiers_are_not_confirmed(self):
        r = replace(self.records[0], doi=self.records[2].doi)
        self.assertEqual('POSSIBLE_DUPLICATE', match_record(r, self.index)[0])

    def test_cross_identifier_targets_when_one_doi_missing(self):
        r = replace(self.records[1], doi=self.records[2].doi)
        self.assertEqual('POSSIBLE_DUPLICATE', match_record(r, self.index)[0])

    def test_new_record_only_enters_screening(self):
        self.configure()
        row = ['99000999', 'Entirely new independent biological investigation', '2026', 'Another Journal', '10.9999/new', 'Smith', '', '', '', '']
        records = self.import_rows([*SYNTHETIC, row])
        self.assertEqual(4, len(records))
        self.assertEqual(['99000999'], [r['pmid'] for r in self.project.list_records('screening')])
        new = next(r for r in records if r['pmid']=='99000999')
        self.assertEqual('NEW_RECORD', new['duplicate_status'])
        self.assertEqual('NO', new['original_mirips_evidence'])
        self.assertTrue(is_new_evidence_eligible(new))
        self.assertTrue(is_new_evidence_eligible({
            **new, 'historical_status': 'NEW_RECORD',
        }))

    def test_separate_evidence_memberships_and_no_scientific_decisions(self):
        self.configure()
        rows = self.import_rows(SYNTHETIC)
        self.assertEqual(1, self.project.historical_count())
        self.assertEqual({'99000001':'YES', '99000002':'NO', '99000003':'NO'}, {r['pmid']:r['original_mirips_evidence'] for r in rows})
        for row in rows:
            self.assertEqual('ALREADY_SCREENED', row['historical_status'])
            self.assertEqual('ALREADY_SCREENED', row['duplicate_status'])
            self.assertEqual('', row['screening_status'])
            self.assertEqual('', row['final_status'])
        with self.project.connection() as db:
            payloads = ' '.join(r[0] for r in db.execute('SELECT payload FROM screening_corpus'))
        self.assertNotIn('heuristic only', payloads)
        self.assertNotIn('Clasificación', payloads)

    def test_multiple_sources_one_article_across_batches_and_within_batch(self):
        self.configure()
        for provider in ('PubMed','Scopus','Embase','Web of Science','Europe PMC'):
            self.import_rows(SYNTHETIC[:1], provider)
        rows = self.project.list_records('all')
        self.assertEqual(1, len(rows))
        self.assertEqual(5, rows[0]['raw_record_count'])
        self.assertEqual(5, len(rows[0]['source_databases'].split(' | ')))
        self.assertEqual([], self.project.list_records('screening'))
        a=write_csv(self.root/'a.csv',SYNTHETIC[1:2]); b=write_csv(self.root/'b.csv',SYNTHETIC[1:2])
        self.project.append_search_batch(*self.project.prepare_corpus_sources([SourceSpec('Scopus',a), SourceSpec('Embase',b)]))
        self.assertEqual(2, len(self.project.list_records('all')))
        with self.project.connection() as db:
            self.assertEqual(7, db.execute('SELECT COUNT(*) FROM imports').fetchone()[0])

    def test_missing_or_changed_source_fails_closed_even_with_index(self):
        self.configure()
        self.corpus.rename(self.root/'moved.csv')
        with self.assertRaisesRegex(FileNotFoundError, 'unavailable'):
            self.project.prepare_corpus_sources([SourceSpec('PubMed', self.original)])
        (self.root/'moved.csv').rename(self.corpus)
        self.corpus.write_bytes(self.corpus.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.project.verified_corpus()
        self.assertEqual([], self.project.list_records('all'))

    def test_wrong_hash_and_counts_and_not_configured(self):
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            load_screening_corpus(self.corpus, replace(self.spec, sha256='0'*64))
        with self.assertRaisesRegex(ValueError, 'counts'):
            load_screening_corpus(self.corpus, replace(self.spec, records=4))
        with self.assertRaisesRegex(ValueError, 'Configure'):
            self.project.prepare_corpus_sources([SourceSpec('PubMed', self.original)])

    def test_hash_rechecked_before_commit(self):
        self.configure()
        source=write_csv(self.root/'new.csv',SYNTHETIC[:1])
        prepared=self.project.prepare_corpus_sources([SourceSpec('PubMed',source)])
        self.corpus.write_bytes(self.corpus.read_bytes()+b'\n')
        with self.assertRaises(ValueError): self.project.append_search_batch(*prepared)
        self.assertEqual([],self.project.list_records('all'))

    def test_original_source_and_original_library_unchanged_on_rebuild(self):
        original_bytes = self.corpus.read_bytes()
        with self.project.connection() as db:
            before = [tuple(r) for r in db.execute('SELECT * FROM historical_records')]
        self.configure(); self.configure()
        self.assertEqual(original_bytes, self.corpus.read_bytes())
        with self.project.connection() as db:
            self.assertEqual(before, [tuple(r) for r in db.execute('SELECT * FROM historical_records')])
            self.assertEqual(3, db.execute('SELECT COUNT(*) FROM screening_corpus').fetchone()[0])

    def test_existing_scientific_decisions_preserved(self):
        source = write_csv(self.root/'prior.csv', SYNTHETIC[1:2])
        self.project.append_search_batch(*prepare_initial_import(self.original,[SourceSpec('PubMed',source)],expected_historical_count=1))
        record=self.project.list_records('screening')[0]
        self.project.save_reason('screening','Prior reason'.replace(' ','_'),'Synthetic prior reason')
        self.project.save_screening_decision(record['record_id'],'EXCLUDE','Synthetic reviewer','Prior_reason')
        before=self.project.get_record(record['record_id'])
        report=self.configure()
        after=self.project.get_record(record['record_id'])
        for key in ('screening_status','screening_date','screening_reviewer','exclusion_reason','final_status','duplicate_status'):
            self.assertEqual(before[key],after[key],key)
        self.assertEqual([record['record_id']],report['existing_decisions_preserved'])
        self.assertEqual([],self.project.list_records('screening'))

    def test_existing_final_include_becomes_ineligible_without_losing_decision(self):
        source=write_csv(self.root/'prior.csv',SYNTHETIC[1:2])
        self.project.append_search_batch(*prepare_initial_import(self.original,[SourceSpec('PubMed',source)],expected_historical_count=1))
        record=self.project.list_records('screening')[0]
        self.project.save_screening_decision(record['record_id'],'INCLUDE','Synthetic reviewer')
        self.project.update_fulltext(record['record_id'],'OBTAINED',source='SYNTHETIC_TEST')
        self.project.save_final_decision(record['record_id'],'INCLUDE','Synthetic reviewer')
        before=self.project.get_record(record['record_id'])
        self.configure()
        after=self.project.get_record(record['record_id'])
        for key in ('screening_status','screening_date','screening_reviewer',
                    'final_status','final_reviewer','final_date','duplicate_status'):
            self.assertEqual(before[key],after[key],key)
        self.assertEqual('NEW_RECORD',after['duplicate_status'])
        self.assertEqual('ALREADY_SCREENED',after['historical_status'])
        self.assertFalse(is_new_evidence_eligible(after))
        self.assertEqual([],self.project.list_records('screening'))
        self.assertEqual([],self.project.list_records('fulltext_obtained'))
        self.assertEqual([],self.project.list_records('final_review'))
        self.assertEqual({},evidence.included_new_records(self.project))
        self.assertEqual(0,self.project.dashboard_stats()['final_include'])
        with self.assertRaisesRegex(ValueError,'New eligible'):
            evidence.save_evidence(self.project,record['record_id'],{},'Synthetic reviewer')

    def test_genuinely_new_final_include_can_contribute_extended_evidence(self):
        self.configure()
        row=['99000999','Entirely new independent biological investigation','2026',
             'Another Journal','10.9999/new','Smith','','','','']
        record=self.import_rows([row])[0]
        self.project.save_screening_decision(record['record_id'],'INCLUDE','Synthetic reviewer')
        self.project.update_fulltext(record['record_id'],'OBTAINED',source='SYNTHETIC_TEST')
        self.project.save_final_decision(record['record_id'],'INCLUDE','Synthetic reviewer')
        stored=self.project.get_record(record['record_id'])
        self.assertEqual('NOT_IN_HISTORICAL_CORPUS',stored['historical_status'])
        self.assertTrue(is_new_evidence_eligible(stored))
        self.assertEqual([record['record_id']],list(evidence.included_new_records(self.project)))
        self.assertEqual(1,self.project.dashboard_stats()['final_include'])

    def test_manual_candidate_is_real_corpus_row_and_resolves(self):
        self.configure()
        row=list(SYNTHETIC[1]); row[0]='';row[2]='';row[5]=''
        record=self.import_rows([row])[0]
        candidates=self.project.duplicate_candidates(record['record_id'])
        corpus=[c for c in candidates if c.get('library_kind')=='HISTORICAL_SCREENING_CORPUS']
        self.assertEqual(1,len(corpus))
        self.assertEqual(SYNTHETIC[1][6],corpus[0]['abstract'])
        self.project.resolve_duplicate(record['record_id'],'EXISTING',matched_id=corpus[0]['record_id'])
        result=self.project.get_record(record['record_id'])
        self.assertEqual('ALREADY_SCREENED',result['historical_status'])
        self.assertEqual('NO',result['original_mirips_evidence'])
        self.assertEqual('',result['final_status'])

    def test_human_distinct_can_enter_screening(self):
        self.configure()
        row=list(SYNTHETIC[1]);row[0]='';row[2]='';row[5]=''
        record=self.import_rows([row])[0]
        self.project.resolve_duplicate(record['record_id'],'TREAT_AS_NEW')
        self.project.save_screening_decision(record['record_id'],'UNCERTAIN','Synthetic reviewer')
        self.assertEqual(1,len(self.project.list_records('screening')))
        self.configure()
        self.import_rows([row], 'Scopus')
        self.assertEqual('HUMAN_CONFIRMED_DISTINCT',self.project.get_record(record['record_id'])['historical_status'])
        self.assertEqual(1,len(self.project.list_records('screening')))

    def test_manual_match_to_original_evidence_retains_both_memberships(self):
        self.configure()
        row=list(SYNTHETIC[0]);row[0]='';row[4]='';row[2]='';row[5]=''
        record=self.import_rows([row])[0]
        candidate=next(c for c in self.project.duplicate_candidates(record['record_id'])
                       if c.get('library_kind')=='ORIGINAL_MIRIPS_EVIDENCE')
        self.project.resolve_duplicate(record['record_id'],'EXISTING',matched_id=candidate['record_id'])
        result=self.project.get_record(record['record_id'])
        self.assertEqual('ALREADY_SCREENED',result['historical_status'])
        self.assertEqual('YES',result['original_mirips_evidence'])

    def test_source_changes_during_parsing_are_rejected(self):
        with patch('app.historical_corpus.sha256_file',side_effect=[self.spec.sha256,'changed']):
            with self.assertRaisesRegex(ValueError,'Changed during read'):
                load_screening_corpus(self.corpus,self.spec)

    def test_failed_reconfiguration_keeps_existing_config_and_index(self):
        self.configure()
        before=self.project.get_meta('screening_corpus_config')
        with self.assertRaises(ValueError):
            self.project.configure_screening_corpus(self.original,self.spec)
        self.assertEqual(before,self.project.get_meta('screening_corpus_config'))
        self.assertEqual(3,len(self.project.corpus_candidates(['99000001','99000002','99000003'])))

    def test_cross_batch_new_identity_preserves_decision_and_sources(self):
        self.configure()
        row=['99000999','New synthetic unrelated article identity','2026','New Journal','10.9999/new','Smith','','','','']
        record=self.import_rows([row])[0]
        self.project.save_screening_decision(record['record_id'],'EXCLUDE','Synthetic reviewer','NON_GASTRIC_CANCER')
        self.import_rows([row],'Embase')
        rows=self.project.list_records('all')
        self.assertEqual(1,len(rows))
        self.assertEqual('EXCLUDE',rows[0]['screening_status'])
        self.assertEqual('Embase | PubMed',rows[0]['source_databases'])

    def test_pending_record_is_reclassified_when_corpus_added(self):
        source=write_csv(self.root/'prior.csv',SYNTHETIC[1:2])
        self.project.append_search_batch(*prepare_initial_import(self.original,[SourceSpec('PubMed',source)],expected_historical_count=1))
        self.assertEqual(1,len(self.project.list_records('screening')))
        self.configure()
        self.assertEqual([],self.project.list_records('screening'))
        row=self.project.list_records('all')[0]
        self.assertEqual('ALREADY_SCREENED',row['duplicate_status'])
        self.assertEqual('',row['screening_status'])

    def test_audit_lists_unmatched_and_identifier_discrepancies(self):
        outside=replace(self.records[0],pmid='99009999',doi='10.9999/absent',title='Entirely different paper')
        conflict=replace(self.records[0],doi='10.9999/wrong')
        audit=audit_libraries([self.records[0],outside,conflict],self.records)
        self.assertEqual(1,audit['confirmed_inside'])
        self.assertEqual(2,audit['not_confirmed'])
        self.assertEqual(1,audit['ambiguous'])
        self.assertEqual('99009999',audit['rows'][1]['pmid'])
        self.assertTrue(audit['rows'][2]['identifier_discrepancies'])

    def test_exports_without_scientific_assets(self):
        self.configure()
        path=self.project.export_corpus_audit(self.root/'out')
        self.assertEqual(1,json.loads(path.read_text())['confirmed_inside'])
        with path.with_name('historical_screening_corpus_index.csv').open(encoding='utf-8-sig') as f:
            self.assertEqual(3,len(list(csv.DictReader(f))))

    def test_export_into_git_is_rejected_before_writing_private_files(self):
        self.configure()
        repo=self.root/'gitrepo';repo.mkdir();(repo/'.git').mkdir()
        with self.assertRaisesRegex(ValueError,'outside'):
            self.project.export_all(repo)
        self.assertEqual(['.git'],[p.name for p in repo.iterdir()])

    def test_less_complete_retrieval_keeps_confirmed_corpus_membership(self):
        self.configure()
        row=list(SYNTHETIC[1]);row[4]='10.9999/enriched'
        self.import_rows([row])
        row[0]='';row[1]='Another supplied title for the same DOI'
        rows=self.import_rows([row],'Scopus')
        self.assertEqual(1,len(rows))
        self.assertEqual('ALREADY_SCREENED',rows[0]['historical_status'])
        self.assertEqual('ALREADY_SCREENED',rows[0]['duplicate_status'])

    def test_repository_sources_and_index_rejected(self):
        repo=self.root/'gitrepo';repo.mkdir();(repo/'.git').mkdir()
        source=write_csv(repo/'private.csv',SYNTHETIC)
        with self.assertRaisesRegex(ValueError,'outside'):
            load_screening_corpus(source,self.spec)
        project=ReviewProject.create(repo/'review','Synthetic')
        with self.assertRaisesRegex(ValueError,'outside'):
            project.configure_screening_corpus(self.corpus,self.spec)

    def test_real_corpus_is_ignored_and_never_a_tracked_fixture(self):
        root=Path(__file__).resolve().parents[1]
        self.assertIn('resultados_busqueda_completa.csv',(root/'.gitignore').read_text())
        self.assertFalse((root/'resultados_busqueda_completa.csv').exists())

    def test_corpus_not_preserved_as_new_search(self):
        with patch('app.historical_corpus.AUTHORIZED_CORPUS',self.spec):
            with self.assertRaisesRegex(ValueError,'Reference is not'):
                preserve_sources([SourceSpec('PubMed',self.corpus)],self.project.folder)

    def test_original_evidence_configuration_persists_after_reopen(self):
        project = ReviewProject.create(self.root/'persistent-review', 'Persistent evidence')
        records, stats = project.configure_original_evidence(self.original, self.evidence_spec())
        self.assertEqual(1, len(records))
        self.assertEqual(1, stats['unique_pmids'])
        reopened = ReviewProject(project.folder)
        loaded, reopened_stats = reopened.verified_original_evidence()
        self.assertEqual(['99000001'], [record.normalized_pmid for record in loaded])
        self.assertEqual(1, reopened_stats['records'])
        self.assertIn(str(self.original.resolve()), reopened.get_meta('original_evidence_config'))

    def test_original_evidence_missing_or_changed_requests_reselection(self):
        project = ReviewProject.create(self.root/'missing-evidence-review', 'Missing evidence')
        project.configure_original_evidence(self.original, self.evidence_spec())
        self.original.rename(self.root/'moved-evidence.csv')
        with self.assertRaisesRegex(FileNotFoundError, 'Select the source'):
            project.verified_original_evidence()
        (self.root/'moved-evidence.csv').rename(self.original)
        self.original.write_bytes(self.original.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            project.verified_original_evidence()

    def test_original_evidence_rejects_wrong_hash_and_nonunique_pmids(self):
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            load_original_evidence(self.original, EvidenceSpec('0' * 64, 1))
        duplicate = write_csv(self.root/'duplicate-evidence.csv', SYNTHETIC[:1] * 2)
        duplicate_spec = EvidenceSpec(hashlib.sha256(duplicate.read_bytes()).hexdigest(), 2)
        with self.assertRaisesRegex(ValueError, 'unique PMIDs'):
            load_original_evidence(duplicate, duplicate_spec)

    def test_startup_automatically_verifies_persisted_original_evidence(self):
        from app.ui import MIRIPSApp
        project = ReviewProject.create(self.root/'startup-review', 'Startup evidence')
        project.configure_original_evidence(self.original, self.evidence_spec())
        app = SimpleNamespace(project=ReviewProject(project.folder))
        with patch('app.ui.KNOWN_MIRIPS_V1_RECORDS', 1):
            MIRIPSApp._ensure_known_mirips_articles(app)
        self.assertEqual('', app._original_evidence_error)
        self.original.rename(self.root/'startup-moved.csv')
        with patch('app.ui.KNOWN_MIRIPS_V1_RECORDS', 1):
            MIRIPSApp._ensure_known_mirips_articles(app)
        self.assertIn('Select the source', app._original_evidence_error)

    def test_original_evidence_selector_can_reconfigure_without_personal_path(self):
        from app.ui import MIRIPSApp
        calls=[]
        project=SimpleNamespace(configure_original_evidence=lambda path: calls.append(path) or ([], {'records':142,'unique_pmids':142}))
        app=SimpleNamespace(project=project,_api_busy=False,_original_evidence_error='pending',
                            _original_evidence_selector_active=False,navigate=lambda page:calls.append(page))
        with patch('app.ui.filedialog.askopenfilename',return_value=str(self.original)), \
             patch('app.ui.messagebox.showinfo'):
            MIRIPSApp._select_original_evidence(app)
        self.assertEqual(self.original,calls[0])
        self.assertEqual('sources',calls[1])
        self.assertEqual('',app._original_evidence_error)

    def test_startup_notice_and_selector_are_guarded_against_reentry(self):
        from app.ui import MIRIPSApp

        class StartupStub:
            _finish_startup = MIRIPSApp._finish_startup
            _show_original_evidence_notice = MIRIPSApp._show_original_evidence_notice

            def __init__(self):
                self._startup_callback_id = 'pending'
                self._startup_finished = False
                self._closing_requested = False
                self._original_evidence_error = 'Select the source la biblioteca autorizada.'
                self._original_evidence_notice_shown = False
                self._original_evidence_notice_active = False
                self.pages = []

            def navigate(self, page, *, remember=True):
                self.pages.append((page, remember))

        app = StartupStub()
        with patch('app.ui.messagebox.showwarning') as warning:
            app._finish_startup('results')
            app._finish_startup('results')
            app._show_original_evidence_notice()
        warning.assert_called_once()
        self.assertEqual([('sources', False)], app.pages)
        self.assertNotIn(('results', False), app.pages)

        selector_app = SimpleNamespace(_original_evidence_selector_active=True, _api_busy=False)
        with patch('app.ui.filedialog.askopenfilename') as selector:
            MIRIPSApp._select_original_evidence(selector_app)
        selector.assert_not_called()

        valid_app = StartupStub()
        valid_app._original_evidence_error = ''
        with patch('app.ui.messagebox.showwarning') as valid_warning:
            valid_app._finish_startup('results')
            valid_app._finish_startup('results')
        valid_warning.assert_not_called()
        self.assertEqual([('results', False)], valid_app.pages)

    def test_original_evidence_configuration_does_not_replace_membership(self):
        other = write_csv(self.root/'other-evidence.csv', SYNTHETIC[1:2])
        other_spec = EvidenceSpec(hashlib.sha256(other.read_bytes()).hexdigest(), 1)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.project.configure_original_evidence(other, other_spec)
        self.assertEqual('99000001', self.project._evidence_records()[0].normalized_pmid)

    def test_original_library_resolves_display_metadata_from_exact_corpus_pmid(self):
        minimal = self.root/'minimal-evidence.csv'
        with minimal.open('w', encoding='utf-8-sig', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(['PMID', 'ORIGINAL_MIRIPS_EVIDENCE'])
            writer.writerow(['99000001', 'YES'])
        evidence_spec = EvidenceSpec(hashlib.sha256(minimal.read_bytes()).hexdigest(), 1)
        project = ReviewProject.create(self.root/'minimal-review', 'Minimal evidence display')
        project.configure_original_evidence(minimal, evidence_spec)
        project.configure_screening_corpus(self.corpus, self.spec)

        with project.connection() as db:
            stored_before = db.execute(
                'SELECT * FROM historical_records WHERE pmid=?', ('99000001',)
            ).fetchone()
            before = tuple(stored_before)
            stored_status = stored_before['historical_status']
            self.assertEqual(1, db.execute('SELECT COUNT(*) FROM historical_records').fetchone()[0])
            self.assertEqual(3, db.execute('SELECT COUNT(*) FROM screening_corpus').fetchone()[0])
            self.assertEqual(0, db.execute('SELECT COUNT(*) FROM records').fetchone()[0])

        rows = project.list_records('historical')
        self.assertEqual(1, len(rows))
        record = rows[0]
        self.assertEqual(SYNTHETIC[0][1], record['title'])
        self.assertEqual(SYNTHETIC[0][5], record['authors'])
        self.assertEqual(SYNTHETIC[0][3], record['journal'])
        self.assertEqual(SYNTHETIC[0][2], record['year'])
        self.assertEqual(SYNTHETIC[0][4], record['doi'])
        self.assertEqual(SYNTHETIC[0][6], record['abstract'])
        self.assertEqual('99000001', record['pmid'])
        self.assertEqual('ORIGINAL_MIRIPS_EVIDENCE', record['library_kind'])
        self.assertEqual('YES', record['original_mirips_evidence'])
        self.assertEqual(stored_status, record['historical_status'])
        self.assertEqual('HISTORICAL_INDEX', record['duplicate_status'])
        self.assertEqual('', record['final_status'])
        self.assertEqual('HISTORICAL_SCREENING_CORPUS', record['bibliographic_metadata_source'])
        self.assertIn('ORIGINAL_MIRIPS_EVIDENCE', record['source_databases'])
        self.assertIn('HISTORICAL_SCREENING_CORPUS', record['source_databases'])
        self.assertEqual([record['record_id']], [
            item['record_id'] for item in project.list_records('historical', 'serum microRNA')
        ])
        self.assertEqual([], project.list_records('screening'))

        selected = project.get_record(record['record_id'])
        self.assertEqual(record['title'], selected['title'])
        self.assertEqual(record['abstract'], selected['abstract'])
        with project.connection() as db:
            after = tuple(db.execute(
                'SELECT * FROM historical_records WHERE pmid=?', ('99000001',)
            ).fetchone())
            self.assertEqual(before, after)
            self.assertEqual(1, db.execute('SELECT COUNT(*) FROM historical_records').fetchone()[0])
            self.assertEqual(3, db.execute('SELECT COUNT(*) FROM screening_corpus').fetchone()[0])
            self.assertEqual(0, db.execute('SELECT COUNT(*) FROM records').fetchone()[0])

    def test_desktop_import_routes_through_corpus_gate_without_opening_tk(self):
        from app.ui import MIRIPSApp
        errors=[];completed=[]
        app=SimpleNamespace(project=self.project,_api_busy=False,_closing_requested=False,
                            _set_search_status=lambda msg:None,_post=lambda callback:callback(),
                            _import_failed=errors.append,_import_finished=lambda:completed.append(True))
        def immediate_thread(*,target,**kwargs):
            return SimpleNamespace(start=target)
        with patch('app.ui.threading.Thread',side_effect=immediate_thread):
            MIRIPSApp._process_sources(app,[SourceSpec('PubMed',self.original)])
        self.assertEqual(1,len(errors))
        self.assertIn('Configure',str(errors[0]))
        self.assertEqual([],self.project.list_records('all'))
        self.configure();app._api_busy=False;errors.clear()
        with patch('app.ui.threading.Thread',side_effect=immediate_thread):
            MIRIPSApp._process_sources(app,[SourceSpec('PubMed',self.original)])
        self.assertEqual([],errors)
        self.assertEqual([True],completed)
        self.assertEqual('YES',self.project.list_records('all')[0]['original_mirips_evidence'])


if __name__=='__main__':
    unittest.main()
