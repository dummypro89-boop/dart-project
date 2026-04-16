from __future__ import annotations

import argparse
import json
from datetime import datetime

from .backfill import (
    PeriodicBackfillStateReconciler,
    PeriodicReportArchiver,
    PeriodicComparisonBuilder,
    PeriodicReportBackfillPlanner,
    PeriodicReportIndexBackfiller,
    PeriodicReportSnapshotBuilder,
)
from .classifiers import TitleClassifierRunner
from .collectors import CorpCodeCollector, DisclosureCollector
from .config import load_settings
from .explainers import PeriodicCandidateBuilder
from .reports import PeriodicDailyReportBuilder


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DART stock discovery utilities")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("sync-corp-codes", help="Download and normalize corpCode.xml")

    disclosures_parser = subparsers.add_parser(
        "sync-disclosures",
        help="Incrementally sync disclosure list metadata",
    )
    disclosures_parser.add_argument("--start-date", help="YYYYMMDD")
    disclosures_parser.add_argument("--end-date", help="YYYYMMDD")
    disclosures_parser.add_argument("--corp-code", help="Optional OpenDART corp_code")
    disclosures_parser.add_argument(
        "--last-report-only",
        action="store_true",
        help="Fetch only final reports when supported by OpenDART",
    )

    classify_parser = subparsers.add_parser(
        "classify-disclosures",
        help="Classify saved disclosure titles into routing buckets",
    )
    classify_parser.add_argument("--limit", type=int, help="Only classify the first N saved disclosures")

    backfill_plan_parser = subparsers.add_parser(
        "plan-periodic-backfill",
        help="Create or refresh the periodic report backfill plan",
    )
    backfill_plan_parser.add_argument("--today", help="Anchor date in YYYYMMDD format")
    backfill_plan_parser.add_argument(
        "--reset",
        action="store_true",
        help="Discard current backfill state and rebuild the plan",
    )

    sync_periodic_index_parser = subparsers.add_parser(
        "sync-periodic-index",
        help="Backfill periodic report index windows",
    )
    sync_periodic_index_parser.add_argument("--today", help="Anchor date in YYYYMMDD format")
    sync_periodic_index_parser.add_argument("--max-windows", type=int, default=1, help="Process up to N windows")
    sync_periodic_index_parser.add_argument(
        "--reset-plan",
        action="store_true",
        help="Reset the backfill plan before processing",
    )

    archive_periodic_reports_parser = subparsers.add_parser(
        "archive-periodic-reports",
        help="Download document.zip and optional XBRL for indexed periodic reports",
    )
    archive_periodic_reports_parser.add_argument("--limit", type=int, default=10, help="Archive up to N reports")
    archive_periodic_reports_parser.add_argument("--window-id", help="Only archive reports from one backfill window")
    archive_periodic_reports_parser.add_argument(
        "--skip-xbrl",
        action="store_true",
        help="Only download document.zip and skip fnlttXbrl.xml",
    )

    snapshot_periodic_reports_parser = subparsers.add_parser(
        "snapshot-periodic-reports",
        help="Parse archived periodic report documents into normalized snapshots",
    )
    snapshot_periodic_reports_parser.add_argument("--limit", type=int, default=10, help="Parse up to N archived reports")

    subparsers.add_parser(
        "reconcile-periodic-snapshot-aggregate",
        help="Merge existing raw snapshot.json files back into the normalized snapshot aggregate",
    )

    compare_periodic_reports_parser = subparsers.add_parser(
        "compare-periodic-reports",
        help="Build company-level comparison views from normalized periodic report snapshots",
    )
    compare_periodic_reports_parser.add_argument("--corp-code", help="Only build comparison for one corp_code")
    compare_periodic_reports_parser.add_argument("--limit-companies", type=int, help="Limit output to the first N companies")

    candidate_reports_parser = subparsers.add_parser(
        "build-periodic-candidates",
        help="Build candidate cards with WHY/RISK from periodic comparison views",
    )
    candidate_reports_parser.add_argument("--limit-companies", type=int, help="Limit output to the first N companies")

    subparsers.add_parser(
        "reconcile-periodic-backfill-state",
        help="Recompute archive/snapshot counts for each periodic backfill window",
    )

    subparsers.add_parser(
        "build-periodic-daily-report",
        help="Build JSON and Markdown daily report outputs from candidate cards",
    )
    return parser


def parse_optional_date(raw_value: str | None):
    if raw_value is None:
        return None
    return datetime.strptime(raw_value, "%Y%m%d").date()


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    settings = load_settings()

    if args.command == "sync-corp-codes":
        result = CorpCodeCollector(settings).sync()
    elif args.command == "sync-disclosures":
        result = DisclosureCollector(settings).sync(
            start_date=args.start_date,
            end_date=args.end_date,
            corp_code=args.corp_code,
            last_report_only=args.last_report_only,
        )
    elif args.command == "classify-disclosures":
        result = TitleClassifierRunner(settings).classify_all(limit=args.limit)
    elif args.command == "plan-periodic-backfill":
        planner = PeriodicReportBackfillPlanner(settings)
        plan = planner.ensure_plan(today=parse_optional_date(args.today), reset=args.reset)
        result = planner.summarize_plan(plan)
    elif args.command == "sync-periodic-index":
        result = PeriodicReportIndexBackfiller(settings).sync_index(
            max_windows=args.max_windows,
            today=parse_optional_date(args.today),
            reset_plan=args.reset_plan,
        )
    elif args.command == "archive-periodic-reports":
        result = PeriodicReportArchiver(settings).archive(
            limit=args.limit,
            include_xbrl=not args.skip_xbrl,
            window_id=args.window_id,
        )
    elif args.command == "snapshot-periodic-reports":
        result = PeriodicReportSnapshotBuilder(settings).build(limit=args.limit)
    elif args.command == "reconcile-periodic-snapshot-aggregate":
        result = PeriodicReportSnapshotBuilder(settings).reconcile_aggregate()
    elif args.command == "compare-periodic-reports":
        result = PeriodicComparisonBuilder(settings).build(
            corp_code=args.corp_code,
            limit_companies=args.limit_companies,
        )
    elif args.command == "build-periodic-candidates":
        result = PeriodicCandidateBuilder(settings).build(limit_companies=args.limit_companies)
    elif args.command == "reconcile-periodic-backfill-state":
        result = PeriodicBackfillStateReconciler(settings).reconcile()
    elif args.command == "build-periodic-daily-report":
        result = PeriodicDailyReportBuilder(settings).build()
    else:
        parser.error(f"Unsupported command: {args.command}")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
