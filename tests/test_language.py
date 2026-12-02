"""Application-owned British English, with literal historical data preserved."""
import ast,csv,hashlib,json,re,tempfile,unittest
from pathlib import Path
from app.importer import SourceSpec
from app.project import LEGACY_EXPORT_FILENAMES,ReviewProject,SCHEMA_VERSION
from app.project_io import restore_review
from app.selection import GENERIC_REASONS,ORIGINAL_REASONS
from screening.workflow import InputFile,run_phase_zero

ROOT=Path(__file__).resolve().parents[1]
# Targeted regressions, not language detection for arbitrary article/user text.
SPANISH=re.compile(r'[áéíóúñüÁÉÍÓÚÑÜ¿¡]|\b(?:articulo|articulos|resumen|titulo|ano|estado|autores|revista|fuentes|origen|fecha|motivo|registros?|guardado|comparar|referencia|identificadores|archivar|archivado|actualizar|selecciona|cerrar|continuar|deduplicacion|informe|cabecera|permitidos|contiene|formato|entrada|leeme|revisar|busqueda|cribado)\b',re.I)
US_SPELLING=re.compile(r'\b(?:authorized|authorization|prioritization|analyze|analyzed|canceled|behavior|modeling|catalog|centered)\b',re.I)
UI_FILES=('ui.py','widgets.py','duplicate_ui.py','background.py','workspace_ui.py','overview_ui.py',
          'review_dialogs.py','review_navigation.py','statistics_ui.py','document_viewer.py','demo_charts.py','demo_model.py','localisation.py')

def widget_labels(widget):
    """Read widget-owned labels/headings/options, not record rows or user text."""
    values=[]
    for key in ('text','placeholder_text'):
        try:
            text=widget.cget(key)
            if isinstance(text,str):values.append(text)
        except Exception:pass
    if widget.winfo_class()=='Treeview':
        for column in widget['columns']:values.append(widget.heading(column,'text'))
    for child in widget.winfo_children():values.extend(widget_labels(child))
    return values

def assert_english_labels(testcase,widget):
    for text in widget_labels(widget):
        testcase.assertIsNone(SPANISH.search(text),text)
        testcase.assertIsNone(US_SPELLING.search(text),text)

class LanguageTests(unittest.TestCase):
    def test_language_guard_detects_the_reported_regressions(self):
        for text in ('ARTÍCULO','RESUMEN DEL ARTÍCULO','TÍTULO','AÑO','ESTADO','REGISTRO ENCONTRADO',
                     'YA GUARDADO','OTRA BÚSQUEDA','Autores','Revista','Fuentes','ORIGEN','FECHA',
                     'Es distinto · revisar como nuevo','Referencia no disponible','CSV sin cabecera'):
            self.assertIsNotNone(SPANISH.search(text),text)
        for text in ('ARTICLE','ARTICLE ABSTRACT','TITLE','YEAR','STATUS','FOUND RECORD',
                     'ALREADY SAVED','ANOTHER SEARCH','Authors','Journal','Sources','ORIGIN','DATE'):
            self.assertIsNone(SPANISH.search(text),text)

    def test_ui_literals_and_application_errors_are_english(self):
        for filename in UI_FILES:
            tree=ast.parse((ROOT/'app'/filename).read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node,ast.Constant) and isinstance(node.value,str):
                    self.assertIsNone(SPANISH.search(node.value),(filename,node.lineno,node.value))
                    self.assertIsNone(US_SPELLING.search(node.value),(filename,node.lineno,node.value))
        for path in sorted([*(ROOT/'app').glob('*.py'),*(ROOT/'screening').glob('*.py')]):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node,ast.Raise):
                    for part in ast.walk(node):
                        if isinstance(part,ast.Constant) and isinstance(part.value,str):
                            self.assertIsNone(SPANISH.search(part.value),(path.name,part.lineno,part.value))
                            self.assertIsNone(US_SPELLING.search(part.value),(path.name,part.lineno,part.value))

    def test_original_reasons_and_generic_defaults_are_unchanged(self):
        literal=json.dumps(ORIGINAL_REASONS,sort_keys=True,ensure_ascii=False).encode()
        self.assertEqual('749803eec30e78210aee4f91f3c0ecd682980c214cecb20eef709885039a4a98',hashlib.sha256(literal).hexdigest())
        self.assertNotIn('NON_GASTRIC_CANCER',GENERIC_REASONS)
        for label in GENERIC_REASONS.values():self.assertIsNone(SPANISH.search(label),label)

    def test_generated_bibliographic_report_is_english_with_identical_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);history=root/'historical.csv';source=root/'new.csv';out=root/'out'
            history.write_text('PMID,Title,Authors,Year\n99000001,Fictional education comparison,Example A,2025\n',encoding='utf-8')
            source.write_text('PMID,Title,Authors,Year\n99000001,Fictional education comparison,Example A,2025\n99000002,Fictional teaching policy,Example B,2026\n',encoding='utf-8')
            summary=run_phase_zero(historical_path=history,inputs=[InputFile('PubMed',source)],output_dir=out,expected_historical_count=1)
            text=(out/'phase_zero_report.md').read_text(encoding='utf-8')
            self.assertIsNone(SPANISH.search(text),text)
            for phrase in ('phase-zero bibliographic report','Records retrieved by source','RAW TOTAL: 2',
                           'Confirmed matches to the 1 historical records: 1','Genuinely new records: 1',
                           '`ALREADY_SCREENED`','`POSSIBLE_DUPLICATE`','read-only mode'):
                self.assertIn(phrase,text)
            self.assertEqual(1,summary['NEW_RECORD']);self.assertEqual(1,summary['ALREADY_SCREENED'])
            with self.assertRaisesRegex(FileExistsError,'Phase-zero outputs already exist'):
                run_phase_zero(historical_path=history,inputs=[InputFile('PubMed',source)],output_dir=out,expected_historical_count=1)

    def test_export_names_are_english_and_historical_copies_are_identical(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);p=ReviewProject.create(root/'project','Fictional education review')
            source=root/'source.csv';source.write_text('Title,Authors\nFictional learning outcome comparison,Example A\n',encoding='utf-8')
            p.append_search_batch(*p.prepare_corpus_sources([SourceSpec('Other',source)]))
            rid=p.list_records('screening')[0]['record_id']
            literal='Motivo histórico: población no pertinente; mantener sin traducción.'
            with p.connection() as db:
                db.execute("UPDATE records SET screening_status='EXCLUDE',exclusion_reason=? WHERE record_id=?",(literal,rid))
            p.save_screening_decision(rid,'EXCLUDE','Original reviewer',literal)
            before=p.get_record(rid);events=p.selection_history()
            files=p.export_all(root/'export');out=files[0].parent
            self.assertEqual('historical_index_read_only.csv',files[0].name)
            for english,legacy in LEGACY_EXPORT_FILENAMES.items():
                self.assertIn(out/english,files);self.assertIn(out/legacy,files)
                self.assertEqual((out/english).read_bytes(),(out/legacy).read_bytes(),english)
            with (out/'title_abstract_decisions.csv').open(encoding='utf-8-sig') as handle:
                rows=list(csv.DictReader(handle))
            self.assertEqual(literal,rows[0]['exclusion_reason'])
            self.assertEqual(rid,rows[0]['record_id'])
            self.assertIn('identical compatibility copies',(out/'README.txt').read_text(encoding='utf-8'))
            self.assertEqual(before,p.get_record(rid));self.assertEqual(events,p.selection_history())
            restored=restore_review(p.backup(),root/'restored')
            self.assertEqual(literal,restored.get_record(rid)['exclusion_reason'])
            self.assertEqual(events,restored.selection_history())
            self.assertEqual(SCHEMA_VERSION,restored.get_meta('schema_version'))
            self.assertTrue((restored.folder/'exports/estado_actual_screening.csv').is_file())

    def test_empty_project_exports_keep_headers_and_compatibility(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);p=ReviewProject.create(root/'project','Empty project')
            files=p.export_all(root/'export');out=files[0].parent
            for english,legacy in LEGACY_EXPORT_FILENAMES.items():
                self.assertEqual((out/english).read_bytes(),(out/legacy).read_bytes())
                if english.endswith('.csv'):
                    with (out/english).open(encoding='utf-8-sig') as handle:
                        reader=csv.DictReader(handle)
                        if english not in ('audit_activity.csv','search_provenance.csv'):
                            self.assertIn('record_id',reader.fieldnames or [])
                        if english!='audit_activity.csv':self.assertEqual([],list(reader))
