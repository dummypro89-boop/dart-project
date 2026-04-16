from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class DataPaths:
    project_root: Path
    raw_dir: Path
    normalized_dir: Path
    snapshots_dir: Path
    config_dir: Path
    corp_codes_path: Path
    disclosures_path: Path
    classified_disclosures_path: Path
    sync_state_path: Path
    disclosure_rules_path: Path
    backfill_rules_path: Path


@dataclass(frozen=True)
class AppSettings:
    api_key: str | None
    corp_code_url: str
    disclosures_url: str
    disclosure_page_count: int
    initial_lookback_days: int
    overlap_days: int
    corp_code_refresh_days: int
    request_timeout_seconds: int
    data_paths: DataPaths


def load_settings(project_root: Path | None = None) -> AppSettings:
    root = project_root or Path(__file__).resolve().parents[2]
    data_root = root / "data"
    config_dir = root / "config"
    raw_dir = data_root / "raw"
    normalized_dir = data_root / "normalized"
    snapshots_dir = data_root / "snapshots"

    for path in (raw_dir, normalized_dir, snapshots_dir):
        path.mkdir(parents=True, exist_ok=True)

    data_paths = DataPaths(
        project_root=root,
        raw_dir=raw_dir,
        normalized_dir=normalized_dir,
        snapshots_dir=snapshots_dir,
        config_dir=config_dir,
        corp_codes_path=normalized_dir / "corp_codes.json",
        disclosures_path=normalized_dir / "disclosures.json",
        classified_disclosures_path=normalized_dir / "classified_disclosures.json",
        sync_state_path=normalized_dir / "sync_state.json",
        disclosure_rules_path=config_dir / "disclosure-rules.yaml",
        backfill_rules_path=config_dir / "backfill-rules.yaml",
    )

    return AppSettings(
        api_key=os.getenv("DART_API_KEY"),
        corp_code_url=os.getenv(
            "DART_CORP_CODE_URL",
            "https://opendart.fss.or.kr/api/corpCode.xml",
        ),
        disclosures_url=os.getenv(
            "DART_DISCLOSURES_URL",
            "https://opendart.fss.or.kr/api/list.json",
        ),
        disclosure_page_count=int(os.getenv("DART_PAGE_COUNT", "100")),
        initial_lookback_days=int(os.getenv("LOOKBACK_DAYS", "30")),
        overlap_days=int(os.getenv("OVERLAP_DAYS", "1")),
        corp_code_refresh_days=int(os.getenv("CORP_CODE_REFRESH_DAYS", "7")),
        request_timeout_seconds=int(os.getenv("DART_TIMEOUT_SECONDS", "30")),
        data_paths=data_paths,
    )
