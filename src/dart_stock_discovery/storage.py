from __future__ import annotations

from collections.abc import Iterable
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from .models import SyncState


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(payload, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
        temp_path = Path(tmp.name)
    temp_path.replace(path)


def merge_records_by_key(
    existing_records: Iterable[dict[str, Any]],
    new_records: Iterable[dict[str, Any]],
    *,
    key: str,
    sort_keys: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for record in existing_records:
        merged[str(record[key])] = record
    for record in new_records:
        merged[str(record[key])] = record

    records = list(merged.values())
    if sort_keys:
        records.sort(
            key=lambda item: tuple(str(item.get(sort_key, "")) for sort_key in sort_keys),
            reverse=True,
        )
    return records


def load_sync_state(path: Path) -> SyncState:
    payload = read_json(path, {})
    return SyncState(
        last_disclosure_date=payload.get("last_disclosure_date"),
        last_corp_code_sync_date=payload.get("last_corp_code_sync_date"),
    )


def save_sync_state(path: Path, sync_state: SyncState) -> None:
    write_json(path, sync_state.to_dict())
