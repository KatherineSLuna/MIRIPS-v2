"""Separate Tk lifecycles; no personal API credentials during tests."""
from pathlib import Path
import json,subprocess,sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
def flatten(suite):
    for test in suite:
        if isinstance(test,unittest.TestSuite):yield from flatten(test)
        else:yield test
if len(sys.argv)==1:
    statuses=[subprocess.call([sys.executable,__file__,phase]) for phase in ('functional','interface')]
    sys.exit(1 if any(statuses) else 0)
phase=sys.argv[1]
if phase not in ('functional','interface'):raise ValueError('Unknown phase')
from app import credential_store
with tempfile.TemporaryDirectory() as folder,patch.object(credential_store,'_credential_path',return_value=Path(folder)/'none'):
    suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'))
    suite=unittest.TestSuite(t for t in flatten(suite) if ('test_new_ui' in t.id())==(phase=='interface'))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
