from __future__ import annotations

from io import StringIO
import contextlib
import json
import unittest
from unittest.mock import patch

from dart_stock_discovery import cli


class CliDispatchTests(unittest.TestCase):
    def _run_main(self, argv: list[str]) -> dict[str, object]:
        with patch("sys.argv", argv):
            output = StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = cli.main()
        self.assertEqual(exit_code, 0)
        return json.loads(output.getvalue())

    @patch("dart_stock_discovery.cli.load_settings", return_value=object())
    @patch("dart_stock_discovery.cli.DisclosureCollector")
    def test_sync_disclosures_dispatches_arguments(self, collector_cls, _load_settings) -> None:
        collector_cls.return_value.sync.return_value = {"ok": True}

        payload = self._run_main(
            [
                "dart-stock-discovery",
                "sync-disclosures",
                "--start-date",
                "20260401",
                "--end-date",
                "20260413",
                "--corp-code",
                "00126380",
                "--last-report-only",
            ]
        )

        collector_cls.assert_called_once_with(_load_settings.return_value)
        collector_cls.return_value.sync.assert_called_once_with(
            start_date="20260401",
            end_date="20260413",
            corp_code="00126380",
            last_report_only=True,
        )
        self.assertEqual(payload, {"ok": True})

    @patch("dart_stock_discovery.cli.load_settings", return_value=object())
    @patch("dart_stock_discovery.cli.PeriodicReportBackfillPlanner")
    def test_plan_periodic_backfill_dispatches_today_and_reset(self, planner_cls, _load_settings) -> None:
        planner = planner_cls.return_value
        planner.ensure_plan.return_value = object()
        planner.summarize_plan.return_value = {"plan_id": "p1"}

        payload = self._run_main(
            [
                "dart-stock-discovery",
                "plan-periodic-backfill",
                "--today",
                "20260413",
                "--reset",
            ]
        )

        planner_cls.assert_called_once_with(_load_settings.return_value)
        planner.ensure_plan.assert_called_once()
        _, kwargs = planner.ensure_plan.call_args
        self.assertEqual(kwargs["today"].strftime("%Y%m%d"), "20260413")
        self.assertTrue(kwargs["reset"])
        planner.summarize_plan.assert_called_once_with(planner.ensure_plan.return_value)
        self.assertEqual(payload, {"plan_id": "p1"})

    @patch("dart_stock_discovery.cli.load_settings", return_value=object())
    @patch("dart_stock_discovery.cli.PeriodicReportArchiver")
    def test_archive_periodic_reports_dispatches_skip_xbrl_and_window(self, archiver_cls, _load_settings) -> None:
        archiver_cls.return_value.archive.return_value = {"processed_records": 1}

        payload = self._run_main(
            [
                "dart-stock-discovery",
                "archive-periodic-reports",
                "--limit",
                "7",
                "--window-id",
                "w1",
                "--skip-xbrl",
            ]
        )

        archiver_cls.assert_called_once_with(_load_settings.return_value)
        archiver_cls.return_value.archive.assert_called_once_with(
            limit=7,
            include_xbrl=False,
            window_id="w1",
        )
        self.assertEqual(payload, {"processed_records": 1})

    @patch("dart_stock_discovery.cli.load_settings", return_value=object())
    @patch("dart_stock_discovery.cli.PeriodicComparisonBuilder")
    def test_compare_periodic_reports_dispatches_filters(self, builder_cls, _load_settings) -> None:
        builder_cls.return_value.build.return_value = {"company_count": 2}

        payload = self._run_main(
            [
                "dart-stock-discovery",
                "compare-periodic-reports",
                "--corp-code",
                "00126380",
                "--limit-companies",
                "3",
            ]
        )

        builder_cls.assert_called_once_with(_load_settings.return_value)
        builder_cls.return_value.build.assert_called_once_with(
            corp_code="00126380",
            limit_companies=3,
        )
        self.assertEqual(payload, {"company_count": 2})
