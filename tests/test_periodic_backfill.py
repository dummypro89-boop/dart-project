from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dart_stock_discovery.backfill import (
    PeriodicBackfillStateReconciler,
    PeriodicReportBackfillPlanner,
    PeriodicReportBackfillSettings,
    PeriodicReportIndexBackfiller,
    PeriodicReportSnapshotBuilder,
    build_periodic_index_record,
    matches_periodic_report,
)
from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.dart_api import DisclosurePage
from dart_stock_discovery.models import DisclosureRecord


@dataclass
class FakeDartApiClient:
    pages_by_window: dict[tuple[str, str], list[DisclosurePage]]

    def fetch_disclosure_page(
        self,
        *,
        bgn_de: str,
        end_de: str,
        page_no: int = 1,
        page_count: int | None = None,
        corp_code: str | None = None,
        last_reprt_at: str = "N",
    ) -> DisclosurePage:
        pages = self.pages_by_window[(bgn_de, end_de)]
        return pages[page_no - 1]


class PeriodicBackfillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.settings = self._build_settings(self.root)
        self.backfill_settings = PeriodicReportBackfillSettings(
            enabled=True,
            lookback_years=1,
            chunk_days=90,
            process_order="newest_first",
            target_report_keywords=("사업보고서", "반기보고서", "분기보고서"),
            include_amended_reports=True,
            amended_prefix_keywords=("[기재정정]",),
            raw_index_dir=self.root / "data/raw/backfill/periodic_index",
            raw_document_dir=self.root / "data/raw/periodic_reports",
            normalized_index_path=self.root / "data/normalized/periodic_report_index.json",
            document_archive_path=self.root / "data/normalized/periodic_report_documents.json",
            snapshot_path=self.root / "data/normalized/periodic_financial_snapshots.json",
            state_path=self.root / "data/normalized/backfill_state.json",
            sqlite_path=self.root / "data/normalized/dart_archive.sqlite3",
            max_retries_per_window=3,
            retry_backoff_seconds=5,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_planner_generates_newest_first_windows(self) -> None:
        planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        plan = planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)

        self.assertGreaterEqual(len(plan.windows), 5)
        self.assertEqual(plan.windows[0].window_end, "20260413")
        self.assertEqual(plan.windows[0].window_start, "20260114")
        self.assertEqual(plan.windows[-1].window_start, "20250413")

    def test_planner_keeps_existing_plan_when_strategy_unchanged(self) -> None:
        planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        first_plan = planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)
        second_plan = planner.ensure_plan(today=self._date(2026, 4, 14), reset=False)

        self.assertEqual(first_plan.plan_id, second_plan.plan_id)
        self.assertEqual(first_plan.windows[0].window_id, second_plan.windows[0].window_id)

    def test_matches_periodic_report_filters_titles(self) -> None:
        self.assertTrue(matches_periodic_report("사업보고서 (2025.12)", self.backfill_settings))
        self.assertTrue(matches_periodic_report("[기재정정]반기보고서 (2025.06)", self.backfill_settings))
        self.assertFalse(matches_periodic_report("감사보고서 (2025.12)", self.backfill_settings))

    def test_build_periodic_index_record_extracts_period_fields(self) -> None:
        record = build_periodic_index_record(
            DisclosureRecord(
                corp_cls="Y",
                corp_code="00126380",
                corp_name="테스트",
                stock_code="005930",
                report_name="[기재정정]분기보고서 (2025.09)",
                receipt_no="20260413000001",
                filed_by="테스트",
                receipt_date="20260413",
                remarks="",
            )
        )

        self.assertEqual(record["report_family"], "quarterly")
        self.assertEqual(record["fiscal_year"], 2025)
        self.assertEqual(record["fiscal_month"], 9)
        self.assertTrue(record["amended_flag"])

    def test_index_backfiller_processes_window_and_saves_state(self) -> None:
        planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)

        api_client = FakeDartApiClient(
            {
                ("20260114", "20260413"): [
                    DisclosurePage(
                        page_no=1,
                        page_count=100,
                        total_count=2,
                        total_pages=1,
                        records=[
                            DisclosureRecord(
                                corp_cls="Y",
                                corp_code="00126380",
                                corp_name="테스트A",
                                stock_code="005930",
                                report_name="사업보고서 (2025.12)",
                                receipt_no="20260413000001",
                                filed_by="테스트A",
                                receipt_date="20260413",
                                remarks="",
                            ),
                            DisclosureRecord(
                                corp_cls="Y",
                                corp_code="00126381",
                                corp_name="테스트B",
                                stock_code="000660",
                                report_name="감사보고서 (2025.12)",
                                receipt_no="20260413000002",
                                filed_by="테스트B",
                                receipt_date="20260413",
                                remarks="",
                            ),
                        ],
                        raw_payload={"status": "000", "list": []},
                    )
                ]
            }
        )

        backfiller = PeriodicReportIndexBackfiller(
            self.settings,
            api_client=api_client,
            backfill_settings=self.backfill_settings,
            planner=planner,
        )
        summary = backfiller.sync_index(max_windows=1, today=self._date(2026, 4, 13))

        self.assertEqual(len(summary["processed_windows"]), 1)
        self.assertEqual(summary["processed_windows"][0]["status"], "completed")
        self.assertEqual(summary["selected_periodic_total"], 1)
        self.assertEqual(summary["remaining_archive_receipts"], 1)
        self.assertEqual(summary["first_archive_backlog_window"], "20260114_20260413")

        index_records = self._read_json(self.backfill_settings.normalized_index_path)
        self.assertEqual(len(index_records), 1)
        self.assertEqual(index_records[0]["report_family"], "annual")

        state = self._read_json(self.backfill_settings.state_path)
        first_window = state["windows"][0]
        self.assertEqual(first_window["status"], "completed")
        self.assertEqual(first_window["selected_periodic_count"], 1)

    def test_save_window_state_preserves_external_window_counts(self) -> None:
        planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        original_plan = planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)

        disk_plan = planner.load_plan()
        self.assertIsNotNone(disk_plan)
        disk_plan.windows[0].downloaded_document_count = 7
        disk_plan.windows[0].normalized_snapshot_count = 5
        planner.save_plan(disk_plan)

        stale_window = original_plan.windows[0]
        stale_window.status = "in_progress"
        stale_window.page_cursor = 3
        stale_window.fetched_index_count = 200
        stale_window.selected_periodic_count = 4

        planner.save_window_state(stale_window, plan_template=original_plan)

        refreshed_plan = planner.load_plan()
        self.assertIsNotNone(refreshed_plan)
        first_window = refreshed_plan.windows[0]
        self.assertEqual(first_window["status"] if isinstance(first_window, dict) else first_window.status, "in_progress")
        if isinstance(first_window, dict):
            self.assertEqual(first_window["page_cursor"], 3)
            self.assertEqual(first_window["selected_periodic_count"], 4)
            self.assertEqual(first_window["downloaded_document_count"], 7)
            self.assertEqual(first_window["normalized_snapshot_count"], 5)
        else:
            self.assertEqual(first_window.page_cursor, 3)
            self.assertEqual(first_window.selected_periodic_count, 4)
            self.assertEqual(first_window.downloaded_document_count, 7)
            self.assertEqual(first_window.normalized_snapshot_count, 5)

    def test_reconciler_recomputes_archive_and_snapshot_counts(self) -> None:
        planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)
        self._write_json(
            self.backfill_settings.normalized_index_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "source_window_id": "20260114_20260413",
                },
                {
                    "receipt_no": "20260412000002",
                    "source_window_id": "20260114_20260413",
                },
            ],
        )

        self._write_json(
            self.backfill_settings.document_archive_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "receipt_date": "20260413",
                    "document_downloaded": True,
                    "xbrl_downloaded": True,
                },
                {
                    "receipt_no": "20260412000002",
                    "receipt_date": "20260412",
                    "document_downloaded": True,
                    "xbrl_downloaded": False,
                },
            ],
        )
        self._write_json(
            self.backfill_settings.snapshot_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "receipt_date": "20260413",
                },
                {
                    "receipt_no": "20260412000002",
                    "receipt_date": "20260412",
                },
            ],
        )

        summary = PeriodicBackfillStateReconciler(
            self.settings,
            backfill_settings=self.backfill_settings,
            planner=planner,
        ).reconcile()

        self.assertTrue(summary["reconciled"])
        self.assertEqual(summary["selected_periodic_total"], 2)
        self.assertEqual(summary["downloaded_document_total"], 2)
        self.assertEqual(summary["normalized_snapshot_total"], 2)
        self.assertEqual(summary["remaining_archive_receipts"], 0)
        self.assertEqual(summary["remaining_snapshot_receipts"], 0)
        state = self._read_json(self.backfill_settings.state_path)
        first_window = state["windows"][0]
        self.assertEqual(first_window["selected_periodic_count"], 2)
        self.assertEqual(first_window["downloaded_document_count"], 2)
        self.assertEqual(first_window["downloaded_xbrl_count"], 1)
        self.assertEqual(first_window["normalized_snapshot_count"], 2)

    def test_reconciler_counts_terminal_missing_documents_as_non_retryable(self) -> None:
        planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)
        self._write_json(
            self.backfill_settings.normalized_index_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "source_window_id": "20260114_20260413",
                },
                {
                    "receipt_no": "20260412000002",
                    "source_window_id": "20260114_20260413",
                },
            ],
        )
        self._write_json(
            self.backfill_settings.document_archive_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "receipt_date": "20260413",
                    "document_downloaded": True,
                    "xbrl_downloaded": False,
                },
                {
                    "receipt_no": "20260412000002",
                    "receipt_date": "20260412",
                    "document_downloaded": False,
                    "document_error": "OpenDART error 014: 파일이 존재하지 않습니다.",
                    "xbrl_downloaded": False,
                },
            ],
        )
        self._write_json(
            self.backfill_settings.snapshot_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "receipt_date": "20260413",
                }
            ],
        )

        summary = PeriodicBackfillStateReconciler(
            self.settings,
            backfill_settings=self.backfill_settings,
            planner=planner,
        ).reconcile()

        self.assertEqual(summary["terminal_missing_document_total"], 1)
        self.assertEqual(summary["remaining_archive_receipts"], 0)
        self.assertEqual(summary["remaining_snapshot_receipts"], 0)

    def test_snapshot_reconcile_recovers_missing_raw_snapshots(self) -> None:
        archive_path = self.backfill_settings.raw_document_dir / "2026" / "corp" / "20260413000001"
        archive_path.mkdir(parents=True, exist_ok=True)
        snapshot_path = archive_path / "snapshot.json"
        snapshot_path.write_text(
            """
{
  "receipt_no": "20260413000001",
  "receipt_date": "20260413",
  "snapshot_path": "raw/snapshot.json",
  "snapshot_generated_at": "2026-04-13T00:00:00Z"
}
""".strip()
            + "\n",
            encoding="utf-8",
        )

        self._write_json(
            self.backfill_settings.document_archive_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "receipt_date": "20260413",
                    "document_downloaded": True,
                }
            ],
        )
        self._write_json(self.backfill_settings.snapshot_path, [])

        summary = PeriodicReportSnapshotBuilder(
            self.settings,
            backfill_settings=self.backfill_settings,
        ).reconcile_aggregate()

        self.assertEqual(summary["raw_snapshot_records"], 1)
        self.assertEqual(summary["recovered_records"], 1)

        snapshots = self._read_json(self.backfill_settings.snapshot_path)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["receipt_no"], "20260413000001")

        archive_records = self._read_json(self.backfill_settings.document_archive_path)
        self.assertTrue(archive_records[0]["snapshot_generated"])
        self.assertEqual(archive_records[0]["snapshot_path"], "raw/snapshot.json")

    def _build_settings(self, root: Path) -> AppSettings:
        data_paths = DataPaths(
            project_root=root,
            raw_dir=root / "data/raw",
            normalized_dir=root / "data/normalized",
            snapshots_dir=root / "data/snapshots",
            config_dir=root / "config",
            corp_codes_path=root / "data/normalized/corp_codes.json",
            disclosures_path=root / "data/normalized/disclosures.json",
            classified_disclosures_path=root / "data/normalized/classified_disclosures.json",
            sync_state_path=root / "data/normalized/sync_state.json",
            disclosure_rules_path=root / "config/disclosure-rules.yaml",
            backfill_rules_path=root / "config/backfill-rules.yaml",
        )
        for path in (data_paths.raw_dir, data_paths.normalized_dir, data_paths.snapshots_dir, data_paths.config_dir):
            path.mkdir(parents=True, exist_ok=True)
        return AppSettings(
            api_key=None,
            corp_code_url="",
            disclosures_url="",
            disclosure_page_count=100,
            initial_lookback_days=30,
            overlap_days=1,
            corp_code_refresh_days=7,
            request_timeout_seconds=30,
            data_paths=data_paths,
        )

    @staticmethod
    def _read_json(path: Path):
        import json

        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, payload):
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _date(year: int, month: int, day: int):
        from datetime import date

        return date(year, month, day)
