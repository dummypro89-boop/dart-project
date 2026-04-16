from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from dart_stock_discovery.backfill import PeriodicReportBackfillPlanner, PeriodicReportBackfillSettings, PeriodicReportSnapshotBuilder
from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.parsers import parse_periodic_document_zip
from dart_stock_discovery.storage import write_json


MAIN_XML = """<?xml version="1.0" encoding="utf-8"?>
<DOCUMENT>
<DOCUMENT-NAME ACODE="11011">사업보고서</DOCUMENT-NAME>
<BODY>
<SECTION-1>
<TITLE>I. 회사의 개요</TITLE>
<SECTION-2>
<TITLE>1. 회사의 개요</TITLE>
<P>회사 소개</P>
</SECTION-2>
</SECTION-1>
<SECTION-1>
<TITLE>II. 사업의 내용</TITLE>
<SECTION-2>
<TITLE>1. 사업의 개요</TITLE>
<P>주요 사업 설명</P>
</SECTION-2>
<SECTION-2>
<TITLE>4. 매출 및 수주상황</TITLE>
<TABLE>
<TR><TH>구분</TH><TH>2025년</TH></TR>
<TR><TD>매출액</TD><TD>1,000</TD></TR>
</TABLE>
</SECTION-2>
</SECTION-1>
<SECTION-1>
<TITLE>III. 재무에 관한 사항</TITLE>
<SECTION-2>
<TITLE>1. 요약재무정보</TITLE>
<TABLE>
<TR><TH>과목</TH><TH>제11기</TH></TR>
<TR><TD>자산총계</TD><TD>10,000</TD></TR>
<TR><TD>부채총계</TD><TD>4,000</TD></TR>
<TR><TD>자본총계</TD><TD>6,000</TD></TR>
<TR><TD>매출액</TD><TD>1,000</TD></TR>
<TR><TD>영업이익</TD><TD>120</TD></TR>
<TR><TD>당기순이익</TD><TD>80</TD></TR>
</TABLE>
</SECTION-2>
<SECTION-2>
<TITLE>4. 재무제표</TITLE>
<TABLE>
<TR><TH>과목</TH><TH>제11기</TH></TR>
<TR><TD>단기차입금</TD><TD>500</TD></TR>
<TR><TD>영업활동으로 인한 현금흐름</TD><TD>150</TD></TR>
</TABLE>
</SECTION-2>
</SECTION-1>
</BODY>
</DOCUMENT>
"""

ATTACHMENT_XML = """<?xml version="1.0" encoding="utf-8"?>
<DOCUMENT>
<DOCUMENT-NAME ACODE="00760">감사보고서</DOCUMENT-NAME>
<SUMMARY>
<EXTRACTION ACODE="TOT_ASSETS">10000</EXTRACTION>
<EXTRACTION ACODE="TOT_DEBTS">4000</EXTRACTION>
</SUMMARY>
</DOCUMENT>
"""


class PeriodicDocumentParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.document_zip = self.root / "document.zip"
        with ZipFile(self.document_zip, "w") as archive:
            archive.writestr("20260413000001.xml", MAIN_XML)
            archive.writestr("20260413000001_00760.xml", ATTACHMENT_XML)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_parse_periodic_document_zip_extracts_sections_and_metrics(self) -> None:
        parsed = parse_periodic_document_zip(self.document_zip)

        self.assertEqual(parsed["primary_document_name"], "사업보고서")
        self.assertIn("II. 사업의 내용", parsed["toc_titles"])
        self.assertIn("summary_financial_info", parsed["key_sections"])
        self.assertEqual(parsed["extracted_metrics"]["revenue"], 1000)
        self.assertEqual(parsed["extracted_metrics"]["operating_income"], 120)
        self.assertEqual(parsed["extracted_metrics"]["net_income"], 80)
        self.assertEqual(parsed["extracted_metrics"]["short_term_borrowings"], 500)
        self.assertEqual(parsed["extracted_metrics"]["operating_cash_flow"], 150)
        self.assertEqual(parsed["extracted_metrics"]["debt_ratio"], 66.67)
        self.assertEqual(len(parsed["attachments"]), 2)

    def test_snapshot_builder_writes_snapshot_files(self) -> None:
        settings = self._build_settings(self.root)
        backfill_settings = PeriodicReportBackfillSettings(
            enabled=True,
            lookback_years=1,
            chunk_days=45,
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
        planner = PeriodicReportBackfillPlanner(settings, backfill_settings)
        planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)

        archive_dir = self.root / "data/raw/periodic_reports/00126380/20260413000001"
        archive_dir.mkdir(parents=True, exist_ok=True)
        target_zip = archive_dir / "document.zip"
        target_zip.write_bytes(self.document_zip.read_bytes())
        write_json(
            backfill_settings.document_archive_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "corp_code": "00126380",
                    "corp_name": "테스트",
                    "stock_code": "005930",
                    "report_name": "사업보고서 (2025.12)",
                    "report_family": "annual",
                    "receipt_date": "20260413",
                    "document_downloaded": True,
                    "document_path": str(target_zip),
                    "viewer_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260413000001",
                }
            ],
        )

        summary = PeriodicReportSnapshotBuilder(
            settings,
            backfill_settings=backfill_settings,
            planner=planner,
        ).build(limit=1)

        self.assertEqual(summary["processed_records"], 1)
        snapshots = self._read_json(backfill_settings.snapshot_path)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["extracted_metrics"]["revenue"], 1000)
        self.assertTrue(Path(snapshots[0]["snapshot_path"]).exists())

        archive_records = self._read_json(backfill_settings.document_archive_path)
        self.assertTrue(archive_records[0]["snapshot_generated"])

    def test_snapshot_builder_reconciles_existing_raw_snapshots(self) -> None:
        settings = self._build_settings(self.root)
        backfill_settings = PeriodicReportBackfillSettings(
            enabled=True,
            lookback_years=1,
            chunk_days=45,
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
        planner = PeriodicReportBackfillPlanner(settings, backfill_settings)
        planner.ensure_plan(today=self._date(2026, 4, 13), reset=True)

        archive_dir = self.root / "data/raw/periodic_reports/00126380/20260413000001"
        archive_dir.mkdir(parents=True, exist_ok=True)
        snapshot_path = archive_dir / "snapshot.json"
        write_json(
            snapshot_path,
            {
                "receipt_no": "20260413000001",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "005930",
                "report_name": "사업보고서 (2025.12)",
                "report_family": "annual",
                "receipt_date": "20260413",
                "snapshot_path": str(snapshot_path),
                "snapshot_generated_at": "2026-04-13T00:00:00Z",
                "extracted_metrics": {"revenue": 1000},
            },
        )
        write_json(
            backfill_settings.document_archive_path,
            [
                {
                    "receipt_no": "20260413000001",
                    "corp_code": "00126380",
                    "corp_name": "테스트",
                    "stock_code": "005930",
                    "report_name": "사업보고서 (2025.12)",
                    "report_family": "annual",
                    "receipt_date": "20260413",
                    "document_downloaded": True,
                    "document_path": str(archive_dir / "document.zip"),
                    "viewer_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260413000001",
                }
            ],
        )
        write_json(backfill_settings.snapshot_path, [])

        summary = PeriodicReportSnapshotBuilder(
            settings,
            backfill_settings=backfill_settings,
            planner=planner,
        ).reconcile_aggregate()

        self.assertEqual(summary["recovered_records"], 1)
        snapshots = self._read_json(backfill_settings.snapshot_path)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["receipt_no"], "20260413000001")

        archive_records = self._read_json(backfill_settings.document_archive_path)
        self.assertTrue(archive_records[0]["snapshot_generated"])
        self.assertEqual(archive_records[0]["snapshot_path"], str(snapshot_path))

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
