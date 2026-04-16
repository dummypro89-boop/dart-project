from __future__ import annotations

from pathlib import Path
import io
import unittest
from zipfile import ZipFile

from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.dart_api import (
    DartApiClient,
    DartApiError,
    _raise_if_xml_error,
    _validate_date_window,
    parse_corp_codes_zip,
)


class FakeJsonDartApiClient(DartApiClient):
    def __init__(self, settings: AppSettings, payload: dict[str, object]):
        super().__init__(settings)
        self.payload = payload
        self.calls: list[dict[str, str]] = []

    def _get_json(self, url: str, params: dict[str, str]) -> dict[str, object]:
        self.calls.append(params)
        return self.payload


class SequencedJsonDartApiClient(DartApiClient):
    def __init__(self, settings: AppSettings, payloads: list[dict[str, object]]):
        super().__init__(settings)
        self.payloads = payloads
        self.calls: list[dict[str, str]] = []

    def _get_json(self, url: str, params: dict[str, str]) -> dict[str, object]:
        self.calls.append(params)
        return self.payloads[len(self.calls) - 1]


class DartApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = AppSettings(
            api_key="secret",
            corp_code_url="https://example.com/corp.xml",
            disclosures_url="https://example.com/list.json",
            disclosure_page_count=100,
            initial_lookback_days=30,
            overlap_days=1,
            corp_code_refresh_days=7,
            request_timeout_seconds=30,
            data_paths=DataPaths(
                project_root=Path("."),
                raw_dir=Path("data/raw"),
                normalized_dir=Path("data/normalized"),
                snapshots_dir=Path("data/snapshots"),
                config_dir=Path("config"),
                corp_codes_path=Path("data/normalized/corp_codes.json"),
                disclosures_path=Path("data/normalized/disclosures.json"),
                classified_disclosures_path=Path("data/normalized/classified_disclosures.json"),
                sync_state_path=Path("data/normalized/sync_state.json"),
                disclosure_rules_path=Path("config/disclosure-rules.yaml"),
                backfill_rules_path=Path("config/backfill-rules.yaml"),
            ),
        )

    def test_parse_corp_codes_zip_extracts_records(self) -> None:
        xml = """
        <result>
          <list>
            <corp_code>00126380</corp_code>
            <corp_name>테스트회사</corp_name>
            <stock_code>005930</stock_code>
            <modify_date>20260413</modify_date>
          </list>
        </result>
        """.strip()

        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("CORPCODE.xml", xml)

        records = parse_corp_codes_zip(buffer.getvalue())

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].corp_code, "00126380")
        self.assertEqual(records[0].stock_code, "005930")

    def test_viewer_url_uses_receipt_number(self) -> None:
        url = DartApiClient.build_viewer_url("20260413000001")
        self.assertEqual(
            url,
            "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260413000001",
        )

    def test_validate_date_window_rejects_invalid_ranges(self) -> None:
        with self.assertRaises(ValueError):
            _validate_date_window("20260413", "20260412", None)
        with self.assertRaises(ValueError):
            _validate_date_window("20260101", "20260415", None)

    def test_validate_date_window_allows_large_range_when_corp_code_present(self) -> None:
        _validate_date_window("20260101", "20260415", "00126380")

    def test_raise_if_xml_error_raises_dart_api_error(self) -> None:
        payload = b"<result><status>014</status><message>file missing</message></result>"
        with self.assertRaises(DartApiError):
            _raise_if_xml_error(payload)

    def test_fetch_disclosure_page_returns_empty_page_for_status_013(self) -> None:
        client = FakeJsonDartApiClient(
            self.settings,
            {
                "status": "013",
                "message": "No data",
            },
        )

        page = client.fetch_disclosure_page(bgn_de="20260401", end_de="20260413")

        self.assertEqual(page.total_count, 0)
        self.assertEqual(page.total_pages, 0)
        self.assertEqual(page.records, [])

    def test_fetch_disclosure_page_raises_for_non_success_status(self) -> None:
        client = FakeJsonDartApiClient(
            self.settings,
            {
                "status": "800",
                "message": "temporary failure",
            },
        )

        with self.assertRaises(DartApiError):
            client.fetch_disclosure_page(bgn_de="20260401", end_de="20260413")

    def test_iter_disclosures_walks_all_pages(self) -> None:
        client = SequencedJsonDartApiClient(
            self.settings,
            [
                {
                    "status": "000",
                    "page_no": 1,
                    "page_count": 1,
                    "total_count": 2,
                    "list": [
                        {
                            "corp_cls": "Y",
                            "corp_code": "00126380",
                            "corp_name": "테스트A",
                            "stock_code": "005930",
                            "report_nm": "사업보고서 (2025.12)",
                            "rcept_no": "20260413000001",
                            "flr_nm": "테스트A",
                            "rcept_dt": "20260413",
                            "rm": "",
                        }
                    ],
                },
                {
                    "status": "000",
                    "page_no": 2,
                    "page_count": 1,
                    "total_count": 2,
                    "list": [
                        {
                            "corp_cls": "K",
                            "corp_code": "00126381",
                            "corp_name": "테스트B",
                            "stock_code": "000660",
                            "report_nm": "분기보고서 (2025.03)",
                            "rcept_no": "20260412000002",
                            "flr_nm": "테스트B",
                            "rcept_dt": "20260412",
                            "rm": "",
                        }
                    ],
                },
            ],
        )

        pages = list(client.iter_disclosures(bgn_de="20260401", end_de="20260413"))

        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0].records[0].receipt_no, "20260413000001")
        self.assertEqual(pages[1].records[0].receipt_no, "20260412000002")
        self.assertEqual([call["page_no"] for call in client.calls], ["1", "2"])
