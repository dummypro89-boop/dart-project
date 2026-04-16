from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.reports import PeriodicDailyReportBuilder
from dart_stock_discovery.storage import write_json


class PeriodicDailyReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.settings = self._build_settings(self.root)
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config/report-rules.yaml").write_text(
            "\n".join(
                [
                    "daily_report:",
                    "  sections:",
                    "    - today_new_candidates",
                    "    - newly_negative_candidates",
                    "    - tracked_updates",
                    "    - excluded_companies",
                    "  max_items_per_section: 20",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_builder_writes_json_and_markdown_reports(self) -> None:
        write_json(
            self.root / "data/normalized/periodic_candidate_cards.json",
            {
                "cards": [
                    {
                        "company_name": "좋은회사",
                        "stock_code": "111111",
                        "label": "Positive Candidate",
                        "net_score": 40,
                        "upside_score": 50,
                        "downside_score": 10,
                        "confidence": "High",
                        "one_line_summary": "긍정 요약",
                        "why": ["이익 흑자", "현금흐름 양호"],
                        "risk": ["추가 분기 확인 필요"],
                        "key_disclosures": [
                            {
                                "receipt_date": "20260413",
                                "report_name": "사업보고서 (2025.12)",
                                "report_family": "annual",
                            }
                        ],
                        "exclusion_reason": None,
                    },
                    {
                        "company_name": "나쁜회사",
                        "stock_code": "222222",
                        "label": "Negative Candidate",
                        "net_score": -40,
                        "upside_score": 0,
                        "downside_score": 40,
                        "confidence": "High",
                        "one_line_summary": "부정 요약",
                        "why": ["근거 부족"],
                        "risk": ["영업적자"],
                        "key_disclosures": [],
                        "exclusion_reason": None,
                    },
                    {
                        "company_name": "제외회사",
                        "stock_code": "",
                        "label": "Excluded",
                        "net_score": -10,
                        "upside_score": 0,
                        "downside_score": 10,
                        "confidence": "Low",
                        "one_line_summary": "제외 요약",
                        "why": ["제외"],
                        "risk": ["SPV"],
                        "key_disclosures": [],
                        "exclusion_reason": "SPV 제외",
                    },
                ]
            },
        )

        summary = PeriodicDailyReportBuilder(self.settings).build()

        self.assertEqual(summary["company_count"], 3)
        self.assertEqual(summary["label_counts"]["Positive Candidate"], 1)
        self.assertTrue(Path(summary["json_path"]).exists())
        self.assertTrue(Path(summary["markdown_path"]).exists())

        markdown = Path(summary["markdown_path"]).read_text(encoding="utf-8")
        self.assertIn("오늘의 신규 후보", markdown)
        self.assertIn("좋은회사", markdown)
        self.assertIn("제외 종목 목록", markdown)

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
