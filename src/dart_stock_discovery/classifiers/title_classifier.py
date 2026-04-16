from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
import re
from typing import Any

import yaml

from ..config import AppSettings
from ..storage import read_json, write_json


def normalize_report_name(report_name: str) -> str:
    cleaned = report_name.strip()
    cleaned = re.sub(r"^\[[^\]]+\]", "", cleaned).strip()
    return re.sub(r"\s+", " ", cleaned)


def compact_text(text: str) -> str:
    return re.sub(r"\s+", "", text.strip())


@dataclass(frozen=True)
class KeywordRule:
    code: str
    title_keywords: tuple[str, ...]
    default_weight: int | None = None


@dataclass(frozen=True)
class TitleClassificationRules:
    positive_disclosures: tuple[KeywordRule, ...]
    negative_disclosures: tuple[KeywordRule, ...]
    detail_fetch_disclosures: tuple[KeywordRule, ...]
    financial_extract_disclosures: tuple[KeywordRule, ...]
    low_priority_disclosures: tuple[KeywordRule, ...]
    hard_fail_keywords: tuple[str, ...]


@dataclass(frozen=True)
class ClassifiedDisclosure:
    corp_cls: str
    corp_code: str
    corp_name: str
    stock_code: str
    report_name: str
    report_name_clean: str
    receipt_no: str
    filed_by: str
    receipt_date: str
    remarks: str
    signal: str
    priority: str
    categories: list[str]
    needs_detail_fetch: bool
    needs_financial_extract: bool
    hard_fail_candidate: bool
    is_amended: bool
    matched_keywords: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_title_classification_rules(path: Path) -> TitleClassificationRules:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def parse_rules(key: str) -> tuple[KeywordRule, ...]:
        records = []
        for item in payload.get(key, []) or []:
            records.append(
                KeywordRule(
                    code=str(item["code"]),
                    title_keywords=tuple(str(keyword) for keyword in item.get("title_keywords", [])),
                    default_weight=item.get("default_weight"),
                )
            )
        return tuple(records)

    audit_priority = payload.get("audit_priority", {}) or {}
    hard_fail_keywords = tuple(str(keyword) for keyword in audit_priority.get("hard_fail_keywords", []))

    return TitleClassificationRules(
        positive_disclosures=parse_rules("positive_disclosures"),
        negative_disclosures=parse_rules("negative_disclosures"),
        detail_fetch_disclosures=parse_rules("detail_fetch_disclosures"),
        financial_extract_disclosures=parse_rules("financial_extract_disclosures"),
        low_priority_disclosures=parse_rules("low_priority_disclosures"),
        hard_fail_keywords=hard_fail_keywords,
    )


class TitleClassifier:
    IMMEDIATE_DETAIL_CODES = {"periodic_report", "capital_event", "governance_change", "market_status_review"}

    def __init__(self, rules: TitleClassificationRules):
        self._rules = rules

    def classify(self, disclosure: dict[str, str]) -> ClassifiedDisclosure:
        raw_title = disclosure.get("report_name", "")
        clean_title = normalize_report_name(raw_title)
        compact_title = compact_text(clean_title)
        is_amended = compact_text(raw_title) != compact_title

        matched_keywords: list[dict[str, Any]] = []
        categories: list[str] = []

        positive_matches = self._match_rule_group(
            compact_title, self._rules.positive_disclosures, "positive", matched_keywords
        )
        negative_matches = self._match_rule_group(
            compact_title, self._rules.negative_disclosures, "negative", matched_keywords
        )
        detail_matches = self._match_rule_group(
            compact_title, self._rules.detail_fetch_disclosures, "detail", matched_keywords
        )
        financial_matches = self._match_rule_group(
            compact_title, self._rules.financial_extract_disclosures, "financial", matched_keywords
        )
        low_priority_matches = self._match_rule_group(
            compact_title, self._rules.low_priority_disclosures, "low_priority", matched_keywords
        )

        for record in positive_matches + negative_matches + detail_matches + financial_matches + low_priority_matches:
            if record.code not in categories:
                categories.append(record.code)

        hard_fail_keywords = [keyword for keyword in self._rules.hard_fail_keywords if compact_text(keyword) in compact_title]
        for keyword in hard_fail_keywords:
            matched_keywords.append(
                {
                    "group": "hard_fail",
                    "code": "hard_fail_candidate",
                    "keyword": keyword,
                    "default_weight": None,
                }
            )

        signal = self._resolve_signal(bool(positive_matches), bool(negative_matches))
        needs_financial_extract = bool(financial_matches)
        needs_detail_fetch = bool(
            financial_matches
            or positive_matches
            or negative_matches
            or hard_fail_keywords
            or any(rule.code in self.IMMEDIATE_DETAIL_CODES for rule in detail_matches)
        )
        priority = self._resolve_priority(
            signal=signal,
            hard_fail=bool(hard_fail_keywords),
            needs_detail_fetch=needs_detail_fetch,
            needs_financial_extract=needs_financial_extract,
            has_review_match=bool(detail_matches),
            low_priority_only=bool(low_priority_matches)
            and not (positive_matches or negative_matches or detail_matches or financial_matches or hard_fail_keywords),
        )

        return ClassifiedDisclosure(
            corp_cls=disclosure.get("corp_cls", ""),
            corp_code=disclosure.get("corp_code", ""),
            corp_name=disclosure.get("corp_name", ""),
            stock_code=disclosure.get("stock_code", ""),
            report_name=raw_title,
            report_name_clean=clean_title,
            receipt_no=disclosure.get("receipt_no", ""),
            filed_by=disclosure.get("filed_by", ""),
            receipt_date=disclosure.get("receipt_date", ""),
            remarks=disclosure.get("remarks", ""),
            signal=signal,
            priority=priority,
            categories=categories,
            needs_detail_fetch=needs_detail_fetch,
            needs_financial_extract=needs_financial_extract,
            hard_fail_candidate=bool(hard_fail_keywords),
            is_amended=is_amended,
            matched_keywords=matched_keywords,
        )

    @staticmethod
    def _resolve_signal(has_positive: bool, has_negative: bool) -> str:
        if has_positive and has_negative:
            return "mixed"
        if has_negative:
            return "negative"
        if has_positive:
            return "positive"
        return "neutral"

    @staticmethod
    def _resolve_priority(
        *,
        signal: str,
        hard_fail: bool,
        needs_detail_fetch: bool,
        needs_financial_extract: bool,
        has_review_match: bool,
        low_priority_only: bool,
    ) -> str:
        if hard_fail:
            return "high"
        if signal in {"positive", "negative", "mixed"}:
            return "high"
        if needs_financial_extract:
            return "high"
        if needs_detail_fetch:
            return "medium"
        if has_review_match:
            return "medium"
        if low_priority_only:
            return "low"
        return "low"

    @staticmethod
    def _match_rule_group(
        compact_title: str,
        rules: tuple[KeywordRule, ...],
        group: str,
        matched_keywords: list[dict[str, Any]],
    ) -> list[KeywordRule]:
        matched_rules: list[KeywordRule] = []
        for rule in rules:
            for keyword in rule.title_keywords:
                if compact_text(keyword) in compact_title:
                    matched_rules.append(rule)
                    matched_keywords.append(
                        {
                            "group": group,
                            "code": rule.code,
                            "keyword": keyword,
                            "default_weight": rule.default_weight,
                        }
                    )
                    break
        return matched_rules


class TitleClassifierRunner:
    def __init__(self, settings: AppSettings):
        self._settings = settings
        self._rules = load_title_classification_rules(settings.data_paths.disclosure_rules_path)
        self._classifier = TitleClassifier(self._rules)

    def classify_all(self, *, limit: int | None = None) -> dict[str, Any]:
        disclosures = read_json(self._settings.data_paths.disclosures_path, [])
        if limit is not None:
            disclosures = disclosures[:limit]

        classified = [self._classifier.classify(item).to_dict() for item in disclosures]
        write_json(self._settings.data_paths.classified_disclosures_path, classified)

        summary = self._build_summary(classified)
        snapshot_name = "classified_disclosures_summary.json"
        write_json(self._settings.data_paths.snapshots_dir / snapshot_name, summary)
        return summary

    @staticmethod
    def _build_summary(classified_records: list[dict[str, Any]]) -> dict[str, Any]:
        signal_counts = Counter(item["signal"] for item in classified_records)
        priority_counts = Counter(item["priority"] for item in classified_records)
        category_counts = Counter(category for item in classified_records for category in item["categories"])
        return {
            "input_records": len(classified_records),
            "classified_records": len(classified_records),
            "detail_fetch_records": sum(1 for item in classified_records if item["needs_detail_fetch"]),
            "financial_extract_records": sum(1 for item in classified_records if item["needs_financial_extract"]),
            "hard_fail_candidates": sum(1 for item in classified_records if item["hard_fail_candidate"]),
            "signals": dict(signal_counts),
            "priorities": dict(priority_counts),
            "top_categories": dict(category_counts.most_common(10)),
        }
