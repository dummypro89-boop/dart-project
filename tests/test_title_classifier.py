from __future__ import annotations

import unittest

from dart_stock_discovery.classifiers import TitleClassifier, TitleClassifierRunner
from dart_stock_discovery.classifiers.title_classifier import load_title_classification_rules
from dart_stock_discovery.config import load_settings


class TitleClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        settings = load_settings()
        rules = load_title_classification_rules(settings.data_paths.disclosure_rules_path)
        cls.classifier = TitleClassifier(rules)

    def test_positive_supply_contract_is_high_priority_detail_fetch(self) -> None:
        classified = self.classifier.classify(
            {
                "corp_cls": "K",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "000000",
                "report_name": "단일판매ㆍ공급계약체결",
                "receipt_no": "20260413000001",
                "filed_by": "테스트",
                "receipt_date": "20260413",
                "remarks": "",
            }
        )

        self.assertEqual(classified.signal, "positive")
        self.assertEqual(classified.priority, "high")
        self.assertIn("supply_contract", classified.categories)
        self.assertTrue(classified.needs_detail_fetch)
        self.assertFalse(classified.needs_financial_extract)

    def test_periodic_report_routes_to_financial_extract(self) -> None:
        classified = self.classifier.classify(
            {
                "corp_cls": "Y",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "000000",
                "report_name": "사업보고서 (2025.12)",
                "receipt_no": "20260413000002",
                "filed_by": "테스트",
                "receipt_date": "20260413",
                "remarks": "",
            }
        )

        self.assertEqual(classified.signal, "neutral")
        self.assertEqual(classified.priority, "high")
        self.assertIn("periodic_report", classified.categories)
        self.assertTrue(classified.needs_detail_fetch)
        self.assertTrue(classified.needs_financial_extract)

    def test_audit_report_is_review_not_automatic_negative(self) -> None:
        classified = self.classifier.classify(
            {
                "corp_cls": "Y",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "000000",
                "report_name": "감사보고서 (2025.12)",
                "receipt_no": "20260413000003",
                "filed_by": "테스트",
                "receipt_date": "20260413",
                "remarks": "",
            }
        )

        self.assertEqual(classified.signal, "neutral")
        self.assertEqual(classified.priority, "medium")
        self.assertIn("audit_review", classified.categories)
        self.assertFalse(classified.needs_detail_fetch)
        self.assertFalse(classified.hard_fail_candidate)

    def test_hard_fail_market_status_risk_is_negative(self) -> None:
        classified = self.classifier.classify(
            {
                "corp_cls": "K",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "000000",
                "report_name": "기타시장안내 (상장폐지 관련 이의신청서 접수)",
                "receipt_no": "20260413000004",
                "filed_by": "테스트",
                "receipt_date": "20260413",
                "remarks": "",
            }
        )

        self.assertEqual(classified.signal, "negative")
        self.assertEqual(classified.priority, "high")
        self.assertTrue(classified.hard_fail_candidate)
        self.assertIn("market_status_risk", classified.categories)

    def test_amended_reports_are_normalized(self) -> None:
        classified = self.classifier.classify(
            {
                "corp_cls": "K",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "000000",
                "report_name": "[기재정정]주주총회소집결의 (임시주주총회)",
                "receipt_no": "20260413000005",
                "filed_by": "테스트",
                "receipt_date": "20260413",
                "remarks": "",
            }
        )

        self.assertTrue(classified.is_amended)
        self.assertEqual(classified.report_name_clean, "주주총회소집결의 (임시주주총회)")
        self.assertIn("governance_change", classified.categories)


class TitleClassifierRunnerTests(unittest.TestCase):
    def test_runner_writes_classified_output_and_summary(self) -> None:
        settings = load_settings()
        disclosures = [
            {
                "corp_cls": "K",
                "corp_code": "00126380",
                "corp_name": "테스트",
                "stock_code": "000000",
                "report_name": "단일판매ㆍ공급계약체결",
                "receipt_no": "20260413000001",
                "filed_by": "테스트",
                "receipt_date": "20260413",
                "remarks": "",
            }
        ]
        original_disclosures = settings.data_paths.disclosures_path.read_text(encoding="utf-8") if settings.data_paths.disclosures_path.exists() else None
        original_classified = settings.data_paths.classified_disclosures_path.read_text(encoding="utf-8") if settings.data_paths.classified_disclosures_path.exists() else None
        summary_path = settings.data_paths.snapshots_dir / "classified_disclosures_summary.json"
        original_summary = summary_path.read_text(encoding="utf-8") if summary_path.exists() else None
        try:
            settings.data_paths.disclosures_path.parent.mkdir(parents=True, exist_ok=True)
            settings.data_paths.snapshots_dir.mkdir(parents=True, exist_ok=True)
            settings.data_paths.disclosures_path.write_text(__import__("json").dumps(disclosures, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            summary = TitleClassifierRunner(settings).classify_all()

            self.assertEqual(summary["input_records"], 1)
            self.assertEqual(summary["classified_records"], 1)
            self.assertEqual(summary["detail_fetch_records"], 1)
            self.assertEqual(summary["signals"]["positive"], 1)
            self.assertTrue(settings.data_paths.classified_disclosures_path.exists())
            self.assertTrue(summary_path.exists())
        finally:
            if original_disclosures is None:
                settings.data_paths.disclosures_path.unlink(missing_ok=True)
            else:
                settings.data_paths.disclosures_path.write_text(original_disclosures, encoding="utf-8")
            if original_classified is None:
                settings.data_paths.classified_disclosures_path.unlink(missing_ok=True)
            else:
                settings.data_paths.classified_disclosures_path.write_text(original_classified, encoding="utf-8")
            if original_summary is None:
                summary_path.unlink(missing_ok=True)
            else:
                summary_path.write_text(original_summary, encoding="utf-8")
