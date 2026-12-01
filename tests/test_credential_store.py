from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from app.api_clients import ApiCredentials
from app.credential_store import clear_api_credentials, load_api_credentials, save_api_credentials


@unittest.skipUnless(os.name == "nt", "Windows DPAPI is required")
class CredentialStoreTests(unittest.TestCase):
    def test_credentials_round_trip_encrypted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "credentials.dat"
            original = ApiCredentials(
                elsevier_api_key="SECRET-ELSEVIER-KEY",
                elsevier_inst_token="SECRET-INST-TOKEN",
                wos_api_key="SECRET-CLARIVATE-KEY",
            )
            save_api_credentials(original, path)

            encrypted = path.read_bytes()
            self.assertNotIn(b"SECRET-ELSEVIER-KEY", encrypted)
            self.assertNotIn(b"SECRET-CLARIVATE-KEY", encrypted)
            self.assertEqual(original, load_api_credentials(path))

            clear_api_credentials(path)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
