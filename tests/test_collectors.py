from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from dart_stock_discovery.collectors import CorpCodeCollector, DisclosureCollector
from dart_stock_discovery.config import AppSettings, DataPaths
from dart_stock_discovery.models import DisclosureRecord


@dataclass
class FakeDisclosurePage:
    page_no: int
    records: list[DisclosureRecord]
    raw_payload: dict[str, object]


class FakeDisclosureApiClient:
    def __init__(self, pages: list[FakeDisclosurePage]):
        self.pages = pages
        self.calls: list[dict[str, object]] = []

    def iter_disclosures(self, **kwargs):
        self.calls.append(kwargs)
        return iter(self.pages)

    @staticmethod
    def write_raw_payload(path: Path, payload: dict[str, object]) -> None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class FakeCorpCodeApiClient:
    def __init__(self, zip_bytes: bytes):
        self.zip_bytes = zip_bytes

    def download_corp_codes_zip(self) -> bytes:
        return self.zip_bytes


class CollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.settings = self._build_settings(self.root)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_disclosure_collector_sync_writes_payloads_and_updates_state(self) -> None:
        api_client = FakeDisclosureApiClient(
            [
                FakeDisclosurePage(
                    page_no=1,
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
                        )
                    ],
                    raw_payload={"status": "000", "page_no": 1},
                ),
                FakeDisclosurePage(
                    page_no=2,
                    records=[
                        DisclosureRecord(
                            corp_cls="K",
                            corp_code="00126381",
                            corp_name="테스트B",
                            stock_code="000660",
                            report_name="단일판매ㆍ공급계약체결",
                            receipt_no="20260413000002",
                            filed_by="테스트B",
                            receipt_date="20260413",
                            remarks="",
                        )
                    ],
                    raw_payload={"status": "000", "page_no": 2},
                ),
            ]
        )
        self._write_json(
            self.settings.data_paths.disclosures_path,
            [
                {
                    "corp_cls": "Y",
                    "corp_code": "00126379",
                    "corp_name": "기존회사",
                    "stock_code": "123456",
                    "report_name": "기존공시",
                    "receipt_no": "20260412000000",
                    "filed_by": "기존",
                    "receipt_date": "20260412",
                    "remarks": "",
                }
            ],
        )
        self._write_json(self.settings.data_paths.sync_state_path, {"last_disclosure_date": "20260412"})

        summary = DisclosureCollector(self.settings, api_client=api_client).sync(last_report_only=True)

        self.assertEqual(summary["window_start"], "20260411")
        self.assertEqual(summary["fetched_records"], 2)
        self.assertEqual(summary["stored_records"], 3)
        self.assertEqual(summary["pages"], 2)
        self.assertEqual(api_client.calls[0]["last_reprt_at"], "Y")

        raw_dir = self.settings.data_paths.raw_dir / "disclosures" / f"{summary['window_start']}_{summary['window_end']}"
        self.assertTrue((raw_dir / "page_0001.json").exists())
        self.assertTrue((raw_dir / "page_0002.json").exists())

        disclosures = self._read_json(self.settings.data_paths.disclosures_path)
        self.assertEqual([item["receipt_no"] for item in disclosures], ["20260413000002", "20260413000001", "20260412000000"])

        state = self._read_json(self.settings.data_paths.sync_state_path)
        self.assertEqual(state["last_disclosure_date"], summary["window_end"])

        snapshot_path = self.settings.data_paths.snapshots_dir / f"disclosures_{summary['window_start']}_{summary['window_end']}.json"
        self.assertTrue(snapshot_path.exists())

    def test_corp_code_collector_sync_saves_zip_and_updates_sync_state(self) -> None:
        zip_bytes = self._build_corp_code_zip()
        self._write_json(self.settings.data_paths.sync_state_path, {"last_disclosure_date": "20260412"})

        summary = CorpCodeCollector(self.settings, api_client=FakeCorpCodeApiClient(zip_bytes)).sync()

        self.assertEqual(summary["record_count"], 1)
        self.assertTrue(Path(summary["raw_zip_path"]).exists())
        self.assertTrue(Path(summary["normalized_path"]).exists())

        corp_codes = self._read_json(self.settings.data_paths.corp_codes_path)
        self.assertEqual(corp_codes[0]["corp_code"], "00126380")
        self.assertEqual(corp_codes[0]["stock_code"], "005930")

        state = self._read_json(self.settings.data_paths.sync_state_path)
        self.assertEqual(state["last_disclosure_date"], "20260412")
        self.assertEqual(state["last_corp_code_sync_date"], summary["synced_at"])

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
    def _build_corp_code_zip() -> bytes:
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
        return buffer.getvalue()

    @staticmethod
    def _read_json(path: Path):
        import json

        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, payload) -> None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
