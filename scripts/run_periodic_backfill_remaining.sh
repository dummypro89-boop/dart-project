#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_PATH="$ROOT_DIR/data/normalized/backfill_state.json"

export PYTHONPATH="$ROOT_DIR/src"

if [[ -z "${DART_API_KEY:-}" && -f "$ROOT_DIR/.env" ]]; then
  export DART_API_KEY="$(sed -n 's/^DART_API_KEY=//p' "$ROOT_DIR/.env" | head -n 1)"
fi

if [[ -z "${DART_API_KEY:-}" ]]; then
  echo "DART_API_KEY is not set." >&2
  exit 1
fi

ARCHIVE_LIMIT="${ARCHIVE_LIMIT:-80}"
SNAPSHOT_LIMIT="${SNAPSHOT_LIMIT:-100}"
MAX_SNAPSHOT_ATTEMPTS="${MAX_SNAPSHOT_ATTEMPTS:-10}"
MAX_WINDOWS="${MAX_WINDOWS:-0}"
processed_windows=0

next_resumable_window() {
  python3 - "$STATE_PATH" <<'PY'
import json
import sys
from pathlib import Path

state = json.loads(Path(sys.argv[1]).read_text())
for window in state.get("windows", []):
    if window.get("status") in {"pending", "in_progress", "failed"}:
        print(window["window_id"])
        break
PY
}

window_counts() {
  python3 - "$STATE_PATH" "$1" <<'PY'
import json
import sys
from pathlib import Path

state = json.loads(Path(sys.argv[1]).read_text())
window_id = sys.argv[2]
for window in state.get("windows", []):
    if window.get("window_id") == window_id:
        print(
            window.get("status", ""),
            window.get("downloaded_document_count", 0),
            window.get("normalized_snapshot_count", 0),
            window.get("selected_periodic_count", 0),
        )
        break
PY
}

next_snapshot_gap_window() {
  python3 - "$STATE_PATH" <<'PY'
import json
import sys
from pathlib import Path

state = json.loads(Path(sys.argv[1]).read_text())
for window in state.get("windows", []):
    downloaded = int(window.get("downloaded_document_count", 0) or 0)
    snapshots = int(window.get("normalized_snapshot_count", 0) or 0)
    if downloaded > snapshots:
        print(window["window_id"])
        break
PY
}

next_archive_gap_window() {
  python3 - "$STATE_PATH" "$ROOT_DIR/data/normalized/periodic_report_index.json" "$ROOT_DIR/data/normalized/periodic_report_documents.json" <<'PY'
import json
import sys
from pathlib import Path

TERMINAL_OPENDART_MISSING_FILE_PREFIX = "OpenDART error 014"

state = json.loads(Path(sys.argv[1]).read_text())
index_path = Path(sys.argv[2])
archive_path = Path(sys.argv[3])

index_records = json.loads(index_path.read_text()) if index_path.exists() else []
archive_records = json.loads(archive_path.read_text()) if archive_path.exists() else []
archive_by_receipt = {str(record.get("receipt_no", "")): record for record in archive_records}


def is_terminal_missing_file_error(error_message):
    return isinstance(error_message, str) and error_message.startswith(TERMINAL_OPENDART_MISSING_FILE_PREFIX)


for window in state.get("windows", []):
    window_id = window.get("window_id")
    if not window_id:
        continue
    for record in index_records:
        if record.get("source_window_id") != window_id:
            continue
        existing = archive_by_receipt.get(str(record.get("receipt_no", "")))
        if not existing:
            print(window_id)
            raise SystemExit
        if not existing.get("document_downloaded", False) and not is_terminal_missing_file_error(existing.get("document_error")):
            print(window_id)
            raise SystemExit
PY
}

run_cmd() {
  echo "+ $*"
  "$@"
}

catch_up_snapshot_window() {
  local window_id="$1"
  local snapshot_attempts=0

  while true; do
    read -r status downloaded snapshots selected <<<"$(window_counts "$window_id")"

    if [[ "$downloaded" -eq 0 || "$snapshots" -ge "$downloaded" ]]; then
      break
    fi

    snapshot_attempts=$((snapshot_attempts + 1))
    if [[ "$snapshot_attempts" -gt "$MAX_SNAPSHOT_ATTEMPTS" ]]; then
      echo "Snapshot catch-up did not finish for $window_id after $MAX_SNAPSHOT_ATTEMPTS attempts." >&2
      exit 1
    fi

    echo "==> Snapshot catch-up for $window_id ($snapshots/$downloaded, selected=$selected)"
    run_cmd python3 -m dart_stock_discovery snapshot-periodic-reports --limit "$SNAPSHOT_LIMIT"
    run_cmd python3 -m dart_stock_discovery reconcile-periodic-backfill-state
  done
}

while true; do
  backlog_window="$(next_snapshot_gap_window)"
  if [[ -n "$backlog_window" ]]; then
    echo "==> Resuming snapshot backlog for $backlog_window"
    catch_up_snapshot_window "$backlog_window"
    continue
  fi

  archive_backlog_window="$(next_archive_gap_window)"
  if [[ -n "$archive_backlog_window" ]]; then
    echo "==> Resuming archive backlog for $archive_backlog_window"
    run_cmd python3 -m dart_stock_discovery archive-periodic-reports --window-id "$archive_backlog_window" --limit "$ARCHIVE_LIMIT" --skip-xbrl
    run_cmd python3 -m dart_stock_discovery reconcile-periodic-backfill-state
    catch_up_snapshot_window "$archive_backlog_window"
    continue
  fi

  window_id="$(next_resumable_window)"

  if [[ -z "$window_id" ]]; then
    echo "No resumable windows remain."
    break
  fi

  if [[ "$MAX_WINDOWS" -gt 0 && "$processed_windows" -ge "$MAX_WINDOWS" ]]; then
    echo "Reached MAX_WINDOWS=$MAX_WINDOWS."
    break
  fi

  echo "==> Processing window $window_id"
  run_cmd python3 -m dart_stock_discovery sync-periodic-index --max-windows 1
  run_cmd python3 -m dart_stock_discovery archive-periodic-reports --window-id "$window_id" --limit "$ARCHIVE_LIMIT"
  run_cmd python3 -m dart_stock_discovery reconcile-periodic-backfill-state
  catch_up_snapshot_window "$window_id"

  run_cmd python3 -m dart_stock_discovery compare-periodic-reports
  run_cmd python3 -m dart_stock_discovery reconcile-periodic-backfill-state
  run_cmd python3 -m dart_stock_discovery build-periodic-candidates
  run_cmd python3 -m dart_stock_discovery build-periodic-daily-report

  processed_windows=$((processed_windows + 1))
done

run_cmd python3 -m dart_stock_discovery compare-periodic-reports
run_cmd python3 -m dart_stock_discovery reconcile-periodic-backfill-state
run_cmd python3 -m dart_stock_discovery build-periodic-candidates
run_cmd python3 -m dart_stock_discovery build-periodic-daily-report

python3 - "$ROOT_DIR/data/normalized" <<'PY'
import json
import sys
from pathlib import Path

base = Path(sys.argv[1])
TERMINAL_OPENDART_MISSING_FILE_PREFIX = "OpenDART error 014"

def count_from(path_name, key):
    data = json.loads((base / path_name).read_text())
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict) and isinstance(data.get(key), list):
        return len(data[key])
    return 0

state = json.loads((base / "backfill_state.json").read_text())
index_records = json.loads((base / "periodic_report_index.json").read_text())
archive_records = json.loads((base / "periodic_report_documents.json").read_text())
snapshot_records = json.loads((base / "periodic_financial_snapshots.json").read_text())
completed = sum(1 for item in state.get("windows", []) if item.get("status") == "completed")
total = len(state.get("windows", []))

receipt_to_window = {}
selected_by_window = {}
for record in index_records:
    window_id = str(record.get("source_window_id", ""))
    receipt_no = str(record.get("receipt_no", ""))
    if not window_id or not receipt_no:
        continue
    receipt_to_window[receipt_no] = window_id
    selected_by_window[window_id] = selected_by_window.get(window_id, 0) + 1

downloaded_by_window = {}
terminal_missing_by_window = {}
for record in archive_records:
    receipt_no = str(record.get("receipt_no", ""))
    window_id = receipt_to_window.get(receipt_no)
    if not window_id:
        continue
    if record.get("document_downloaded"):
        downloaded_by_window[window_id] = downloaded_by_window.get(window_id, 0) + 1
    elif str(record.get("document_error", "")).startswith(TERMINAL_OPENDART_MISSING_FILE_PREFIX):
        terminal_missing_by_window[window_id] = terminal_missing_by_window.get(window_id, 0) + 1

snapshots_by_window = {}
for record in snapshot_records:
    receipt_no = str(record.get("receipt_no", ""))
    window_id = receipt_to_window.get(receipt_no)
    if not window_id:
        continue
    snapshots_by_window[window_id] = snapshots_by_window.get(window_id, 0) + 1

remaining_archive_receipts = 0
remaining_snapshot_receipts = 0
for window in state.get("windows", []):
    window_id = window.get("window_id", "")
    selected = selected_by_window.get(window_id, 0)
    downloaded = downloaded_by_window.get(window_id, 0)
    terminal_missing = terminal_missing_by_window.get(window_id, 0)
    snapshots = snapshots_by_window.get(window_id, 0)
    remaining_archive_receipts += max(selected - downloaded - terminal_missing, 0)
    remaining_snapshot_receipts += max(downloaded - snapshots, 0)

print(
    json.dumps(
        {
            "completed_windows": completed,
            "total_windows": total,
            "documents": count_from("periodic_report_documents.json", "records"),
            "snapshots": count_from("periodic_financial_snapshots.json", "records"),
            "comparisons": count_from("periodic_company_comparisons.json", "companies"),
            "candidates": count_from("periodic_candidate_cards.json", "cards"),
            "selected_periodic_reports": len(index_records),
            "terminal_missing_documents": sum(terminal_missing_by_window.values()),
            "remaining_archive_receipts": remaining_archive_receipts,
            "remaining_snapshot_receipts": remaining_snapshot_receipts,
        },
        ensure_ascii=False,
        indent=2,
    )
)
PY
