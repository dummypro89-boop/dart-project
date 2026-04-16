from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from dart_stock_discovery.config import load_settings


class ConfigTests(unittest.TestCase):
    def test_load_settings_respects_env_overrides_and_creates_directories(self) -> None:
        with TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            with patch.dict(
                os.environ,
                {
                    "DART_API_KEY": "secret",
                    "DART_CORP_CODE_URL": "https://example.com/corp.xml",
                    "DART_DISCLOSURES_URL": "https://example.com/list.json",
                    "DART_PAGE_COUNT": "77",
                    "LOOKBACK_DAYS": "14",
                    "OVERLAP_DAYS": "2",
                    "CORP_CODE_REFRESH_DAYS": "5",
                    "DART_TIMEOUT_SECONDS": "9",
                },
                clear=False,
            ):
                settings = load_settings(project_root)

                self.assertEqual(settings.api_key, "secret")
                self.assertEqual(settings.corp_code_url, "https://example.com/corp.xml")
                self.assertEqual(settings.disclosures_url, "https://example.com/list.json")
                self.assertEqual(settings.disclosure_page_count, 77)
                self.assertEqual(settings.initial_lookback_days, 14)
                self.assertEqual(settings.overlap_days, 2)
                self.assertEqual(settings.corp_code_refresh_days, 5)
                self.assertEqual(settings.request_timeout_seconds, 9)
                self.assertEqual(settings.data_paths.project_root, project_root)
                self.assertTrue(settings.data_paths.raw_dir.exists())
                self.assertTrue(settings.data_paths.normalized_dir.exists())
                self.assertTrue(settings.data_paths.snapshots_dir.exists())
                self.assertEqual(settings.data_paths.corp_codes_path, project_root / "data/normalized/corp_codes.json")
