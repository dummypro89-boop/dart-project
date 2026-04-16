from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dart_stock_discovery.backfill import PeriodicComparisonBuilder, refresh_periodic_index_records
from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.storage import write_json


class PeriodicCompareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.settings = self._build_settings(self.root)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_refresh_periodic_index_marks_latest_version(self) -> None:
        records = [
            {
                "receipt_no": "20260412000001",
                "corp_code": "001",
                "report_family": "annual",
                "fiscal_year": 2025,
                "fiscal_month": 12,
                "statement_scope": "unknown",
                "receipt_date": "20260412",
            },
            {
                "receipt_no": "20260413000002",
                "corp_code": "001",
                "report_family": "annual",
                "fiscal_year": 2025,
                "fiscal_month": 12,
                "statement_scope": "unknown",
                "receipt_date": "20260413",
            },
        ]

        refreshed = refresh_periodic_index_records(records)
        latest = {record["receipt_no"]: record["latest_for_period"] for record in refreshed}

        self.assertFalse(latest["20260412000001"])
        self.assertTrue(latest["20260413000002"])
        self.assertEqual(
            refreshed[0]["logical_report_key"],
            "001::annual::2025::12::unknown",
        )

    def test_comparison_builder_groups_company_and_computes_delta(self) -> None:
        write_json(
            self.root / "data/normalized/periodic_report_index.json",
            refresh_periodic_index_records(
                [
                    {
                        "receipt_no": "20260413000001",
                        "corp_code": "001",
                        "corp_name": "테스트",
                        "stock_code": "111111",
                        "report_name": "사업보고서 (2025.12)",
                        "report_family": "annual",
                        "fiscal_year": 2025,
                        "fiscal_month": 12,
                        "statement_scope": "unknown",
                        "receipt_date": "20260413",
                    },
                    {
                        "receipt_no": "20250413000002",
                        "corp_code": "001",
                        "corp_name": "테스트",
                        "stock_code": "111111",
                        "report_name": "사업보고서 (2024.12)",
                        "report_family": "annual",
                        "fiscal_year": 2024,
                        "fiscal_month": 12,
                        "statement_scope": "unknown",
                        "receipt_date": "20250413",
                    },
                ]
            ),
        )
        write_json(
            self.root / "data/normalized/periodic_financial_snapshots.json",
            [
                {
                    "receipt_no": "20260413000001",
                    "corp_code": "001",
                    "corp_name": "테스트",
                    "stock_code": "111111",
                    "report_name": "사업보고서 (2025.12)",
                    "report_family": "annual",
                    "receipt_date": "20260413",
                    "snapshot_path": "/tmp/2025.json",
                    "viewer_url": "https://example.com/1",
                    "extracted_metrics": {
                        "revenue": 120,
                        "operating_income": 24,
                        "net_income": 12,
                        "operating_cash_flow": 18,
                        "short_term_borrowings": 50,
                        "debt_ratio": 80.0,
                        "operating_margin": 20.0,
                        "net_margin": 10.0,
                    },
                },
                {
                    "receipt_no": "20250413000002",
                    "corp_code": "001",
                    "corp_name": "테스트",
                    "stock_code": "111111",
                    "report_name": "사업보고서 (2024.12)",
                    "report_family": "annual",
                    "receipt_date": "20250413",
                    "snapshot_path": "/tmp/2024.json",
                    "viewer_url": "https://example.com/2",
                    "extracted_metrics": {
                        "revenue": 100,
                        "operating_income": 20,
                        "net_income": 10,
                        "operating_cash_flow": 15,
                        "short_term_borrowings": 40,
                        "debt_ratio": 70.0,
                        "operating_margin": 20.0,
                        "net_margin": 10.0,
                    },
                },
            ],
        )

        summary = PeriodicComparisonBuilder(self.settings).build()

        self.assertEqual(summary["company_count"], 1)
        annual_group = summary["companies"][0]["report_groups"][0]
        self.assertEqual(annual_group["report_family"], "annual")
        self.assertEqual(annual_group["entries"][0]["metrics"]["revenue"], 120)
        self.assertEqual(annual_group["entries"][0]["delta_vs_previous"]["revenue"], 20.0)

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
