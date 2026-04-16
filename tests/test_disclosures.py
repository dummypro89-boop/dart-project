from __future__ import annotations

from datetime import date
import unittest

from dart_stock_discovery.collectors.disclosures import compute_sync_window
from dart_stock_discovery.config import load_settings
from dart_stock_discovery.models import SyncState


class DisclosureWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = load_settings()

    def test_uses_initial_lookback_when_no_state_exists(self) -> None:
        start_date, end_date = compute_sync_window(
            today=date(2026, 4, 13),
            settings=self.settings,
            sync_state=SyncState(),
        )

        self.assertEqual(start_date, "20260314")
        self.assertEqual(end_date, "20260413")

    def test_applies_overlap_for_incremental_sync(self) -> None:
        start_date, end_date = compute_sync_window(
            today=date(2026, 4, 13),
            settings=self.settings,
            sync_state=SyncState(last_disclosure_date="20260412"),
        )

        self.assertEqual(start_date, "20260411")
        self.assertEqual(end_date, "20260413")

    def test_requires_start_date_when_end_date_is_set(self) -> None:
        with self.assertRaises(ValueError):
            compute_sync_window(
                today=date(2026, 4, 13),
                settings=self.settings,
                sync_state=SyncState(),
                end_date="20260413",
            )
