from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import json
from typing import Any

from ..config import AppSettings
from ..parsers import parse_periodic_document_zip
from ..storage import merge_records_by_key, read_json, write_json
from .periodic_reports import (
    PeriodicReportBackfillPlanner,
    PeriodicReportBackfillSettings,
    load_periodic_backfill_settings,
)


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class PeriodicReportSnapshotBuilder:
    def __init__(
        self,
        settings: AppSettings,
        backfill_settings: PeriodicReportBackfillSettings | None = None,
        planner: PeriodicReportBackfillPlanner | None = None,
    ):
        self._settings = settings
        self._backfill_settings = backfill_settings or load_periodic_backfill_settings(settings)
        self._planner = planner or PeriodicReportBackfillPlanner(settings, self._backfill_settings)

    def build(self, *, limit: int = 10) -> dict[str, Any]:
        reconcile_summary = self.reconcile_aggregate()
        archive_records = read_json(self._backfill_settings.document_archive_path, [])
        snapshot_records = read_json(self._backfill_settings.snapshot_path, [])
        snapshot_by_receipt = {record["receipt_no"]: record for record in snapshot_records}
        index_records = read_json(self._backfill_settings.normalized_index_path, [])
        index_by_receipt = {record["receipt_no"]: record for record in index_records}

        candidates = [
            record
            for record in archive_records
            if record.get("document_downloaded") and self._needs_snapshot(record, snapshot_by_receipt)
        ][: max(1, limit)]

        built_snapshots: list[dict[str, Any]] = []
        updated_archive_records: list[dict[str, Any]] = []
        for archive_record in archive_records:
            receipt_no = archive_record["receipt_no"]
            matching = next((item for item in candidates if item["receipt_no"] == receipt_no), None)
            if matching is None:
                updated_archive_records.append(archive_record)
                continue

            snapshot = self._build_snapshot(matching, index_by_receipt.get(receipt_no))
            built_snapshots.append(snapshot)
            updated_archive_records.append(
                {
                    **archive_record,
                    "snapshot_generated": True,
                    "snapshot_path": snapshot["snapshot_path"],
                    "snapshot_generated_at": snapshot["snapshot_generated_at"],
                }
            )

        if built_snapshots:
            merged_snapshots = merge_records_by_key(
                snapshot_records,
                built_snapshots,
                key="receipt_no",
                sort_keys=("receipt_date", "receipt_no"),
            )
            write_json(self._backfill_settings.snapshot_path, merged_snapshots)
            write_json(self._backfill_settings.document_archive_path, updated_archive_records)
            self._refresh_window_snapshot_counts(merged_snapshots)
        else:
            merged_snapshots = snapshot_records

        summary = {
            "requested_limit": limit,
            "processed_records": len(built_snapshots),
            "snapshot_records": len(merged_snapshots),
            "recovered_records": reconcile_summary["recovered_records"],
            "receipts": [record["receipt_no"] for record in built_snapshots],
        }
        write_json(self._settings.data_paths.snapshots_dir / "periodic_report_snapshot_summary.json", summary)
        return summary

    def reconcile_aggregate(self) -> dict[str, Any]:
        archive_records = read_json(self._backfill_settings.document_archive_path, [])
        snapshot_records = read_json(self._backfill_settings.snapshot_path, [])
        snapshot_by_receipt = {record["receipt_no"]: record for record in snapshot_records}

        raw_snapshot_records = 0
        new_snapshot_records: list[dict[str, Any]] = []
        for snapshot in self._iter_raw_snapshots():
            raw_snapshot_records += 1
            receipt_no = snapshot["receipt_no"]
            if receipt_no in snapshot_by_receipt:
                continue
            snapshot_by_receipt[receipt_no] = snapshot
            new_snapshot_records.append(snapshot)

        if new_snapshot_records:
            merged_snapshots = merge_records_by_key(
                snapshot_records,
                new_snapshot_records,
                key="receipt_no",
                sort_keys=("receipt_date", "receipt_no"),
            )
        else:
            merged_snapshots = snapshot_records

        updated_archive_records: list[dict[str, Any]] = []
        archive_updates = 0
        for archive_record in archive_records:
            snapshot = snapshot_by_receipt.get(str(archive_record.get("receipt_no", "")))
            if snapshot is None:
                updated_archive_records.append(archive_record)
                continue

            next_record = {
                **archive_record,
                "snapshot_generated": True,
                "snapshot_path": snapshot["snapshot_path"],
                "snapshot_generated_at": snapshot.get("snapshot_generated_at"),
            }
            if next_record != archive_record:
                archive_updates += 1
            updated_archive_records.append(next_record)

        if new_snapshot_records:
            write_json(self._backfill_settings.snapshot_path, merged_snapshots)
        if archive_updates:
            write_json(self._backfill_settings.document_archive_path, updated_archive_records)
        if new_snapshot_records or archive_updates:
            self._refresh_window_snapshot_counts(merged_snapshots)

        summary = {
            "raw_snapshot_records": raw_snapshot_records,
            "recovered_records": len(new_snapshot_records),
            "snapshot_records": len(merged_snapshots),
            "archive_updates": archive_updates,
        }
        write_json(
            self._settings.data_paths.snapshots_dir / "periodic_snapshot_reconcile_summary.json",
            summary,
        )
        return summary

    @staticmethod
    def _needs_snapshot(archive_record: dict[str, Any], snapshot_by_receipt: dict[str, dict[str, Any]]) -> bool:
        receipt_no = str(archive_record.get("receipt_no", ""))
        existing = snapshot_by_receipt.get(receipt_no)
        if not existing:
            return True
        return not Path(str(existing.get("snapshot_path", ""))).exists()

    def _build_snapshot(self, archive_record: dict[str, Any], index_record: dict[str, Any] | None) -> dict[str, Any]:
        document_path = Path(str(archive_record["document_path"]))
        parsed = parse_periodic_document_zip(document_path)
        snapshot_path = document_path.parent / "snapshot.json"

        snapshot = {
            "receipt_no": archive_record["receipt_no"],
            "corp_code": archive_record.get("corp_code"),
            "corp_name": archive_record.get("corp_name"),
            "stock_code": archive_record.get("stock_code"),
            "report_name": archive_record.get("report_name"),
            "report_family": archive_record.get("report_family"),
            "receipt_date": archive_record.get("receipt_date"),
            "reprt_code": archive_record.get("reprt_code"),
            "fiscal_year": index_record.get("fiscal_year") if index_record else None,
            "fiscal_month": index_record.get("fiscal_month") if index_record else None,
            "logical_report_key": index_record.get("logical_report_key") if index_record else None,
            "latest_for_period": index_record.get("latest_for_period") if index_record else None,
            "statement_scope": index_record.get("statement_scope") if index_record else None,
            "document_path": archive_record.get("document_path"),
            "viewer_url": archive_record.get("viewer_url"),
            "toc_titles": parsed["toc_titles"],
            "key_sections": parsed["key_sections"],
            "attachments": parsed["attachments"],
            "extracted_metrics": parsed["extracted_metrics"],
            "snapshot_path": str(snapshot_path),
            "snapshot_generated_at": _utc_now(),
        }
        write_json(snapshot_path, snapshot)
        return snapshot

    def _refresh_window_snapshot_counts(self, snapshots: list[dict[str, Any]]) -> None:
        plan = self._planner.load_plan()
        if not plan:
            return

        for window in plan.windows:
            count = 0
            for snapshot in snapshots:
                receipt_date = str(snapshot.get("receipt_date") or "")
                if receipt_date and window.window_start <= receipt_date <= window.window_end:
                    count += 1
            window.normalized_snapshot_count = count

        self._planner.save_plan(plan)

    def _iter_raw_snapshots(self):
        for snapshot_path in sorted(self._backfill_settings.raw_document_dir.rglob("snapshot.json"), reverse=True):
            try:
                payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if "receipt_no" not in payload:
                continue
            yield payload

    def _load_raw_snapshots(self) -> list[dict[str, Any]]:
        return list(self._iter_raw_snapshots())
