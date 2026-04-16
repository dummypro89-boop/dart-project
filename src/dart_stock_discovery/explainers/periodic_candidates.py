from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ..config import AppSettings
from ..storage import write_json, read_json


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_amount(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"{int(round(value)):,}"


def _format_percent(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:.2f}%"


class PeriodicCandidateBuilder:
    def __init__(self, settings: AppSettings):
        self._settings = settings
        self._thresholds, self._confidence_requirements = self._load_scoring_rules()

    def build(self, *, limit_companies: int | None = None) -> dict[str, Any]:
        comparison_path = self._settings.data_paths.normalized_dir / "periodic_company_comparisons.json"
        comparison_payload = read_json(comparison_path, {"companies": []})
        companies = list(comparison_payload.get("companies", []))
        if limit_companies is not None:
            companies = companies[: max(1, limit_companies)]

        candidate_cards = [self._build_candidate_card(company) for company in companies]
        candidate_cards.sort(key=lambda item: (item["net_score"], item["company_name"]), reverse=True)

        sections = {
            "today_new_candidates": [item for item in candidate_cards if item["label"] == "Positive Candidate"][:20],
            "newly_negative_candidates": [item for item in candidate_cards if item["label"] == "Negative Candidate"][:20],
            "tracked_updates": [item for item in candidate_cards if item["label"].startswith("Watchlist")][:20],
            "excluded_companies": [item for item in candidate_cards if item["label"] == "Excluded"][:20],
        }

        summary = {
            "generated_at": _utc_now(),
            "company_count": len(candidate_cards),
            "source_company_count": len(comparison_payload.get("companies", [])),
            "cards": candidate_cards,
            "sections": sections,
        }
        output_path = self._settings.data_paths.normalized_dir / "periodic_candidate_cards.json"
        write_json(output_path, summary)
        write_json(
            self._settings.data_paths.snapshots_dir / "periodic_candidate_cards_summary.json",
            {
                "generated_at": summary["generated_at"],
                "company_count": summary["company_count"],
                "output_path": str(output_path),
            },
        )
        return summary

    def _build_candidate_card(self, company: dict[str, Any]) -> dict[str, Any]:
        latest_entries = self._collect_latest_entries(company)
        primary_entry = latest_entries[0] if latest_entries else {}
        metrics = dict(primary_entry.get("metrics") or {})
        deltas = dict(primary_entry.get("delta_vs_previous") or {})
        exclusion_reason = self._resolve_exclusion_reason(company, latest_entries)

        upside_score, upside_reasons = self._score_upside(metrics, deltas, latest_entries)
        downside_score, downside_reasons = self._score_downside(metrics, deltas, latest_entries)
        net_score = upside_score - downside_score
        evidence_count = len(upside_reasons) + len(downside_reasons)

        label = "Excluded" if exclusion_reason else self._resolve_label(net_score, len(upside_reasons), len(downside_reasons))
        confidence = self._resolve_confidence(evidence_count)

        why_lines = self._build_why_lines(label, metrics, upside_reasons, latest_entries)
        risk_lines = self._build_risk_lines(metrics, downside_reasons, latest_entries)

        return {
            "company_name": company.get("corp_name"),
            "stock_code": company.get("stock_code") or "",
            "corp_code": company.get("corp_code"),
            "label": label,
            "net_score": net_score,
            "upside_score": upside_score,
            "downside_score": downside_score,
            "confidence": confidence,
            "one_line_summary": self._build_one_line_summary(company, label, metrics, net_score),
            "why": why_lines,
            "risk": risk_lines,
            "key_disclosures": [
                {
                    "receipt_date": entry.get("receipt_date"),
                    "report_name": entry.get("report_name"),
                    "report_family": entry.get("report_family"),
                    "viewer_url": entry.get("viewer_url"),
                }
                for entry in latest_entries[:3]
            ],
            "key_financial_changes": self._build_key_financial_changes(metrics, deltas),
            "primary_metrics": metrics,
            "primary_deltas": deltas,
            "exclusion_reason": exclusion_reason,
        }

    @staticmethod
    def _collect_latest_entries(company: dict[str, Any]) -> list[dict[str, Any]]:
        latest_entries: list[dict[str, Any]] = []
        for report_group in company.get("report_groups", []):
            entries = report_group.get("entries", [])
            if not entries:
                continue
            entry = dict(entries[0])
            entry["report_family"] = report_group.get("report_family")
            latest_entries.append(entry)
        latest_entries.sort(
            key=lambda item: (
                str(item.get("receipt_date") or ""),
                int(item.get("fiscal_year") or 0),
                int(item.get("fiscal_month") or 0),
                str(item.get("receipt_no") or ""),
            ),
            reverse=True,
        )
        return latest_entries

    def _score_upside(
        self,
        metrics: dict[str, Any],
        deltas: dict[str, Any],
        latest_entries: list[dict[str, Any]],
    ) -> tuple[int, list[str]]:
        score = 0
        reasons: list[str] = []

        operating_income = _safe_number(metrics.get("operating_income"))
        net_income = _safe_number(metrics.get("net_income"))
        operating_cash_flow = _safe_number(metrics.get("operating_cash_flow"))
        debt_ratio = _safe_number(metrics.get("debt_ratio"))
        operating_margin = _safe_number(metrics.get("operating_margin"))
        revenue_delta = _safe_number(deltas.get("revenue"))
        op_income_delta = _safe_number(deltas.get("operating_income"))

        if operating_income is not None and operating_income > 0:
            score += 14
            reasons.append(f"영업이익이 흑자이며 본업 수익성이 유지되고 있습니다 ({_format_amount(operating_income)}).")
        if net_income is not None and net_income > 0:
            score += 10
            reasons.append(f"순이익이 흑자라 손익 구조가 안정적입니다 ({_format_amount(net_income)}).")
        if operating_cash_flow is not None and operating_cash_flow > 0:
            score += 12
            reasons.append(f"영업현금흐름이 플러스라 현금창출력이 확인됩니다 ({_format_amount(operating_cash_flow)}).")
        if debt_ratio is not None and debt_ratio < 100:
            score += 10
            reasons.append(f"부채비율이 낮아 재무 부담이 상대적으로 제한적입니다 ({_format_percent(debt_ratio)}).")
        elif debt_ratio is not None and debt_ratio < 200:
            score += 5
            reasons.append(f"부채비율이 관리 가능한 범위입니다 ({_format_percent(debt_ratio)}).")
        if operating_margin is not None and operating_margin >= 10:
            score += 10
            reasons.append(f"영업이익률이 높아 수익성 질이 양호합니다 ({_format_percent(operating_margin)}).")
        elif operating_margin is not None and operating_margin > 0:
            score += 5
            reasons.append(f"영업이익률이 플러스라 본업 적자는 아닙니다 ({_format_percent(operating_margin)}).")
        if revenue_delta is not None and revenue_delta >= 10:
            score += 12
            reasons.append(f"직전 비교기간 대비 매출 증가율이 높습니다 ({_format_percent(revenue_delta)}).")
        if op_income_delta is not None and op_income_delta >= 10:
            score += 12
            reasons.append(f"직전 비교기간 대비 영업이익 개선 폭이 큽니다 ({_format_percent(op_income_delta)}).")
        if len(latest_entries) >= 2:
            score += 5
            reasons.append("연간/반기/분기 자료가 함께 있어 추세 확인 근거가 상대적으로 많습니다.")

        return min(score, 100), reasons

    def _score_downside(
        self,
        metrics: dict[str, Any],
        deltas: dict[str, Any],
        latest_entries: list[dict[str, Any]],
    ) -> tuple[int, list[str]]:
        score = 0
        reasons: list[str] = []

        revenue = _safe_number(metrics.get("revenue"))
        operating_income = _safe_number(metrics.get("operating_income"))
        net_income = _safe_number(metrics.get("net_income"))
        operating_cash_flow = _safe_number(metrics.get("operating_cash_flow"))
        short_term_borrowings = _safe_number(metrics.get("short_term_borrowings"))
        debt_ratio = _safe_number(metrics.get("debt_ratio"))
        total_equity = _safe_number(metrics.get("total_equity"))
        operating_margin = _safe_number(metrics.get("operating_margin"))
        revenue_delta = _safe_number(deltas.get("revenue"))
        op_income_delta = _safe_number(deltas.get("operating_income"))

        if operating_income is not None and operating_income < 0:
            score += 16
            reasons.append(f"영업이익이 적자라 본업 체력이 약합니다 ({_format_amount(operating_income)}).")
        if net_income is not None and net_income < 0:
            score += 10
            reasons.append(f"순이익이 적자라 손익 안정성이 약합니다 ({_format_amount(net_income)}).")
        if operating_cash_flow is not None and operating_cash_flow < 0:
            score += 14
            reasons.append(f"영업현금흐름이 마이너스라 현금창출 능력이 부족합니다 ({_format_amount(operating_cash_flow)}).")
        if operating_margin is not None and operating_margin < 0:
            score += 12
            reasons.append(f"영업이익률이 음수라 수익 구조가 아직 손익분기점 아래입니다 ({_format_percent(operating_margin)}).")
        if debt_ratio is not None and debt_ratio >= 400:
            score += 20
            reasons.append(f"부채비율이 매우 높아 차입 리스크가 큽니다 ({_format_percent(debt_ratio)}).")
        elif debt_ratio is not None and debt_ratio >= 200:
            score += 12
            reasons.append(f"부채비율이 높아 재무 안정성이 약합니다 ({_format_percent(debt_ratio)}).")
        if total_equity is not None and total_equity <= 0:
            score += 18
            reasons.append(f"자본총계가 마이너스라 재무 구조가 취약합니다 ({_format_amount(total_equity)}).")
        if short_term_borrowings is not None and revenue is not None and revenue > 0 and short_term_borrowings >= revenue * 0.5:
            score += 10
            reasons.append(
                "단기차입금 비중이 높아 단기 상환 부담을 계속 점검해야 합니다 "
                f"({ _format_amount(short_term_borrowings) } / 매출 {_format_amount(revenue)})."
            )
        if revenue_delta is not None and revenue_delta <= -10:
            score += 10
            reasons.append(f"직전 비교기간 대비 매출 감소 폭이 큽니다 ({_format_percent(revenue_delta)}).")
        if op_income_delta is not None and op_income_delta <= -10:
            score += 12
            reasons.append(f"직전 비교기간 대비 영업이익 악화 폭이 큽니다 ({_format_percent(op_income_delta)}).")
        if len(latest_entries) == 1:
            score += 4
            reasons.append("비교 가능한 기간 데이터가 아직 부족해 판단 신뢰도가 제한적입니다.")

        return min(score, 100), reasons

    def _resolve_label(self, net_score: int, upside_evidence: int, downside_evidence: int) -> str:
        positive_threshold = int(self._thresholds.get("positive_candidate", 35))
        positive_watch = int(self._thresholds.get("positive_watch", 15))
        neutral_watch_min = int(self._thresholds.get("neutral_watch_min", -14))
        neutral_watch_max = int(self._thresholds.get("neutral_watch_max", 14))
        negative_watch = int(self._thresholds.get("negative_watch", -15))
        negative_threshold = int(self._thresholds.get("negative_candidate", -35))

        if net_score >= positive_threshold:
            return "Positive Candidate" if upside_evidence >= 2 else "Watchlist Positive Bias"
        if net_score >= positive_watch:
            return "Watchlist Positive Bias"
        if neutral_watch_min <= net_score <= neutral_watch_max:
            return "Watchlist Neutral"
        if net_score <= negative_threshold:
            return "Negative Candidate" if downside_evidence >= 2 else "Watchlist Negative Bias"
        if net_score <= negative_watch:
            return "Watchlist Negative Bias"
        return "Watchlist Neutral"

    @staticmethod
    def _resolve_exclusion_reason(company: dict[str, Any], latest_entries: list[dict[str, Any]]) -> str | None:
        company_name = str(company.get("corp_name") or "")
        report_names = " ".join(str(entry.get("report_name") or "") for entry in latest_entries)
        if "유동화전문유한회사" in company_name or "유동화전문회사" in report_names:
            return "유동화전문회사/SPV 성격 공시는 일반 종목 발굴 후보에서 제외"
        return None

    def _resolve_confidence(self, evidence_count: int) -> str:
        if evidence_count >= int(self._confidence_requirements.get("high", 4)):
            return "High"
        if evidence_count >= int(self._confidence_requirements.get("medium", 2)):
            return "Medium"
        if evidence_count >= int(self._confidence_requirements.get("low", 1)):
            return "Low"
        return "Low"

    @staticmethod
    def _build_why_lines(label: str, metrics: dict[str, Any], reasons: list[str], latest_entries: list[dict[str, Any]]) -> list[str]:
        if not reasons:
            return ["현재 확보된 정기보고서 기준으로 강한 긍정 근거가 부족해 추가 데이터 확인이 필요합니다."]
        lead = "긍정 후보로 본 이유입니다." if label == "Positive Candidate" else "현재 판단의 핵심 근거입니다."
        persistence = (
            "연속 기간 비교 데이터가 일부 존재해 추세 검증이 가능합니다."
            if len(latest_entries) >= 2
            else "아직 단일 기간 근거가 많아 후속 분기 보고서 확인이 필요합니다."
        )
        return [lead, *reasons[:2], persistence]

    @staticmethod
    def _build_risk_lines(metrics: dict[str, Any], reasons: list[str], latest_entries: list[dict[str, Any]]) -> list[str]:
        if reasons:
            return reasons[:3]
        operating_cash_flow = _safe_number(metrics.get("operating_cash_flow"))
        if operating_cash_flow is None:
            return ["영업현금흐름 정보가 제한적이라 실제 현금창출력 확인이 더 필요합니다."]
        return ["현재 확인된 대형 재무 리스크는 제한적이지만 다음 분기 공시로 추세 확인이 필요합니다."]

    @staticmethod
    def _build_one_line_summary(company: dict[str, Any], label: str, metrics: dict[str, Any], net_score: int) -> str:
        operating_income = _safe_number(metrics.get("operating_income"))
        debt_ratio = _safe_number(metrics.get("debt_ratio"))
        return (
            f"{company.get('corp_name')}은(는) {label}로 분류되며, "
            f"영업이익 {_format_amount(operating_income)}, 부채비율 {_format_percent(debt_ratio)}, 순점수 {net_score} 기준입니다."
        )

    @staticmethod
    def _build_key_financial_changes(metrics: dict[str, Any], deltas: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {
                "metric": "revenue",
                "value": metrics.get("revenue"),
                "delta_pct": deltas.get("revenue"),
            },
            {
                "metric": "operating_income",
                "value": metrics.get("operating_income"),
                "delta_pct": deltas.get("operating_income"),
            },
            {
                "metric": "net_income",
                "value": metrics.get("net_income"),
                "delta_pct": deltas.get("net_income"),
            },
            {
                "metric": "operating_cash_flow",
                "value": metrics.get("operating_cash_flow"),
                "delta_pct": deltas.get("operating_cash_flow"),
            },
            {
                "metric": "debt_ratio",
                "value": metrics.get("debt_ratio"),
                "delta_pct": deltas.get("debt_ratio"),
            },
            {
                "metric": "short_term_borrowings",
                "value": metrics.get("short_term_borrowings"),
                "delta_pct": deltas.get("short_term_borrowings"),
            },
        ]

    def _load_scoring_rules(self) -> tuple[dict[str, Any], dict[str, Any]]:
        scoring_path = self._settings.data_paths.config_dir / "scoring-weights.yaml"
        payload = yaml.safe_load(scoring_path.read_text(encoding="utf-8")) if scoring_path.exists() else {}
        return dict(payload.get("thresholds", {}) or {}), dict(payload.get("confidence_requirements", {}) or {})
