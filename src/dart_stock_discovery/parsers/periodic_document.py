from __future__ import annotations

from pathlib import Path
import re
from typing import Any
import warnings
from zipfile import ZipFile

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning


warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


SECTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "business_contents": ("사업의 내용",),
    "business_overview": ("사업의 개요",),
    "products_and_services": ("주요 제품 및 서비스",),
    "sales_and_orders": ("매출 및 수주상황", "수주상황"),
    "main_business_revenue": ("주된 사업부문별 영업실적",),
    "financial_matters": ("재무에 관한 사항",),
    "summary_financial_info": ("요약재무정보",),
    "financial_statements": ("재무제표", "연결재무제표"),
}

METRIC_ALIASES: dict[str, tuple[str, ...]] = {
    "revenue": ("매출액",),
    "operating_income": ("영업이익", "영업손실"),
    "net_income": ("당기순이익", "당기순손실"),
    "operating_cash_flow": ("영업활동으로 인한 현금흐름",),
    "short_term_borrowings": ("단기차입금",),
    "total_assets": ("자산총계",),
    "total_debts": ("부채총계",),
    "total_equity": ("자본총계",),
}

NEGATIVE_LABEL_HINTS = ("손실",)


def parse_periodic_document_zip(document_zip_path: Path) -> dict[str, Any]:
    with ZipFile(document_zip_path) as archive:
        xml_names = [name for name in archive.namelist() if name.lower().endswith(".xml")]
        documents = [_parse_document_entry(name, archive.read(name).decode("utf-8", errors="ignore")) for name in xml_names]

    primary_document = _select_primary_document(documents)
    if primary_document is None:
        raise ValueError(f"No XML document found in {document_zip_path}")

    toc_titles = _extract_toc_titles(primary_document["soup"])
    key_sections = _extract_key_sections(primary_document["soup"])
    financial_tables = [table for section in key_sections.values() for table in section["tables"]]
    metrics = _extract_metrics(financial_tables)
    metrics["debt_ratio"] = _compute_debt_ratio(metrics.get("total_debts"), metrics.get("total_equity"))
    metrics["operating_margin"] = _compute_margin(metrics.get("operating_income"), metrics.get("revenue"))
    metrics["net_margin"] = _compute_margin(metrics.get("net_income"), metrics.get("revenue"))

    attachments = []
    for document in documents:
        attachments.append(
            {
                "filename": document["filename"],
                "document_name": document["document_name"],
                "summary_extractions": document["summary_extractions"],
                "toc_title_count": len(_extract_toc_titles(document["soup"])),
            }
        )

    return {
        "document_zip_path": str(document_zip_path),
        "primary_filename": primary_document["filename"],
        "primary_document_name": primary_document["document_name"],
        "toc_titles": toc_titles,
        "key_sections": key_sections,
        "attachments": attachments,
        "extracted_metrics": metrics,
    }


def _parse_document_entry(filename: str, raw_text: str) -> dict[str, Any]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(raw_text, "html.parser")
    document_name_tag = soup.find("document-name")
    document_name = collapse_text(document_name_tag.get_text(" ", strip=True)) if document_name_tag else filename
    summary_extractions: dict[str, str] = {}
    for extraction in soup.find_all("extraction"):
        acode = extraction.get("acode") or extraction.get("ACODE")
        if acode:
            summary_extractions[str(acode)] = collapse_text(extraction.get_text(" ", strip=True))
    return {
        "filename": filename,
        "document_name": document_name,
        "summary_extractions": summary_extractions,
        "soup": soup,
    }


def _select_primary_document(documents: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not documents:
        return None

    def score(document: dict[str, Any]) -> tuple[int, int]:
        filename = str(document["filename"])
        name = str(document["document_name"])
        primary_score = 0
        if re.fullmatch(r"\d+\.xml", filename):
            primary_score += 10
        if any(keyword in name for keyword in ("사업보고서", "반기보고서", "분기보고서")):
            primary_score += 5
        return (primary_score, -len(filename))

    return max(documents, key=score)


def _extract_toc_titles(soup: BeautifulSoup) -> list[str]:
    seen: set[str] = set()
    titles: list[str] = []
    for tag in soup.find_all(["title", "cover-title"]):
        text = collapse_text(tag.get_text(" ", strip=True))
        if not text or text in seen:
            continue
        seen.add(text)
        titles.append(text)
    return titles


def _extract_key_sections(soup: BeautifulSoup) -> dict[str, dict[str, Any]]:
    sections: dict[str, dict[str, Any]] = {}
    for section in soup.find_all(["section-1", "section-2"]):
        title_tag = section.find("title", recursive=False)
        if title_tag is None:
            continue
        title = collapse_text(title_tag.get_text(" ", strip=True))
        if not title:
            continue

        for key, keywords in SECTION_KEYWORDS.items():
            if key in sections:
                continue
            if any(keyword in title for keyword in keywords):
                section_text = _extract_section_text(section)
                tables = [_parse_table(table) for table in section.find_all("table")]
                sections[key] = {
                    "title": title,
                    "text": section_text,
                    "text_excerpt": section_text[:3000],
                    "table_count": len(tables),
                    "tables": tables,
                }
    return sections


def _extract_section_text(section: Any) -> str:
    lines: list[str] = []
    for raw_line in section.get_text("\n", strip=True).splitlines():
        line = collapse_text(raw_line)
        if not line:
            continue
        lines.append(line)
    return "\n".join(lines)


def _parse_table(table: Any) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in table.find_all("tr"):
        cells = []
        for cell in row.find_all(["th", "td", "tu"], recursive=False):
            text = collapse_text(cell.get_text(" ", strip=True))
            if text:
                cells.append(text)
        if cells:
            rows.append(cells)
    return rows


def _extract_metrics(tables: list[list[list[str]]]) -> dict[str, int | float | None]:
    metrics: dict[str, int | float | None] = {key: None for key in METRIC_ALIASES}
    flattened_rows = [row for table in tables for row in table]
    for metric_name, aliases in METRIC_ALIASES.items():
        metrics[metric_name] = _find_metric_value(flattened_rows, aliases)
    return metrics


def _find_metric_value(rows: list[list[str]], aliases: tuple[str, ...]) -> int | None:
    normalized_aliases = {normalize_label(alias) for alias in aliases}
    for row in rows:
        if not row:
            continue
        label = normalize_label(row[0])
        if label not in normalized_aliases:
            continue
        for cell in row[1:]:
            number = parse_number(cell)
            if number is not None:
                if any(hint in row[0] for hint in NEGATIVE_LABEL_HINTS) and number > 0:
                    return -number
                return number
    return None


def collapse_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_label(text: str) -> str:
    normalized = collapse_text(text)
    normalized = re.sub(r"^(?:[0-9]+[.)]?|[IVXⅰ-ⅻ]+[.)]?|[가-힣][.)])\s*", "", normalized)
    normalized = normalized.replace("[", "").replace("]", "")
    normalized = normalized.replace("(", "").replace(")", "")
    normalized = normalized.replace("ㆍ", "").replace("·", "")
    normalized = normalized.replace(" ", "")
    return normalized


def parse_number(text: str) -> int | None:
    raw = collapse_text(text)
    if raw in {"-", ""}:
        return None
    raw = raw.replace(",", "").replace("원", "")
    if raw.startswith("(") and raw.endswith(")"):
        inner = raw[1:-1].strip()
        if re.fullmatch(r"-?\d+", inner):
            return -int(inner)
    match = re.search(r"-?\d+", raw)
    if not match:
        return None
    return int(match.group(0))


def _compute_debt_ratio(total_debts: int | None, total_equity: int | None) -> float | None:
    if total_debts is None or total_equity is None or total_equity <= 0:
        return None
    return round((total_debts / total_equity) * 100, 2)


def _compute_margin(numerator: int | None, revenue: int | None) -> float | None:
    if numerator is None or revenue in (None, 0):
        return None
    return round((numerator / revenue) * 100, 2)
