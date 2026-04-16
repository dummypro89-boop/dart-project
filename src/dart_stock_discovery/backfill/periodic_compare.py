from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..config import AppSettings
from ..storage import write_json, read_json
from .periodic_reports import load_periodic_backfill_settings, refresh_periodic_index_records


COMPARISON_METRICS = (
    "revenue",
    "operating_income",
    "net_income",
    "operating_cash_flow",
    "short_term_borrowings",
    "debt_ratio",
    "operating_margin",
    "net_margin",
)


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compute_delta(current: int | float | None, previous: int | float | None) -> float | None:
    if current is None or previous is None:
        return None
    if previous == 0:
        return None
    return round(((current - previous) / abs(previous)) * 100, 2)


class PeriodicComparisonBuilder:
    def __init__(self, settings: AppSettings):
        self._settings = settings
        self._backfill_settings = load_periodic_backfill_settings(settings)

    def build(self, *, corp_code: str | None = None, limit_companies: int | None = None) -> dict[str, Any]:
        index_records = refresh_periodic_index_records(read_json(self._backfill_settings.normalized_index_path, []))
        snapshot_records = read_json(self._backfill_settings.snapshot_path, [])
        write_json(self._backfill_settings.normalized_index_path, index_records)

        index_by_receipt = {item["receipt_no"]: item for item in index_records}
        joined_records: list[dict[str, Any]] = []
        for snapshot in snapshot_records:
            receipt_no = snapshot.get("receipt_no")
            index_record = index_by_receipt.get(receipt_no)
            if not index_record:
                continue
            if corp_code and index_record.get("corp_code") != corp_code:
                continue
            joined_records.append({**index_record, **snapshot})

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for record in joined_records:
            if not record.get("latest_for_period", False):
                continue
            group_key = (str(record.get("corp_code") or ""), str(record.get("report_family") or "unknown"))
            grouped.setdefault(group_key, []).append(record)

        company_views: list[dict[str, Any]] = []
        grouped_by_company: dict[str, dict[str, Any]] = {}
        for (corp, report_family), records in grouped.items():
            records.sort(
                key=lambda item: (
                    int(item.get("fiscal_year") or 0),
                    int(item.get("fiscal_month") or 0),
                    str(item.get("receipt_date") or ""),
                    str(item.get("receipt_no") or ""),
                ),
                reverse=True,
            )
            entries: list[dict[str, Any]] = []
            for index, record in enumerate(records):
                metrics = dict(record.get("extracted_metrics") or {})
                previous_record = records[index + 1] if index + 1 < len(records) else None
                previous_metrics = dict(previous_record.get("extracted_metrics") or {}) if previous_record else None
                deltas = {
                    metric: compute_delta(metrics.get(metric), previous_metrics.get(metric) if previous_metrics else None)
                    for metric in COMPARISON_METRICS
                }
                entries.append(
                    {
                        "logical_report_key": record.get("logical_report_key"),
                        "receipt_no": record.get("receipt_no"),
                        "report_name": record.get("report_name"),
                        "receipt_date": record.get("receipt_date"),
                        "fiscal_year": record.get("fiscal_year"),
                        "fiscal_month": record.get("fiscal_month"),
                        "metrics": metrics,
                        "delta_vs_previous": deltas,
                        "snapshot_path": record.get("snapshot_path"),
                        "viewer_url": record.get("viewer_url"),
                    }
                )

            company_entry = grouped_by_company.setdefault(
                corp,
                {
                    "corp_code": corp,
                    "corp_name": records[0].get("corp_name"),
                    "stock_code": records[0].get("stock_code"),
                    "report_groups": [],
                },
            )
            company_entry["report_groups"].append(
                {
                    "report_family": report_family,
                    "entry_count": len(entries),
                    "entries": entries,
                }
            )

        company_views = list(grouped_by_company.values())
        company_views.sort(key=lambda item: str(item.get("corp_code") or ""))
        if limit_companies is not None:
            company_views = company_views[: max(1, limit_companies)]

        summary = {
            "generated_at": _utc_now(),
            "company_count": len(company_views),
            "corp_code_filter": corp_code,
            "companies": company_views,
        }
        output_path = self._settings.data_paths.normalized_dir / "periodic_company_comparisons.json"
        write_json(output_path, summary)
        write_json(self._settings.data_paths.snapshots_dir / "periodic_company_comparisons_summary.json", {
            "generated_at": summary["generated_at"],
            "company_count": summary["company_count"],
            "corp_code_filter": corp_code,
            "output_path": str(output_path),
        })
        return summary
