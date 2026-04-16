from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import AppSettings
from ..dart_api import DartApiClient
from ..storage import merge_records_by_key, read_json, write_json
from .periodic_reports import (
    BackfillPlanState,
    PeriodicReportBackfillPlanner,
    PeriodicReportBackfillSettings,
    load_periodic_backfill_settings,
)


REPORT_CODE_BY_FAMILY = {
    "annual": "11011",
    "semiannual": "11012",
}
TERMINAL_OPENDART_MISSING_FILE_PREFIX = "OpenDART error 014"


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_terminal_missing_file_error(error_message: Any) -> bool:
    if not isinstance(error_message, str):
        return False
    return error_message.startswith(TERMINAL_OPENDART_MISSING_FILE_PREFIX)


def infer_reprt_code(report_record: dict[str, Any]) -> str | None:
    report_family = str(report_record.get("report_family") or "")
    if report_family in REPORT_CODE_BY_FAMILY:
        return REPORT_CODE_BY_FAMILY[report_family]

    if report_family != "quarterly":
        return None

    fiscal_month = report_record.get("fiscal_month")
    if fiscal_month is None:
        return None

    try:
        month = int(fiscal_month)
    except (TypeError, ValueError):
        return None

    return "11013" if month <= 6 else "11014"


class PeriodicReportArchiver:
    def __init__(
        self,
        settings: AppSettings,
        api_client: DartApiClient | None = None,
        backfill_settings: PeriodicReportBackfillSettings | None = None,
        planner: PeriodicReportBackfillPlanner | None = None,
    ):
        self._settings = settings
        self._api_client = api_client or DartApiClient(settings)
        self._backfill_settings = backfill_settings or load_periodic_backfill_settings(settings)
        self._planner = planner or PeriodicReportBackfillPlanner(settings, self._backfill_settings)

    def archive(
        self,
        *,
        limit: int = 10,
        include_xbrl: bool = True,
        window_id: str | None = None,
    ) -> dict[str, Any]:
        archived_records = read_json(self._backfill_settings.document_archive_path, [])
        archived_by_receipt = {record["receipt_no"]: record for record in archived_records}
        index_records = read_json(self._backfill_settings.normalized_index_path, [])
        if window_id:
            index_records = [record for record in index_records if record.get("source_window_id") == window_id]

        candidates = [
            record
            for record in index_records
            if self._needs_archive(record, archived_by_receipt, include_xbrl=include_xbrl)
        ][: max(1, limit)]

        archived_batch: list[dict[str, Any]] = []
        for record in candidates:
            archived_batch.append(self._archive_record(record, include_xbrl=include_xbrl))

        if archived_batch:
            merged = merge_records_by_key(
                archived_records,
                archived_batch,
                key="receipt_no",
                sort_keys=("receipt_date", "receipt_no"),
            )
            write_json(self._backfill_settings.document_archive_path, merged)
            self._refresh_window_archive_counts(merged)
        else:
            merged = archived_records

        summary = {
            "requested_limit": limit,
            "attempted_records": len(candidates),
            "processed_records": len(archived_batch),
            "successful_records": sum(1 for record in archived_batch if record.get("document_downloaded")),
            "failed_records": sum(1 for record in archived_batch if not record.get("document_downloaded")),
            "archived_records": len(merged),
            "include_xbrl": include_xbrl,
            "window_id": window_id,
            "receipts": [record["receipt_no"] for record in archived_batch],
            "failed_receipts": [record["receipt_no"] for record in archived_batch if not record.get("document_downloaded")],
        }
        write_json(self._settings.data_paths.snapshots_dir / "periodic_report_archive_summary.json", summary)
        return summary

    def _needs_archive(
        self,
        record: dict[str, Any],
        archived_by_receipt: dict[str, dict[str, Any]],
        *,
        include_xbrl: bool,
    ) -> bool:
        existing = archived_by_receipt.get(str(record.get("receipt_no", "")))
        if not existing:
            return True
        if not existing.get("document_downloaded", False):
            if is_terminal_missing_file_error(existing.get("document_error")):
                return False
            return True
        if include_xbrl and infer_reprt_code(record) and not existing.get("xbrl_downloaded", False):
            if is_terminal_missing_file_error(existing.get("xbrl_error")):
                return False
            return True
        return False

    def _archive_record(self, record: dict[str, Any], *, include_xbrl: bool) -> dict[str, Any]:
        receipt_no = str(record["receipt_no"])
        corp_code = str(record.get("corp_code") or "unknown")
        archive_dir = self._backfill_settings.raw_document_dir / corp_code / receipt_no
        archive_dir.mkdir(parents=True, exist_ok=True)
        reprt_code = infer_reprt_code(record)

        document_path = archive_dir / "document.zip"
        try:
            document_bytes = self._api_client.download_document_zip(receipt_no)
            document_path.write_bytes(document_bytes)
        except Exception as exc:  # noqa: BLE001
            metadata = {
                "receipt_no": receipt_no,
                "corp_code": corp_code,
                "corp_name": record.get("corp_name"),
                "stock_code": record.get("stock_code"),
                "report_name": record.get("report_name"),
                "report_family": record.get("report_family"),
                "reprt_code": reprt_code,
                "receipt_date": record.get("receipt_date"),
                "document_downloaded": False,
                "document_path": None,
                "document_downloaded_at": None,
                "document_error": str(exc),
                "xbrl_requested": False,
                "xbrl_downloaded": False,
                "xbrl_path": None,
                "xbrl_error": None,
                "viewer_url": record.get("viewer_url"),
            }
            write_json(archive_dir / "metadata.json", metadata)
            return metadata

        xbrl_path: str | None = None
        xbrl_downloaded = False
        xbrl_error: str | None = None
        if include_xbrl and reprt_code:
            try:
                xbrl_bytes = self._api_client.download_fnltt_xbrl_zip(receipt_no, reprt_code)
                xbrl_file = archive_dir / "xbrl.zip"
                xbrl_file.write_bytes(xbrl_bytes)
                xbrl_path = str(xbrl_file)
                xbrl_downloaded = True
            except Exception as exc:  # noqa: BLE001
                xbrl_error = str(exc)

        metadata = {
            "receipt_no": receipt_no,
            "corp_code": corp_code,
            "corp_name": record.get("corp_name"),
            "stock_code": record.get("stock_code"),
            "report_name": record.get("report_name"),
            "report_family": record.get("report_family"),
            "reprt_code": reprt_code,
            "receipt_date": record.get("receipt_date"),
            "document_downloaded": True,
            "document_path": str(document_path),
            "document_downloaded_at": _utc_now(),
            "document_error": None,
            "xbrl_requested": bool(include_xbrl and reprt_code),
            "xbrl_downloaded": xbrl_downloaded,
            "xbrl_path": xbrl_path,
            "xbrl_error": xbrl_error,
            "viewer_url": record.get("viewer_url"),
        }
        write_json(archive_dir / "metadata.json", metadata)
        return metadata

    def _refresh_window_archive_counts(self, archived_records: list[dict[str, Any]]) -> None:
        plan = self._planner.load_plan()
        if not plan:
            return

        for window in plan.windows:
            document_count = 0
            xbrl_count = 0
            for record in archived_records:
                receipt_date = str(record.get("receipt_date") or "")
                if not receipt_date:
                    continue
                if window.window_start <= receipt_date <= window.window_end:
                    if record.get("document_downloaded"):
                        document_count += 1
                    if record.get("xbrl_downloaded"):
                        xbrl_count += 1
            window.downloaded_document_count = document_count
            window.downloaded_xbrl_count = xbrl_count

        self._planner.save_plan(plan)
