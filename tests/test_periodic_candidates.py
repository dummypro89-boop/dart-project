from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.explainers import PeriodicCandidateBuilder
from dart_stock_discovery.storage import write_json


class PeriodicCandidateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.settings = self._build_settings(self.root)
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config/scoring-weights.yaml").write_text(
            "\n".join(
                [
                    "thresholds:",
                    "  positive_candidate: 35",
                    "  positive_watch: 15",
                    "  neutral_watch_min: -14",
                    "  neutral_watch_max: 14",
                    "  negative_watch: -15",
                    "  negative_candidate: -35",
                    "confidence_requirements:",
                    "  high: 4",
                    "  medium: 2",
                    "  low: 1",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_builder_marks_positive_candidate_with_clear_profitability(self) -> None:
        write_json(
            self.root / "data/normalized/periodic_company_comparisons.json",
            {
                "companies": [
                    {
                        "corp_code": "001",
                        "corp_name": "좋은회사",
                        "stock_code": "111111",
                        "report_groups": [
                            {
                                "report_family": "annual",
                                "entries": [
                                    {
                                        "receipt_no": "20260413000001",
                                        "report_name": "사업보고서 (2025.12)",
                                        "receipt_date": "20260413",
                                        "fiscal_year": 2025,
                                        "fiscal_month": 12,
                                        "viewer_url": "https://example.com/1",
                                        "metrics": {
                                            "revenue": 1000,
                                            "operating_income": 120,
                                            "net_income": 80,
                                            "operating_cash_flow": 150,
                                            "short_term_borrowings": 50,
                                            "debt_ratio": 80.0,
                                            "operating_margin": 12.0,
                                            "total_equity": 500,
                                        },
                                        "delta_vs_previous": {
                                            "revenue": 20.0,
                                            "operating_income": 25.0,
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )

        summary = PeriodicCandidateBuilder(self.settings).build()

        self.assertEqual(summary["company_count"], 1)
        card = summary["cards"][0]
        self.assertEqual(card["label"], "Positive Candidate")
        self.assertGreater(card["net_score"], 0)
        self.assertTrue(card["why"])
        self.assertIn("영업이익이 흑자", " ".join(card["why"]))

    def test_builder_marks_negative_candidate_with_losses_and_leverage(self) -> None:
        write_json(
            self.root / "data/normalized/periodic_company_comparisons.json",
            {
                "companies": [
                    {
                        "corp_code": "002",
                        "corp_name": "나쁜회사",
                        "stock_code": "222222",
                        "report_groups": [
                            {
                                "report_family": "annual",
                                "entries": [
                                    {
                                        "receipt_no": "20260413000002",
                                        "report_name": "사업보고서 (2025.12)",
                                        "receipt_date": "20260413",
                                        "fiscal_year": 2025,
                                        "fiscal_month": 12,
                                        "viewer_url": "https://example.com/2",
                                        "metrics": {
                                            "revenue": 100,
                                            "operating_income": -80,
                                            "net_income": -70,
                                            "operating_cash_flow": -60,
                                            "short_term_borrowings": 120,
                                            "debt_ratio": 500.0,
                                            "operating_margin": -80.0,
                                            "total_equity": -30,
                                        },
                                        "delta_vs_previous": {
                                            "revenue": -25.0,
                                            "operating_income": -40.0,
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )

        summary = PeriodicCandidateBuilder(self.settings).build()

        self.assertEqual(summary["company_count"], 1)
        card = summary["cards"][0]
        self.assertEqual(card["label"], "Negative Candidate")
        self.assertLess(card["net_score"], 0)
        self.assertTrue(card["risk"])
        self.assertIn("영업이익이 적자", " ".join(card["risk"]))

    def test_builder_excludes_spv_like_company(self) -> None:
        write_json(
            self.root / "data/normalized/periodic_company_comparisons.json",
            {
                "companies": [
                    {
                        "corp_code": "003",
                        "corp_name": "테스트유동화전문유한회사",
                        "stock_code": "",
                        "report_groups": [
                            {
                                "report_family": "semiannual",
                                "entries": [
                                    {
                                        "receipt_no": "20260413000003",
                                        "report_name": "반기보고서(유동화전문회사) (2026.02)",
                                        "receipt_date": "20260413",
                                        "fiscal_year": 2026,
                                        "fiscal_month": 2,
                                        "viewer_url": "https://example.com/3",
                                        "metrics": {
                                            "total_assets": 1000,
                                            "total_debts": 1200,
                                            "total_equity": -200,
                                        },
                                        "delta_vs_previous": {},
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )

        summary = PeriodicCandidateBuilder(self.settings).build()

        card = summary["cards"][0]
        self.assertEqual(card["label"], "Excluded")
        self.assertIn("유동화전문회사", card["exclusion_reason"])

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
