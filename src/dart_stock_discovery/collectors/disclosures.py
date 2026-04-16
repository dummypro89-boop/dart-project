from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timedelta

from ..config import AppSettings
from ..dart_api import DartApiClient
from ..models import SyncState
from ..storage import (
    load_sync_state,
    merge_records_by_key,
    read_json,
    save_sync_state,
    write_json,
)


def compute_sync_window(
    *,
    today: date,
    settings: AppSettings,
    sync_state: SyncState,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str, str]:
    if start_date and end_date:
        return start_date, end_date
    if start_date and not end_date:
        return start_date, today.strftime("%Y%m%d")
    if end_date and not start_date:
        raise ValueError("end_date can only be provided with start_date.")

    if sync_state.last_disclosure_date:
        last_date = datetime.strptime(sync_state.last_disclosure_date, "%Y%m%d").date()
        begin = last_date - timedelta(days=settings.overlap_days)
    else:
        begin = today - timedelta(days=settings.initial_lookback_days)

    return begin.strftime("%Y%m%d"), today.strftime("%Y%m%d")


class DisclosureCollector:
    def __init__(self, settings: AppSettings, api_client: DartApiClient | None = None):
        self._settings = settings
        self._api_client = api_client or DartApiClient(settings)

    def sync(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        corp_code: str | None = None,
        last_report_only: bool = False,
    ) -> dict[str, object]:
        sync_state = load_sync_state(self._settings.data_paths.sync_state_path)
        window_start, window_end = compute_sync_window(
            today=date.today(),
            settings=self._settings,
            sync_state=sync_state,
            start_date=start_date,
            end_date=end_date,
        )

        collected_records: list[dict[str, str]] = []
        raw_run_dir = self._settings.data_paths.raw_dir / "disclosures" / f"{window_start}_{window_end}"
        raw_run_dir.mkdir(parents=True, exist_ok=True)

        page_count = 0
        for page in self._api_client.iter_disclosures(
            bgn_de=window_start,
            end_de=window_end,
            corp_code=corp_code,
            last_reprt_at="Y" if last_report_only else "N",
        ):
            page_count += 1
            collected_records.extend(asdict(record) for record in page.records)
            raw_page_path = raw_run_dir / f"page_{page.page_no:04d}.json"
            self._api_client.write_raw_payload(raw_page_path, page.raw_payload)

        existing_records = read_json(self._settings.data_paths.disclosures_path, [])
        merged_records = merge_records_by_key(
            existing_records,
            collected_records,
            key="receipt_no",
            sort_keys=("receipt_date", "receipt_no"),
        )
        write_json(self._settings.data_paths.disclosures_path, merged_records)

        new_state = SyncState(
            last_disclosure_date=window_end,
            last_corp_code_sync_date=sync_state.last_corp_code_sync_date,
        )
        save_sync_state(self._settings.data_paths.sync_state_path, new_state)

        snapshot = {
            "window_start": window_start,
            "window_end": window_end,
            "corp_code": corp_code,
            "last_report_only": last_report_only,
            "fetched_records": len(collected_records),
            "stored_records": len(merged_records),
            "pages": page_count,
        }
        snapshot_name = f"disclosures_{window_start}_{window_end}.json"
        write_json(self._settings.data_paths.snapshots_dir / snapshot_name, snapshot)
        return snapshot
