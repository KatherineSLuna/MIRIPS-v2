import os,time,unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch,DEFAULT
import test_selection_overview as fixtures
from app.ui import MIRIPSApp
from app.demonstration import DEMO_KEY,DEMO_VALUE,create_demo_project

def labels(widget):
    result=[]
    try:result.append(widget.cget('text'))
    except Exception:pass
    for child in widget.winfo_children():result.extend(labels(child))
    return result

class NewPagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture=fixtures.SelectionOverviewTests();cls.fixture.setUp()
        cls.dialog_patch=patch.multiple('tkinter.messagebox',showinfo=DEFAULT,showwarning=DEFAULT,showerror=DEFAULT)
        cls.dialogs=cls.dialog_patch.start()
        with patch.dict(os.environ,{'MIRIPS_DEMO_MODE':'1'}):cls.app=MIRIPSApp()
        cls.clean_start_labels=labels(cls.app)
        cls.clean_start_empty=cls.app.project is None and not cls.app.is_demo
        cls.callback_errors=[]
        cls.app.report_callback_exception=lambda kind,value,traceback:cls.callback_errors.append(str(value))
        cls.app.withdraw()
        cls.app.open_project(cls.fixture.p.folder)
        deadline=time.monotonic()+2
        while not cls.app._startup_finished and time.monotonic()<deadline:cls.app.update()
    @classmethod
    def tearDownClass(cls):
        for cb in cls.app.tk.call('after','info'):cls.app.tk.call('after','cancel',cb)
        cls.app.destroy();cls.fixture.tearDown()
        cls.dialog_patch.stop()
    def setUp(self):
        for dialog in self.dialogs.values():dialog.reset_mock()
    def tearDown(self):
        self.assertEqual([],self.callback_errors)
        for dialog in self.dialogs.values():dialog.assert_not_called()
    def test_overview_and_configuration_render(self):
        for page in ('overview','projects','sources'):
            self.app.navigate(page);self.app.update()
            self.assertEqual(page,self.app.current_page)

    @contextmanager
    def demo_scope(self):
        previous=self.fixture.p.get_meta(DEMO_KEY,'')
        self.fixture.p.set_meta(DEMO_KEY,DEMO_VALUE)
        try:yield
        finally:self.fixture.p.set_meta(DEMO_KEY,previous)

    def test_clean_start_ignores_old_demo_environment(self):
        self.assertTrue(self.clean_start_empty)
        for expected in ('Create project','Open existing project','Open demo project'):
            self.assertIn(expected,self.clean_start_labels)
        for forbidden in ('DEMONSTRATION','FICTIONAL DATA','Demo review','Recent decisions — fictional demonstration'):
            self.assertNotIn(forbidden,self.clean_start_labels)

    def test_demo_project_switch_clears_all_fictional_views(self):
        real_records=self.fixture.p.list_records('all')
        real_events=self.fixture.p.selection_history()
        demo=create_demo_project(self.fixture.root/'separate_training')
        self.app.open_project(demo.folder);self.app.navigate('summary');self.app.update()
        self.assertTrue(self.app.is_demo)
        self.assertIn('Recent decisions — fictional demonstration',labels(self.app))
        self.app.navigate('statistics');self.app.update()
        self.assertTrue(self.app.demo_charts.winfo_exists())
        self.app.open_project(self.fixture.p.folder);self.app.update()
        self.app.navigate('summary');self.app.update()
        self.assertFalse(self.app.is_demo)
        for value in labels(self.app):
            self.assertNotIn('DEMONSTRATION',str(value));self.assertNotIn('FICTIONAL DATA',str(value))
            self.assertNotIn('fictional demonstration',str(value))
        self.assertEqual(real_records,self.fixture.p.list_records('all'))
        self.assertEqual(real_events,self.fixture.p.selection_history())

    def test_demo_cannot_start_online_search_or_retrieval(self):
        with self.demo_scope(),patch('app.ui.messagebox.showinfo') as notice,patch('app.ui.search_and_save') as search:
            self.app._run_api_search()
            self.assertEqual(1,notice.call_count);search.assert_not_called()
        with self.demo_scope(),patch('app.background.messagebox.showinfo') as notice,patch('app.background.retrieve_fulltext') as retrieve:
            self.app._queue_fulltext(self.fixture.ids[0])
            self.assertIn('disabled',self.app.work_status.get());retrieve.assert_not_called()
            self.assertFalse(self.app._fulltext_pending)
    def test_three_font_faces_really_resolve(self):
        from tkinter.font import Font
        from app.typography import FACES
        # macOS normalizes the subfamily to its common name; reject fallback.
        for weight,family in FACES.items():self.assertIn(Font(self.app,family=family,size=14).actual()['family'],{family,'IBM Plex Sans'},weight)
    def test_generic_queries_are_empty_and_not_scientific_defaults(self):
        self.assertTrue(all(not value for value in self.app.api_queries.values()))

    def test_workspace_is_compact_and_english(self):
        from app.theme import COLORS
        self.app.navigate('summary');self.app.update()
        def labels(widget):
            result=[]
            try:result.append(widget.cget('text'))
            except Exception:pass
            for child in widget.winfo_children():result.extend(labels(child))
            return result
        values=labels(self.app)
        self.assertIn('MIRIPS v2 — Screening workspace',values)
        self.assertIn('Current queue',values)
        self.assertIn('Screening queue',values)
        self.assertNotIn('Tu revisión, en un solo lugar',values)
        self.assertEqual('#F7F8F6',COLORS['nav'])
    def test_statistics_are_project_counts_not_a_scoring_page(self):
        self.app.navigate('statistics');self.app.update()
        self.assertEqual('statistics',self.app.current_page)
        self.assertFalse(hasattr(self.app,'_start_results'))
        self.assertNotIn('results',self.app.nav_buttons)

    def test_previous_results_bookmark_opens_statistics_without_changing_decisions(self):
        before=self.fixture.p.selection_history()
        self.fixture.p.set_meta('ui_last_page','results')
        self.app.open_project(self.fixture.p.folder)
        deadline=time.monotonic()+2
        while not self.app._startup_finished and time.monotonic()<deadline:self.app.update()
        self.assertEqual('statistics',self.app.current_page)
        self.assertFalse(hasattr(self.app,'_start_results'))
        self.assertEqual(before,self.fixture.p.selection_history())

    def test_fulltext_reader_has_no_biomarker_form_or_calculation(self):
        from app.fulltext import attach_document
        rid=self.fixture.ids[0]
        source=self.fixture.root/'education.txt'
        source.write_text('Fictional learning-policy report for testing the general document reader.')
        result=attach_document(self.fixture.p.folder,rid,source)
        self.fixture.p.update_fulltext(rid,result.status,result.path,result.source)
        self.app._open_document_reader(self.fixture.p.get_record(rid))
        window=self.app._document_windows[rid]
        window.withdraw();self.app.update()
        try:
            self.assertIn('learning-policy report',window.source.get('1.0','end'))
            self.assertNotIn('Confirm evidence',labels(window))
            self.assertFalse(hasattr(window,'values'))
        finally:window.destroy()
    def test_dialog_cancel_saves_nothing(self):
        before=self.fixture.p.selection_history()
        self.app.navigate('screening');self.app.update()
        _,panel=self.app._review_widgets('screening')
        self.app._save_screen(panel,'EXCLUDE');dialog=self.app._decision_window
        self.assertEqual(dialog.placeholder,dialog.reason.get());dialog.destroy()
        self.assertEqual(before,self.fixture.p.selection_history())

    def test_demo_gallery_all_five_views_without_engine_or_data_writes(self):
        from app.demo_model import VIEWS
        records=self.fixture.p.list_records('all')
        events=self.fixture.p.selection_history()
        with self.demo_scope():
            for page in ('statistics','overview'):
                self.app.navigate(page);self.app.update()
                for view in VIEWS:
                    self.app.demo_charts.show_view(view);self.app.update()
                    self.assertEqual(view,self.app.demo_charts.drawn_scene.view)
                    labels=[i['text'] for i in self.app.demo_charts.drawn_scene.items if i['kind']=='text']
                    self.assertTrue(any('DEMONSTRATION' in t and 'FICTIONAL DATA' in t for t in labels))
            self.app._show_project_overview();self.app.update()
            self.app.navigate('overview');self.app.update()
        self.assertEqual(records,self.fixture.p.list_records('all'))
        self.assertEqual(events,self.fixture.p.selection_history())

    def test_slate_defaults_cover_controls_and_legacy_roles(self):
        import customtkinter as ctk
        from app.theme import COLORS
        self.assertEqual('#5F738C',COLORS['accent'])
        self.assertEqual(COLORS['accent'],COLORS['green'])
        self.assertEqual(COLORS['accent'],COLORS['teal'])
        for control,key in (('CTkCheckBox','fg_color'),('CTkOptionMenu','button_color'),
                            ('CTkProgressBar','progress_color'),('CTkSwitch','progress_color')):
            self.assertEqual(COLORS['accent'],ctk.ThemeManager.theme[control][key])

    def test_mapped_demo_layout_at_minimum_and_default_size(self):
        with self.demo_scope():
            self.app.deiconify()
            try:
                for size in ('980x650','1240x800'):
                    self.app.geometry(size);self.app.navigate('overview')
                    for _ in range(5):self.app.update()
                    gallery=self.app.demo_charts
                    self.assertGreaterEqual(gallery.canvas.winfo_width(),680)
                    self.assertLessEqual(gallery.winfo_rootx()+gallery.winfo_width(),
                                         self.app.winfo_rootx()+self.app.winfo_width())
                    from app.demo_model import VIEWS
                    for view in VIEWS:
                        gallery.show_view(view);self.app.update()
                        width=gallery.canvas.winfo_width()
                        height=int(gallery.canvas.cget('height'))
                        text_boxes=[]
                        for item in gallery.canvas.find_all():
                            if gallery.canvas.type(item)=='text':
                                x1,y1,x2,y2=gallery.canvas.bbox(item)
                                text_boxes.append((x1,y1,x2,y2,gallery.canvas.itemcget(item,'text')))
                                self.assertGreaterEqual(x1,0,(view,size,'left'))
                                self.assertLessEqual(x2,width,(view,size,'right'))
                                self.assertLessEqual(y2,height,(view,size,'bottom'))
                        for i,a in enumerate(text_boxes):
                            for b in text_boxes[i+1:]:
                                overlap=(min(a[2],b[2])-max(a[0],b[0]),min(a[3],b[3])-max(a[1],b[1]))
                                self.assertFalse(overlap[0]>0 and overlap[1]>0,(view,size,a[4],b[4],overlap))
                    self.assertEqual(760,int(gallery.canvas.cget('height')))
                self.assertEqual([],self.callback_errors)
            finally:self.app.withdraw()

    def test_gallery_requires_explicit_demo_mode(self):
        from app.demo_charts import DemoCharts
        with patch.dict(os.environ,{'MIRIPS_DEMO_MODE':'1'}):
            with self.assertRaises(ValueError):DemoCharts(self.app)
