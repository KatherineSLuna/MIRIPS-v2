"""Mapped reader layout and event-loop responsiveness, bounded by a subprocess."""
import subprocess,sys,unittest
from pathlib import Path

class DocumentLayoutTests(unittest.TestCase):
    def test_mapped_document_reader_keeps_the_event_loop_responsive(self):
        code=r'''
import tempfile,time
from pathlib import Path
from unittest.mock import patch
from app.ui import MIRIPSApp
from app.project import ReviewProject
from app.importer import SourceSpec
from app.fulltext import attach_document
from app.credential_store import ApiCredentials
with tempfile.TemporaryDirectory() as folder,patch('app.ui.load_api_credentials',return_value=ApiCredentials()):
    root=Path(folder);p=ReviewProject.create(root/'review','Fictional education review')
    src=root/'records.csv';src.write_text('Title,Authors\nFictional education policy evaluation,Example author\n')
    p.append_search_batch(*p.prepare_corpus_sources([SourceSpec('Other',src)]))
    rid=p.list_records('all')[0]['record_id']
    text=root/'paper.txt';text.write_text('Fictional full-text content for the general reader. '*50)
    doc=attach_document(p.folder,rid,text);p.update_fulltext(rid,doc.status,doc.path,doc.source)
    app=MIRIPSApp(initial_project=p.folder)
    app.update();app._open_document_reader(p.get_record(rid))
    window=app._document_windows[rid]
    for size in ('1060x760','820x540'):
        window.geometry(size)
        for _ in range(3):app.update()
        assert window.source.winfo_width()>400
        assert window.source.winfo_height()>80
        assert window.source.winfo_rootx()+window.source.winfo_width()<=window.winfo_rootx()+window.winfo_width()
    assert 'Fictional full-text content' in window.source.get('1.0','end')
    window.destroy()
    for callback in app.tk.call('after','info'):app.tk.call('after','cancel',callback)
    app.destroy()
print('DOCUMENT_READER_LAYOUT_OK')
'''
        result=subprocess.run([sys.executable,'-c',code],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=25)
        self.assertEqual(0,result.returncode,result.stdout+result.stderr)
        self.assertIn('DOCUMENT_READER_LAYOUT_OK',result.stdout)
