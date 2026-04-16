from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ..config import AppSettings
from ..storage import read_json, write_json


SECTION_LABEL_MAP = {
    "today_new_candidates": {"Positive Candidate"},
    "newly_negative_candidates": {"Negative Candidate"},
    "tracked_updates": {
        "Watchlist Positive Bias",
        "Watchlist Neutral",
        "Watchlist Negative Bias",
    },
    "excluded_companies": {"Excluded"},
}


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class PeriodicDailyReportBuilder:
    def __init__(self, settings: AppSettings):
        self._settings = settings
        self._rules = self._load_report_rules()

    def build(self) -> dict[str, Any]:
        cards_path = self._settings.data_paths.normalized_dir / "periodic_candidate_cards.json"
        candidate_payload = read_json(cards_path, {"cards": []})
        cards = list(candidate_payload.get("cards", []))
        cards.sort(key=lambda item: (int(item.get("net_score", 0)), str(item.get("company_name") or "")), reverse=True)

        sections_config = list(self._rules.get("sections", [])) or [
            "today_new_candidates",
            "newly_negative_candidates",
            "tracked_updates",
            "excluded_companies",
        ]
        max_items_per_section = int(self._rules.get("max_items_per_section", 20))

        sections: dict[str, list[dict[str, Any]]] = {}
        for section_name in sections_config:
            allowed_labels = SECTION_LABEL_MAP.get(section_name, set())
            sections[section_name] = [
                card for card in cards if not allowed_labels or card.get("label") in allowed_labels
            ][:max_items_per_section]

        summary = {
            "generated_at": _utc_now(),
            "company_count": len(cards),
            "label_counts": self._build_label_counts(cards),
            "sections": sections,
        }

        json_path = self._settings.data_paths.normalized_dir / "periodic_daily_report.json"
        markdown_path = self._settings.data_paths.snapshots_dir / "periodic_daily_report.md"
        write_json(json_path, summary)
        markdown_path.write_text(self._render_markdown(summary), encoding="utf-8")
        write_json(
            self._settings.data_paths.snapshots_dir / "periodic_daily_report_summary.json",
            {
                "generated_at": summary["generated_at"],
                "company_count": summary["company_count"],
                "json_path": str(json_path),
                "markdown_path": str(markdown_path),
            },
        )
        return {
            "generated_at": summary["generated_at"],
            "company_count": summary["company_count"],
            "label_counts": summary["label_counts"],
            "json_path": str(json_path),
            "markdown_path": str(markdown_path),
        }

    @staticmethod
    def _build_label_counts(cards: list[dict[str, Any]]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for card in cards:
            label = str(card.get("label") or "Unknown")
            counts[label] = counts.get(label, 0) + 1
        return counts

    def _render_markdown(self, summary: dict[str, Any]) -> str:
        lines = [
            "# DART Daily Report",
            "",
            f"- Generated At: {summary['generated_at']}",
            f"- Company Count: {summary['company_count']}",
        ]
        for label, count in summary["label_counts"].items():
            lines.append(f"- {label}: {count}")
        lines.append("")

        section_titles = {
            "today_new_candidates": "오늘의 신규 후보",
            "newly_negative_candidates": "부정 전환 후보",
            "tracked_updates": "추적 중인 종목 업데이트",
            "excluded_companies": "제외 종목 목록",
        }

        for section_name, cards in summary["sections"].items():
            lines.append(f"## {section_titles.get(section_name, section_name)}")
            lines.append("")
            if not cards:
                lines.append("- 해당 항목 없음")
                lines.append("")
                continue
            for card in cards:
                lines.extend(self._render_card(card))
                lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    @staticmethod
    def _render_card(card: dict[str, Any]) -> list[str]:
        company_name = card.get("company_name")
        stock_code = card.get("stock_code") or "-"
        lines = [
            f"### {company_name} ({stock_code})",
            f"- Label: {card.get('label')}",
            f"- Net Score: {card.get('net_score')} | Upside: {card.get('upside_score')} | Downside: {card.get('downside_score')} | Confidence: {card.get('confidence')}",
            f"- Summary: {card.get('one_line_summary')}",
        ]
        exclusion_reason = card.get("exclusion_reason")
        if exclusion_reason:
            lines.append(f"- Exclusion Reason: {exclusion_reason}")
        lines.append("- WHY:")
        for item in card.get("why", []):
            lines.append(f"  - {item}")
        lines.append("- RISK:")
        for item in card.get("risk", []):
            lines.append(f"  - {item}")
        disclosures = card.get("key_disclosures", [])
        if disclosures:
            lines.append("- Key Disclosures:")
            for disclosure in disclosures:
                lines.append(
                    "  - "
                    f"{disclosure.get('receipt_date')} | {disclosure.get('report_name')} | "
                    f"{disclosure.get('report_family')}"
                )
        return lines

    def _load_report_rules(self) -> dict[str, Any]:
        report_rules_path = self._settings.data_paths.config_dir / "report-rules.yaml"
        if not report_rules_path.exists():
            return {}
        payload = yaml.safe_load(report_rules_path.read_text(encoding="utf-8")) or {}
        return dict(payload.get("daily_report", {}) or {})
