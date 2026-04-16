from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
import io
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .config import AppSettings
from .models import CorpCodeRecord, DisclosureRecord


class DartApiError(RuntimeError):
    """Raised when OpenDART returns an error payload."""


@dataclass(frozen=True)
class DisclosurePage:
    page_no: int
    page_count: int
    total_count: int
    total_pages: int
    records: list[DisclosureRecord]
    raw_payload: dict[str, object]


def parse_corp_codes_zip(zip_bytes: bytes) -> list[CorpCodeRecord]:
    with ZipFile(io.BytesIO(zip_bytes)) as archive:
        xml_name = next(name for name in archive.namelist() if name.endswith(".xml"))
        with archive.open(xml_name) as handle:
            root = ET.fromstring(handle.read())

    records: list[CorpCodeRecord] = []
    for item in root.findall("list"):
        records.append(
            CorpCodeRecord(
                corp_code=(item.findtext("corp_code") or "").strip(),
                corp_name=(item.findtext("corp_name") or "").strip(),
                stock_code=(item.findtext("stock_code") or "").strip(),
                modify_date=(item.findtext("modify_date") or "").strip(),
            )
        )
    return records


class DartApiClient:
    def __init__(self, settings: AppSettings):
        self._settings = settings

    def download_corp_codes_zip(self) -> bytes:
        return self._get_binary(
            self._settings.corp_code_url,
            {"crtfc_key": self._require_api_key()},
        )

    def fetch_corp_codes(self) -> list[CorpCodeRecord]:
        return parse_corp_codes_zip(self.download_corp_codes_zip())

    def download_document_zip(self, receipt_no: str) -> bytes:
        return self._get_binary(
            "https://opendart.fss.or.kr/api/document.xml",
            {
                "crtfc_key": self._require_api_key(),
                "rcept_no": receipt_no,
            },
        )

    def download_fnltt_xbrl_zip(self, receipt_no: str, reprt_code: str) -> bytes:
        return self._get_binary(
            "https://opendart.fss.or.kr/api/fnlttXbrl.xml",
            {
                "crtfc_key": self._require_api_key(),
                "rcept_no": receipt_no,
                "reprt_code": reprt_code,
            },
        )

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
        _validate_date_window(bgn_de, end_de, corp_code)
        payload = self._get_json(
            self._settings.disclosures_url,
            {
                "crtfc_key": self._require_api_key(),
                "bgn_de": bgn_de,
                "end_de": end_de,
                "page_no": str(page_no),
                "page_count": str(page_count or self._settings.disclosure_page_count),
                "last_reprt_at": last_reprt_at,
                **({"corp_code": corp_code} if corp_code else {}),
            },
        )

        status = str(payload.get("status", ""))
        if status == "013":
            return DisclosurePage(
                page_no=page_no,
                page_count=page_count or self._settings.disclosure_page_count,
                total_count=0,
                total_pages=0,
                records=[],
                raw_payload=payload,
            )
        if status != "000":
            raise DartApiError(f"OpenDART error {status}: {payload.get('message', 'unknown error')}")

        total_count = int(payload.get("total_count", 0))
        current_page_count = int(payload.get("page_count", page_count or self._settings.disclosure_page_count))
        total_pages = (total_count + current_page_count - 1) // current_page_count if total_count else 0
        records = [_parse_disclosure_record(item) for item in payload.get("list", [])]
        return DisclosurePage(
            page_no=int(payload.get("page_no", page_no)),
            page_count=current_page_count,
            total_count=total_count,
            total_pages=total_pages,
            records=records,
            raw_payload=payload,
        )

    def iter_disclosures(
        self,
        *,
        bgn_de: str,
        end_de: str,
        corp_code: str | None = None,
        last_reprt_at: str = "N",
    ) -> Iterable[DisclosurePage]:
        first_page = self.fetch_disclosure_page(
            bgn_de=bgn_de,
            end_de=end_de,
            page_no=1,
            corp_code=corp_code,
            last_reprt_at=last_reprt_at,
        )
        yield first_page
        for page_no in range(2, first_page.total_pages + 1):
            yield self.fetch_disclosure_page(
                bgn_de=bgn_de,
                end_de=end_de,
                page_no=page_no,
                corp_code=corp_code,
                last_reprt_at=last_reprt_at,
            )

    @staticmethod
    def build_viewer_url(receipt_no: str) -> str:
        return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt_no}"

    @staticmethod
    def write_raw_payload(path: Path, payload: dict[str, object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _get_json(self, url: str, params: dict[str, str]) -> dict[str, object]:
        query = urlencode(params)
        request_url = f"{url}?{query}"
        with urlopen(request_url, timeout=self._settings.request_timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))

    def _get_binary(self, url: str, params: dict[str, str]) -> bytes:
        query = urlencode(params)
        request_url = f"{url}?{query}"
        with urlopen(request_url, timeout=self._settings.request_timeout_seconds) as response:
            payload = response.read()
        _raise_if_xml_error(payload)
        return payload

    def _require_api_key(self) -> str:
        if not self._settings.api_key:
            raise DartApiError("DART_API_KEY environment variable is required.")
        return self._settings.api_key


def _validate_date_window(bgn_de: str, end_de: str, corp_code: str | None) -> None:
    begin = date.fromisoformat(f"{bgn_de[:4]}-{bgn_de[4:6]}-{bgn_de[6:8]}")
    end = date.fromisoformat(f"{end_de[:4]}-{end_de[4:6]}-{end_de[6:8]}")
    if begin > end:
        raise ValueError("bgn_de must be less than or equal to end_de.")
    if corp_code is None and (end - begin).days > 92:
        raise ValueError("OpenDART list search without corp_code must stay within a three-month window.")


def _parse_disclosure_record(item: object) -> DisclosureRecord:
    payload = item if isinstance(item, dict) else {}
    return DisclosureRecord(
        corp_cls=str(payload.get("corp_cls", "")),
        corp_code=str(payload.get("corp_code", "")),
        corp_name=str(payload.get("corp_name", "")),
        stock_code=str(payload.get("stock_code", "")),
        report_name=str(payload.get("report_nm", "")),
        receipt_no=str(payload.get("rcept_no", "")),
        filed_by=str(payload.get("flr_nm", "")),
        receipt_date=str(payload.get("rcept_dt", "")),
        remarks=str(payload.get("rm", "")),
    )


def _raise_if_xml_error(payload: bytes) -> None:
    stripped = payload.lstrip()
    if not stripped.startswith(b"<"):
        return
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return

    status = (root.findtext("status") or "").strip()
    if not status:
        return
    if status != "000":
        message = (root.findtext("message") or "unknown error").strip()
        raise DartApiError(f"OpenDART error {status}: {message}")
