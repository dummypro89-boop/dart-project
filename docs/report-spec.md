# Report Specification

> Summary: 일간 종목 발굴 리포트의 현재 출력 구조와 필수 필드 정의
>
> Author: Codex
> Created: 2026-04-13
> Status: Draft

---

## 1. Daily Report Sections

현재 리포트는 아래 4개 섹션을 기본으로 한다.

1. `오늘의 신규 후보`
2. `부정 전환 후보`
3. `추적 중인 종목 업데이트`
4. `제외 종목 목록`

## 2. Candidate Card Fields

후보 종목 1개당 아래 필드를 출력한다.

| Field | Required | Description |
|-------|----------|-------------|
| company_name | Yes | 기업명 |
| stock_code | Yes | 종목코드 |
| corp_code | Yes | 기업 고유번호 |
| label | Yes | `Positive Candidate` / `Negative Candidate` / `Watchlist Positive Bias` / `Watchlist Neutral` / `Watchlist Negative Bias` / `Excluded` |
| net_score | Yes | 최종 점수 |
| upside_score | Yes | 상승 근거 총점 |
| downside_score | Yes | 하락 근거 총점 |
| confidence | Yes | `High` / `Medium` / `Low` |
| one_line_summary | Yes | 한 줄 요약 |
| why | Yes | 현재 판단의 핵심 설명 |
| risk | Yes | 주요 하방 리스크 또는 판단 약점 |
| key_disclosures | Yes | 근거가 된 핵심 공시 목록 |
| key_financial_changes | Yes | 재무 변화 핵심 수치 |
| primary_metrics | Yes | 대표 기준 지표 |
| primary_deltas | Yes | 직전 기간 대비 변화율 |
| exclusion_reason | Conditional | 제외 시 필수 |

## 3. Key Disclosure Format

현재 `key_disclosures`는 아래 필드를 포함한다.

- `receipt_date`
- `report_name`
- `report_family`
- `viewer_url`

공시 유형, 해석 태그, 핵심 포인트를 더 풍부하게 넣는 구조는 설계상 확장 가능하지만 현재 기본 출력에는 포함되지 않는다.

## 4. Financial Snapshot Format

현재 후보 카드의 핵심 변화 요약은 아래 지표 중심이다.

- `revenue`
- `operating_income`
- `net_income`
- `operating_cash_flow`
- `debt_ratio`
- `short_term_borrowings`

비교 계산은 직전 비교 가능 기간 기준 변화율을 함께 저장한다.

## 5. Output Formats

현재 버전은 아래 2개 포맷을 지원한다.

- Markdown 요약 리포트
- JSON 구조화 결과

## 6. Prioritization Rules

- `오늘의 신규 후보`는 현재 `Positive Candidate` 라벨만 포함한다.
- `부정 전환 후보`는 현재 `Negative Candidate` 라벨만 포함한다.
- `추적 중인 종목 업데이트`는 `Watchlist*` 라벨을 포함한다.
- `제외 종목 목록`은 `Excluded` 라벨을 포함한다.
- 카드 정렬은 기본적으로 순점수와 기업명 기준으로 처리한다.
