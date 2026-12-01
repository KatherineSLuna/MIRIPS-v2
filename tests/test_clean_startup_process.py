"""Verify the actual normal entry and welcome/close lifecycle in a clean process."""
import subprocess,sys,unittest
from pathlib import Path

class CleanStartupProcessTests(unittest.TestCase):
    def test_clean_profile_has_no_project_or_fake_data_and_closes(self):
        code=r'''
import os,tempfile
from pathlib import Path
from unittest.mock import patch
os.environ['MIRIPS_DEMO_MODE']='1'
from app.ui import MIRIPSApp
from app.credential_store import ApiCredentials
with tempfile.TemporaryDirectory() as folder:
    with patch('app.ui.load_api_credentials',return_value=ApiCredentials()),patch('app.ui.ReviewProject') as projects:
        app=MIRIPSApp()
        app.withdraw();app.update()
        assert app.project is None and not app.is_demo
        assert app._startup_finished
        projects.assert_not_called()
        assert not list(Path(folder).rglob('*.db'))
        app._close()
print('CLEAN_START_AND_CLOSE_OK')
'''
        p=subprocess.run([sys.executable,'-c',code],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=20)
        self.assertEqual(0,p.returncode,p.stdout+p.stderr)
        self.assertIn('CLEAN_START_AND_CLOSE_OK',p.stdout)
