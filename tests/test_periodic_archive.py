from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dart_stock_discovery.backfill import (
    PeriodicReportArchiver,
    PeriodicReportBackfillPlanner,
    PeriodicReportBackfillSettings,
    infer_reprt_code,
    is_terminal_missing_file_error,
)
from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.storage import write_json


@dataclass
class FakeArchiveApiClient:
    document_payload: bytes = b"document-zip"
    xbrl_payload: bytes = b"xbrl-zip"
    document_fail_receipts: set[str] = field(default_factory=set)

    def download_document_zip(self, receipt_no: str) -> bytes:
        if receipt_no in self.document_fail_receipts:
            raise RuntimeError(f"document missing for {receipt_no}")
        return self.document_payload + receipt_no.encode("utf-8")

    def download_fnltt_xbrl_zip(self, receipt_no: str, reprt_code: str) -> bytes:
        return self.xbrl_payload + receipt_no.encode("utf-8") + reprt_code.encode("utf-8")


class PeriodicArchiveTests(unittest.TestCase):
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
        self.planner = PeriodicReportBackfillPlanner(self.settings, self.backfill_settings)
        self.planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)
        write_json(
            self.backfill_settings.normalized_index_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "corp_code": "00126380",
                    "corp_name": "테스트A",
                    "stock_code": "005930",
                    "report_name": "사업보고서 (2025.12)",
                    "report_family": "annual",
                    "fiscal_year": 2025,
                    "fiscal_month": 12,
                    "receipt_date": "20260413",
                    "source_window_id": "20260114_20260413",
                    "viewer_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260413000001",
                },
                {
                    "receipt_no": "20260412000002",
                    "corp_code": "00126381",
                    "corp_name": "테스트B",
                    "stock_code": "000660",
                    "report_name": "분기보고서 (2025.03)",
                    "report_family": "quarterly",
                    "fiscal_year": 2025,
                    "fiscal_month": 3,
                    "receipt_date": "20260412",
                    "source_window_id": "20260114_20260413",
                    "viewer_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260412000002",
                },
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_infer_reprt_code_maps_report_family(self) -> None:
        self.assertEqual(infer_reprt_code({"report_family": "annual"}), "11011")
        self.assertEqual(infer_reprt_code({"report_family": "semiannual"}), "11012")
        self.assertEqual(infer_reprt_code({"report_family": "quarterly", "fiscal_month": 3}), "11013")
        self.assertEqual(infer_reprt_code({"report_family": "quarterly", "fiscal_month": 9}), "11014")

    def test_archiver_downloads_document_and_xbrl(self) -> None:
        archiver = PeriodicReportArchiver(
            self.settings,
            api_client=FakeArchiveApiClient(),
            backfill_settings=self.backfill_settings,
            planner=self.planner,
        )
        summary = archiver.archive(limit=1, include_xbrl=True)

        self.assertEqual(summary["processed_records"], 1)
        archive_records = self._read_json(self.backfill_settings.document_archive_path)
        self.assertEqual(len(archive_records), 1)
        self.assertTrue(archive_records[0]["document_downloaded"])
        self.assertTrue(archive_records[0]["xbrl_downloaded"])
        self.assertTrue(Path(archive_records[0]["document_path"]).exists())
        self.assertTrue(Path(archive_records[0]["xbrl_path"]).exists())

        state = self._read_json(self.backfill_settings.state_path)
        self.assertEqual(state["windows"][0]["downloaded_document_count"], 1)

    def test_archiver_filters_by_window_id(self) -> None:
        write_json(
            self.backfill_settings.normalized_index_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "corp_code": "00126380",
                    "corp_name": "테스트A",
                    "stock_code": "005930",
                    "report_name": "사업보고서 (2025.12)",
                    "report_family": "annual",
                    "fiscal_year": 2025,
                    "fiscal_month": 12,
                    "receipt_date": "20260413",
                    "source_window_id": "target_window",
                    "viewer_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260413000001",
                },
                {
                    "receipt_no": "20260412000002",
                    "corp_code": "00126381",
                    "corp_name": "테스트B",
                    "stock_code": "000660",
                    "report_name": "분기보고서 (2025.03)",
                    "report_family": "quarterly",
                    "fiscal_year": 2025,
                    "fiscal_month": 3,
                    "receipt_date": "20260412",
                    "source_window_id": "other_window",
                    "viewer_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260412000002",
                },
            ],
        )
        archiver = PeriodicReportArchiver(
            self.settings,
            api_client=FakeArchiveApiClient(),
            backfill_settings=self.backfill_settings,
            planner=self.planner,
        )

        summary = archiver.archive(limit=5, include_xbrl=False, window_id="target_window")

        self.assertEqual(summary["window_id"], "target_window")
        self.assertEqual(summary["processed_records"], 1)
        self.assertEqual(summary["receipts"], ["20260413000001"])

    def test_archiver_skips_xbrl_when_disabled(self) -> None:
        archiver = PeriodicReportArchiver(
            self.settings,
            api_client=FakeArchiveApiClient(),
            backfill_settings=self.backfill_settings,
            planner=self.planner,
        )
        summary = archiver.archive(limit=1, include_xbrl=False)

        self.assertEqual(summary["processed_records"], 1)
        archive_records = self._read_json(self.backfill_settings.document_archive_path)
        self.assertFalse(archive_records[0]["xbrl_requested"])
        self.assertFalse(archive_records[0]["xbrl_downloaded"])

    def test_archiver_records_document_failure_without_stopping_batch(self) -> None:
        archiver = PeriodicReportArchiver(
            self.settings,
            api_client=FakeArchiveApiClient(document_fail_receipts={"20260413000001"}),
            backfill_settings=self.backfill_settings,
            planner=self.planner,
        )
        summary = archiver.archive(limit=2, include_xbrl=True)

        self.assertEqual(summary["attempted_records"], 2)
        self.assertEqual(summary["processed_records"], 2)
        self.assertEqual(summary["successful_records"], 1)
        self.assertEqual(summary["failed_records"], 1)
        self.assertEqual(summary["failed_receipts"], ["20260413000001"])

        archive_records = self._read_json(self.backfill_settings.document_archive_path)
        archive_by_receipt = {record["receipt_no"]: record for record in archive_records}

        failed = archive_by_receipt["20260413000001"]
        self.assertFalse(failed["document_downloaded"])
        self.assertIsNone(failed["document_path"])
        self.assertIn("document missing", failed["document_error"])

        succeeded = archive_by_receipt["20260412000002"]
        self.assertTrue(succeeded["document_downloaded"])
        self.assertTrue(Path(succeeded["document_path"]).exists())

        state = self._read_json(self.backfill_settings.state_path)
        self.assertEqual(state["windows"][0]["downloaded_document_count"], 1)

    def test_terminal_missing_document_error_is_not_retried(self) -> None:
        archiver = PeriodicReportArchiver(
            self.settings,
            api_client=FakeArchiveApiClient(),
            backfill_settings=self.backfill_settings,
            planner=self.planner,
        )
        record = self._read_json(self.backfill_settings.normalized_index_path)[0]
        archived_by_receipt = {
            "20260413000001": {
                "receipt_no": "20260413000001",
                "document_downloaded": False,
                "document_error": "OpenDART error 014: 파일이 존재하지 않습니다.",
                "xbrl_downloaded": False,
                "xbrl_error": None,
            }
        }

        self.assertFalse(archiver._needs_archive(record, archived_by_receipt, include_xbrl=True))

    def test_terminal_missing_xbrl_error_is_not_retried(self) -> None:
        archiver = PeriodicReportArchiver(
            self.settings,
            api_client=FakeArchiveApiClient(),
            backfill_settings=self.backfill_settings,
            planner=self.planner,
        )
        record = self._read_json(self.backfill_settings.normalized_index_path)[0]
        archived_by_receipt = {
            "20260413000001": {
                "receipt_no": "20260413000001",
                "document_downloaded": True,
                "document_error": None,
                "xbrl_downloaded": False,
                "xbrl_error": "OpenDART error 014: 파일이 존재하지 않습니다.",
            }
        }

        self.assertFalse(archiver._needs_archive(record, archived_by_receipt, include_xbrl=True))

    def test_is_terminal_missing_file_error_matches_opendart_014(self) -> None:
        self.assertTrue(is_terminal_missing_file_error("OpenDART error 014: 파일이 존재하지 않습니다."))
        self.assertFalse(is_terminal_missing_file_error("OpenDART error 800: temporary failure"))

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
    def _date(year: int, month: int, day: int):
        from datetime import date

        return date(year, month, day)
