from __future__ import annotations

from dataclasses import asdict
from datetime import date

from ..config import AppSettings
from ..dart_api import DartApiClient, parse_corp_codes_zip
from ..models import SyncState
from ..storage import load_sync_state, save_sync_state, write_json


class CorpCodeCollector:
    def __init__(self, settings: AppSettings, api_client: DartApiClient | None = None):
        self._settings = settings
        self._api_client = api_client or DartApiClient(settings)

    def sync(self) -> dict[str, object]:
        zip_bytes = self._api_client.download_corp_codes_zip()
        raw_dir = self._settings.data_paths.raw_dir / "corp_codes"
        raw_dir.mkdir(parents=True, exist_ok=True)
        sync_date = date.today().strftime("%Y%m%d")
        raw_zip_path = raw_dir / f"corp_codes_{sync_date}.zip"
        raw_zip_path.write_bytes(zip_bytes)

        records = parse_corp_codes_zip(zip_bytes)
        payload = [asdict(record) for record in records]
        write_json(self._settings.data_paths.corp_codes_path, payload)

        sync_state = load_sync_state(self._settings.data_paths.sync_state_path)
        save_sync_state(
            self._settings.data_paths.sync_state_path,
            SyncState(
                last_disclosure_date=sync_state.last_disclosure_date,
                last_corp_code_sync_date=sync_date,
            ),
        )

        return {
            "synced_at": sync_date,
            "record_count": len(records),
            "raw_zip_path": str(raw_zip_path),
            "normalized_path": str(self._settings.data_paths.corp_codes_path),
        }
