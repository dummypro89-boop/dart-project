from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from ..config import AppSettings
from ..dart_api import DartApiClient
from ..models import DisclosureRecord
from ..storage import merge_records_by_key, read_json, write_json
from ..classifiers.title_classifier import normalize_report_name

TERMINAL_OPENDART_MISSING_FILE_PREFIX = "OpenDART error 014"


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_date(raw: str) -> date:
    return datetime.strptime(raw, "%Y%m%d").date()


def _format_date(value: date) -> str:
    return value.strftime("%Y%m%d")


def _resolve_project_path(project_root: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return project_root / path


def _is_terminal_missing_file_error(error_message: Any) -> bool:
    return isinstance(error_message, str) and error_message.startswith(TERMINAL_OPENDART_MISSING_FILE_PREFIX)


def _add_years(base_date: date, years: int) -> date:
    try:
        return base_date.replace(year=base_date.year + years)
    except ValueError:
        return base_date.replace(month=2, day=28, year=base_date.year + years)


def detect_report_family(report_name: str) -> str | None:
    clean_name = normalize_report_name(report_name)
    compact_name = clean_name.replace(" ", "")
    if "사업보고서" in compact_name:
        return "annual"
    if "반기보고서" in compact_name:
        return "semiannual"
    if "분기보고서" in compact_name:
        return "quarterly"
    return None


def extract_fiscal_period(report_name: str) -> tuple[int | None, int | None]:
    clean_name = normalize_report_name(report_name)
    start = clean_name.rfind("(")
    end = clean_name.rfind(")")
    if start == -1 or end == -1 or end <= start:
        return None, None
    period = clean_name[start + 1 : end].strip()
    if "." not in period:
        return None, None
    year_str, month_str = period.split(".", 1)
    if not (year_str.isdigit() and month_str.isdigit()):
        return None, None
    return int(year_str), int(month_str)


@dataclass(frozen=True)
class PeriodicReportBackfillSettings:
    enabled: bool
    lookback_years: int
    chunk_days: int
    process_order: str
    target_report_keywords: tuple[str, ...]
    include_amended_reports: bool
    amended_prefix_keywords: tuple[str, ...]
    raw_index_dir: Path
    raw_document_dir: Path
    normalized_index_path: Path
    document_archive_path: Path
    snapshot_path: Path
    state_path: Path
    sqlite_path: Path
    max_retries_per_window: int
    retry_backoff_seconds: int


@dataclass
class BackfillWindowState:
    window_id: str
    window_start: str
    window_end: str
    status: str = "pending"
    page_cursor: int = 1
    fetched_index_count: int = 0
    selected_periodic_count: int = 0
    downloaded_document_count: int = 0
    downloaded_xbrl_count: int = 0
    normalized_snapshot_count: int = 0
    retries: int = 0
    last_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "status": self.status,
            "page_cursor": self.page_cursor,
            "fetched_index_count": self.fetched_index_count,
            "selected_periodic_count": self.selected_periodic_count,
            "downloaded_document_count": self.downloaded_document_count,
            "downloaded_xbrl_count": self.downloaded_xbrl_count,
            "normalized_snapshot_count": self.normalized_snapshot_count,
            "retries": self.retries,
            "last_error": self.last_error,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> BackfillWindowState:
        return cls(
            window_id=str(payload["window_id"]),
            window_start=str(payload["window_start"]),
            window_end=str(payload["window_end"]),
            status=str(payload.get("status", "pending")),
            page_cursor=int(payload.get("page_cursor", 1) or 1),
            fetched_index_count=int(payload.get("fetched_index_count", 0)),
            selected_periodic_count=int(payload.get("selected_periodic_count", 0)),
            downloaded_document_count=int(payload.get("downloaded_document_count", 0)),
            downloaded_xbrl_count=int(payload.get("downloaded_xbrl_count", 0)),
            normalized_snapshot_count=int(payload.get("normalized_snapshot_count", 0)),
            retries=int(payload.get("retries", 0)),
            last_error=payload.get("last_error"),
        )


@dataclass
class BackfillPlanState:
    plan_id: str
    lookback_years: int
    chunk_days: int
    process_order: str
    started_at: str
    last_updated_at: str
    windows: list[BackfillWindowState] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "lookback_years": self.lookback_years,
            "chunk_days": self.chunk_days,
            "process_order": self.process_order,
            "started_at": self.started_at,
            "last_updated_at": self.last_updated_at,
            "windows": [window.to_dict() for window in self.windows],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> BackfillPlanState:
        return cls(
            plan_id=str(payload["plan_id"]),
            lookback_years=int(payload["lookback_years"]),
            chunk_days=int(payload["chunk_days"]),
            process_order=str(payload["process_order"]),
            started_at=str(payload["started_at"]),
            last_updated_at=str(payload["last_updated_at"]),
            windows=[BackfillWindowState.from_dict(item) for item in payload.get("windows", [])],
        )


def load_periodic_backfill_settings(settings: AppSettings) -> PeriodicReportBackfillSettings:
    if settings.data_paths.backfill_rules_path.exists():
        payload = yaml.safe_load(settings.data_paths.backfill_rules_path.read_text(encoding="utf-8")) or {}
    else:
        payload = {}
    config = payload.get("periodic_report_backfill", {}) or {}
    raw_archive = config.get("raw_archive", {}) or {}
    normalized_store = config.get("normalized_store", {}) or {}
    retry_policy = config.get("retry_policy", {}) or {}
    return PeriodicReportBackfillSettings(
        enabled=bool(config.get("enabled", False)),
        lookback_years=int(config.get("lookback_years", 5)),
        chunk_days=int(config.get("chunk_days", 90)),
        process_order=str(config.get("process_order", "newest_first")),
        target_report_keywords=tuple(str(item) for item in config.get("target_report_keywords", [])),
        include_amended_reports=bool(config.get("include_amended_reports", True)),
        amended_prefix_keywords=tuple(str(item) for item in config.get("amended_prefix_keywords", [])),
        raw_index_dir=_resolve_project_path(settings.data_paths.project_root, str(raw_archive.get("index_dir", "data/raw/backfill/periodic_index"))),
        raw_document_dir=_resolve_project_path(settings.data_paths.project_root, str(raw_archive.get("document_dir", "data/raw/periodic_reports"))),
        normalized_index_path=_resolve_project_path(settings.data_paths.project_root, str(normalized_store.get("index_path", "data/normalized/periodic_report_index.json"))),
        document_archive_path=_resolve_project_path(settings.data_paths.project_root, str(normalized_store.get("document_archive_path", "data/normalized/periodic_report_documents.json"))),
        snapshot_path=_resolve_project_path(settings.data_paths.project_root, str(normalized_store.get("snapshot_path", "data/normalized/periodic_financial_snapshots.json"))),
        state_path=_resolve_project_path(settings.data_paths.project_root, str(normalized_store.get("state_path", "data/normalized/backfill_state.json"))),
        sqlite_path=_resolve_project_path(settings.data_paths.project_root, str(normalized_store.get("sqlite_path", "data/normalized/dart_archive.sqlite3"))),
        max_retries_per_window=int(retry_policy.get("max_retries_per_window", 3)),
        retry_backoff_seconds=int(retry_policy.get("retry_backoff_seconds", 5)),
    )


def matches_periodic_report(report_name: str, backfill_settings: PeriodicReportBackfillSettings) -> bool:
    clean_name = normalize_report_name(report_name)
    compact_name = clean_name.replace(" ", "")
    if not any(keyword.replace(" ", "") in compact_name for keyword in backfill_settings.target_report_keywords):
        return False
    if backfill_settings.include_amended_reports:
        return True
    return not any(prefix.replace(" ", "") in report_name.replace(" ", "") for prefix in backfill_settings.amended_prefix_keywords)


def build_periodic_index_record(disclosure: DisclosureRecord) -> dict[str, Any]:
    report_family = detect_report_family(disclosure.report_name)
    fiscal_year, fiscal_month = extract_fiscal_period(disclosure.report_name)
    clean_name = normalize_report_name(disclosure.report_name)
    record = {
        "receipt_no": disclosure.receipt_no,
        "corp_cls": disclosure.corp_cls,
        "corp_code": disclosure.corp_code,
        "corp_name": disclosure.corp_name,
        "stock_code": disclosure.stock_code,
        "report_name": disclosure.report_name,
        "report_name_clean": clean_name,
        "report_family": report_family,
        "fiscal_year": fiscal_year,
        "fiscal_month": fiscal_month,
        "receipt_date": disclosure.receipt_date,
        "filed_by": disclosure.filed_by,
        "remarks": disclosure.remarks,
        "amended_flag": disclosure.report_name != clean_name,
        "latest_for_period": False,
        "statement_scope": "unknown",
        "viewer_url": DartApiClient.build_viewer_url(disclosure.receipt_no),
    }
    record["logical_report_key"] = build_logical_report_key(record)
    return record


def build_logical_report_key(record: dict[str, Any]) -> str:
    corp_code = str(record.get("corp_code") or "")
    report_family = str(record.get("report_family") or "unknown")
    fiscal_year = str(record.get("fiscal_year") or "unknown")
    fiscal_month = str(record.get("fiscal_month") or "unknown")
    statement_scope = str(record.get("statement_scope") or "unknown")
    return "::".join([corp_code, report_family, fiscal_year, fiscal_month, statement_scope])


def refresh_periodic_index_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    prepared_records: list[dict[str, Any]] = []
    for original in records:
        record = dict(original)
        record.setdefault("statement_scope", "unknown")
        record["logical_report_key"] = build_logical_report_key(record)
        record["latest_for_period"] = False
        grouped.setdefault(record["logical_report_key"], []).append(record)
        prepared_records.append(record)

    for group_records in grouped.values():
        latest = max(
            group_records,
            key=lambda item: (
                str(item.get("receipt_date", "")),
                str(item.get("receipt_no", "")),
            ),
        )
        latest["latest_for_period"] = True

    prepared_records.sort(
        key=lambda item: (
            str(item.get("receipt_date", "")),
            str(item.get("receipt_no", "")),
        ),
        reverse=True,
    )
    return prepared_records


def summarize_backfill_progress(
    plan: BackfillPlanState,
    index_records: list[dict[str, Any]],
    archived_records: list[dict[str, Any]],
    snapshot_records: list[dict[str, Any]],
) -> dict[str, Any]:
    receipt_to_window: dict[str, str] = {}
    selected_by_window: Counter[str] = Counter()
    for record in index_records:
        receipt_no = str(record.get("receipt_no", ""))
        window_id = str(record.get("source_window_id", ""))
        if not receipt_no or not window_id:
            continue
        receipt_to_window[receipt_no] = window_id
        selected_by_window[window_id] += 1

    downloaded_by_window: Counter[str] = Counter()
    terminal_missing_by_window: Counter[str] = Counter()
    xbrl_by_window: Counter[str] = Counter()
    for record in archived_records:
        receipt_no = str(record.get("receipt_no", ""))
        window_id = receipt_to_window.get(receipt_no)
        if not window_id:
            continue
        if record.get("document_downloaded"):
            downloaded_by_window[window_id] += 1
        elif _is_terminal_missing_file_error(record.get("document_error")):
            terminal_missing_by_window[window_id] += 1
        if record.get("xbrl_downloaded"):
            xbrl_by_window[window_id] += 1

    snapshots_by_window: Counter[str] = Counter()
    for record in snapshot_records:
        receipt_no = str(record.get("receipt_no", ""))
        window_id = receipt_to_window.get(receipt_no)
        if not window_id:
            continue
        snapshots_by_window[window_id] += 1

    windows_with_archive_backlog = 0
    windows_with_snapshot_backlog = 0
    first_archive_backlog_window: str | None = None
    first_snapshot_backlog_window: str | None = None
    remaining_archive_receipts = 0
    remaining_snapshot_receipts = 0

    for window in plan.windows:
        selected_count = selected_by_window[window.window_id]
        downloaded_count = downloaded_by_window[window.window_id]
        terminal_missing_count = terminal_missing_by_window[window.window_id]
        snapshot_count = snapshots_by_window[window.window_id]
        xbrl_count = xbrl_by_window[window.window_id]

        window.selected_periodic_count = selected_count
        window.downloaded_document_count = downloaded_count
        window.downloaded_xbrl_count = xbrl_count
        window.normalized_snapshot_count = snapshot_count

        archive_backlog = max(selected_count - downloaded_count - terminal_missing_count, 0)
        snapshot_backlog = max(downloaded_count - snapshot_count, 0)

        remaining_archive_receipts += archive_backlog
        remaining_snapshot_receipts += snapshot_backlog

        if archive_backlog > 0:
            windows_with_archive_backlog += 1
            if first_archive_backlog_window is None:
                first_archive_backlog_window = window.window_id
        if snapshot_backlog > 0:
            windows_with_snapshot_backlog += 1
            if first_snapshot_backlog_window is None:
                first_snapshot_backlog_window = window.window_id

    return {
        "selected_periodic_total": sum(selected_by_window.values()),
        "downloaded_document_total": sum(downloaded_by_window.values()),
        "terminal_missing_document_total": sum(terminal_missing_by_window.values()),
        "normalized_snapshot_total": sum(snapshots_by_window.values()),
        "windows_with_archive_backlog": windows_with_archive_backlog,
        "windows_with_snapshot_backlog": windows_with_snapshot_backlog,
        "remaining_archive_receipts": remaining_archive_receipts,
        "remaining_snapshot_receipts": remaining_snapshot_receipts,
        "first_archive_backlog_window": first_archive_backlog_window,
        "first_snapshot_backlog_window": first_snapshot_backlog_window,
    }


class PeriodicReportBackfillPlanner:
    def __init__(
        self,
        settings: AppSettings,
        backfill_settings: PeriodicReportBackfillSettings | None = None,
    ):
        self._settings = settings
        self._backfill_settings = backfill_settings or load_periodic_backfill_settings(settings)

    def ensure_plan(self, *, today: date | None = None, reset: bool = False) -> BackfillPlanState:
        current_date = today or date.today()
        existing_plan = None if reset else self.load_plan()
        if existing_plan and self._matches_current_strategy(existing_plan):
            return existing_plan
        generated_windows = self._generate_windows(current_date)
        existing_by_id = {window.window_id: window for window in existing_plan.windows} if existing_plan else {}
        merged_windows: list[BackfillWindowState] = []
        for generated_window in generated_windows:
            merged_windows.append(existing_by_id.get(generated_window.window_id, generated_window))

        started_at = existing_plan.started_at if existing_plan else _utc_now()
        plan = BackfillPlanState(
            plan_id=f"periodic-report-backfill-{_format_date(current_date)}-{self._backfill_settings.lookback_years}y-{self._backfill_settings.chunk_days}d",
            lookback_years=self._backfill_settings.lookback_years,
            chunk_days=self._backfill_settings.chunk_days,
            process_order=self._backfill_settings.process_order,
            started_at=started_at,
            last_updated_at=_utc_now(),
            windows=merged_windows,
        )
        self.save_plan(plan)
        return plan

    def _matches_current_strategy(self, plan: BackfillPlanState) -> bool:
        return (
            plan.lookback_years == self._backfill_settings.lookback_years
            and plan.chunk_days == self._backfill_settings.chunk_days
            and plan.process_order == self._backfill_settings.process_order
            and bool(plan.windows)
        )

    def load_plan(self) -> BackfillPlanState | None:
        payload = read_json(self._backfill_settings.state_path, None)
        if not payload:
            return None
        return BackfillPlanState.from_dict(payload)

    def save_plan(self, plan: BackfillPlanState) -> None:
        plan.last_updated_at = _utc_now()
        write_json(self._backfill_settings.state_path, plan.to_dict())

    def save_window_state(
        self,
        window: BackfillWindowState,
        *,
        plan_template: BackfillPlanState | None = None,
    ) -> BackfillPlanState:
        current_plan = self.load_plan()
        if current_plan is None:
            if plan_template is None:
                raise ValueError("plan_template is required when no backfill state exists.")
            current_plan = plan_template

        replaced = False
        merged_windows: list[BackfillWindowState] = []
        for existing_window in current_plan.windows:
            if existing_window.window_id == window.window_id:
                window.downloaded_document_count = existing_window.downloaded_document_count
                window.downloaded_xbrl_count = existing_window.downloaded_xbrl_count
                window.normalized_snapshot_count = existing_window.normalized_snapshot_count
                merged_windows.append(window)
                replaced = True
            else:
                merged_windows.append(existing_window)

        if not replaced:
            merged_windows.append(window)

        current_plan.windows = merged_windows
        self.save_plan(current_plan)
        return current_plan

    def summarize_plan(self, plan: BackfillPlanState) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for window in plan.windows:
            counts[window.status] = counts.get(window.status, 0) + 1
        return {
            "plan_id": plan.plan_id,
            "lookback_years": plan.lookback_years,
            "chunk_days": plan.chunk_days,
            "window_count": len(plan.windows),
            "statuses": counts,
            "first_window": plan.windows[0].to_dict() if plan.windows else None,
            "last_window": plan.windows[-1].to_dict() if plan.windows else None,
        }

    def _generate_windows(self, today: date) -> list[BackfillWindowState]:
        lookback_start = _add_years(today, -self._backfill_settings.lookback_years)
        windows: list[BackfillWindowState] = []
        chunk_size = timedelta(days=self._backfill_settings.chunk_days - 1)
        current_end = today
        while current_end >= lookback_start:
            current_start = max(lookback_start, current_end - chunk_size)
            window = BackfillWindowState(
                window_id=f"{_format_date(current_start)}_{_format_date(current_end)}",
                window_start=_format_date(current_start),
                window_end=_format_date(current_end),
            )
            windows.append(window)
            current_end = current_start - timedelta(days=1)

        if self._backfill_settings.process_order == "oldest_first":
            windows.reverse()
        return windows


class PeriodicReportIndexBackfiller:
    RESUMABLE_STATUSES = {"pending", "in_progress", "failed"}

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

    def sync_index(
        self,
        *,
        max_windows: int = 1,
        today: date | None = None,
        reset_plan: bool = False,
    ) -> dict[str, Any]:
        plan = self._planner.ensure_plan(today=today, reset=reset_plan)
        targets = [
            window
            for window in plan.windows
            if window.status in self.RESUMABLE_STATUSES and window.retries < self._backfill_settings.max_retries_per_window
        ][: max(1, max_windows)]

        processed_windows: list[dict[str, Any]] = []
        for window in targets:
            processed_windows.append(self._process_window(plan, window))

        progress_summary = summarize_backfill_progress(
            plan,
            read_json(self._backfill_settings.normalized_index_path, []),
            read_json(self._backfill_settings.document_archive_path, []),
            read_json(self._backfill_settings.snapshot_path, []),
        )
        self._planner.save_plan(plan)

        remaining_index_windows = sum(1 for window in plan.windows if window.status in self.RESUMABLE_STATUSES)

        summary = {
            "plan_id": plan.plan_id,
            "processed_windows": processed_windows,
            "remaining_windows": remaining_index_windows,
            "remaining_index_windows": remaining_index_windows,
            **progress_summary,
        }
        write_json(self._settings.data_paths.snapshots_dir / "periodic_index_backfill_summary.json", summary)
        return summary

    def _process_window(self, plan: BackfillPlanState, window: BackfillWindowState) -> dict[str, Any]:
        window.status = "in_progress"
        window.last_error = None
        plan = self._planner.save_window_state(window, plan_template=plan)

        raw_window_dir = self._backfill_settings.raw_index_dir / window.window_start[:4] / window.window_id
        raw_window_dir.mkdir(parents=True, exist_ok=True)
        page_no = max(1, window.page_cursor)
        processed_pages = 0

        try:
            while True:
                page = self._api_client.fetch_disclosure_page(
                    bgn_de=window.window_start,
                    end_de=window.window_end,
                    page_no=page_no,
                    page_count=self._settings.disclosure_page_count,
                )
                DartApiClient.write_raw_payload(raw_window_dir / f"page_{page.page_no:04d}.json", page.raw_payload)
                window.fetched_index_count += len(page.records)
                selected_records = [
                    {
                        **build_periodic_index_record(record),
                        "source_window_id": window.window_id,
                    }
                    for record in page.records
                    if matches_periodic_report(record.report_name, self._backfill_settings)
                ]
                window.selected_periodic_count += len(selected_records)
                if selected_records:
                    existing_records = read_json(self._backfill_settings.normalized_index_path, [])
                    merged_records = merge_records_by_key(
                        existing_records,
                        selected_records,
                        key="receipt_no",
                        sort_keys=("receipt_date", "receipt_no"),
                    )
                    write_json(
                        self._backfill_settings.normalized_index_path,
                        refresh_periodic_index_records(merged_records),
                    )

                processed_pages += 1
                if page.total_pages == 0 or page.page_no >= page.total_pages:
                    window.page_cursor = 0
                    break

                page_no = page.page_no + 1
                window.page_cursor = page_no
                plan = self._planner.save_window_state(window, plan_template=plan)

            window.status = "completed"
            window.last_error = None
            plan = self._planner.save_window_state(window, plan_template=plan)
            return {
                "window_id": window.window_id,
                "status": window.status,
                "processed_pages": processed_pages,
                "fetched_index_count": window.fetched_index_count,
                "selected_periodic_count": window.selected_periodic_count,
            }
        except Exception as exc:
            window.status = "failed"
            window.retries += 1
            window.last_error = str(exc)
            plan = self._planner.save_window_state(window, plan_template=plan)
            return {
                "window_id": window.window_id,
                "status": window.status,
                "processed_pages": processed_pages,
                "fetched_index_count": window.fetched_index_count,
                "selected_periodic_count": window.selected_periodic_count,
                "error": str(exc),
            }


class PeriodicBackfillStateReconciler:
    def __init__(
        self,
        settings: AppSettings,
        backfill_settings: PeriodicReportBackfillSettings | None = None,
        planner: PeriodicReportBackfillPlanner | None = None,
    ):
        self._settings = settings
        self._backfill_settings = backfill_settings or load_periodic_backfill_settings(settings)
        self._planner = planner or PeriodicReportBackfillPlanner(settings, self._backfill_settings)

    def reconcile(self) -> dict[str, Any]:
        plan = self._planner.load_plan()
        if not plan:
            return {"reconciled": False, "reason": "backfill plan not found"}

        archived_records = read_json(self._backfill_settings.document_archive_path, [])
        snapshot_records = read_json(self._backfill_settings.snapshot_path, [])
        index_records = read_json(self._backfill_settings.normalized_index_path, [])
        progress_summary = summarize_backfill_progress(plan, index_records, archived_records, snapshot_records)

        self._planner.save_plan(plan)
        return {
            "reconciled": True,
            "window_count": len(plan.windows),
            "first_window": plan.windows[0].to_dict() if plan.windows else None,
            **progress_summary,
        }
