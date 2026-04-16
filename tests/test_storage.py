from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dart_stock_discovery.models import SyncState
from dart_stock_discovery.storage import (
    load_sync_state,
    merge_records_by_key,
    read_json,
    save_sync_state,
    write_json,
)


class StorageTests(unittest.TestCase):
    def test_merge_records_by_key_deduplicates_and_prefers_new_records(self) -> None:
        existing = [
            {"receipt_no": "1", "receipt_date": "20260411", "report_name": "old"},
            {"receipt_no": "2", "receipt_date": "20260410", "report_name": "keep"},
        ]
        incoming = [
            {"receipt_no": "1", "receipt_date": "20260412", "report_name": "new"},
            {"receipt_no": "3", "receipt_date": "20260413", "report_name": "add"},
        ]

        merged = merge_records_by_key(
            existing,
            incoming,
            key="receipt_no",
            sort_keys=("receipt_date", "receipt_no"),
        )

        self.assertEqual([item["receipt_no"] for item in merged], ["3", "1", "2"])
        self.assertEqual(merged[1]["report_name"], "new")

    def test_read_json_returns_default_when_missing(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.json"
            self.assertEqual(read_json(path, {"ok": True}), {"ok": True})

    def test_write_json_writes_pretty_json_with_trailing_newline(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "data" / "sample.json"
            write_json(path, {"name": "테스트"})

            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.endswith("\n"))
            self.assertEqual(read_json(path, {}), {"name": "테스트"})

    def test_sync_state_round_trip(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sync_state.json"
            save_sync_state(
                path,
                SyncState(
                    last_disclosure_date="20260413",
                    last_corp_code_sync_date="20260412",
                ),
            )

            state = load_sync_state(path)
            self.assertEqual(state.last_disclosure_date, "20260413")
            self.assertEqual(state.last_corp_code_sync_date, "20260412")
