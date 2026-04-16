# DART Stock Discovery

> Summary: DART 전자공시를 기반으로 기업 공시를 수집·분류하고, 정기보고서 백필과 비교 분석을 통해 후보 종목 리포트를 만드는 Python 프로젝트
>
> Author: Codex
> Created: 2026-04-13
> Status: Draft

---

## 1. Purpose

이 프로젝트의 목적은 DART 전자공시만으로 다음 질문에 답하는 것이다.

- 어떤 기업이 좋아질 가능성이 높은가
- 어떤 기업이 나빠질 가능성이 높은가
- 그렇게 판단한 이유는 무엇인가
- 판단이 깨질 수 있는 리스크는 무엇인가

## 2. Current Implementation Scope

현재 구현은 아래 흐름에 집중되어 있다.

1. 기업코드 동기화
2. 공시 목록 증분 수집
3. 공시 제목 기반 분류
4. 정기보고서 백필 계획 수립 및 인덱스 구축
5. 정기보고서 원문/XBRL 아카이브
6. 정기보고서 스냅샷 생성
7. 기업별 비교 뷰 생성
8. 후보 카드와 일간 리포트 생성

아래 항목은 문서상 설계 논의는 있으나 현재 코드에 완전히 연결된 상태는 아니다.

- 시장 레짐 기반 보정(`config/market-regime.yaml`)
- 별도 YAML 기반 제외 규칙 적용(`config/exclusion-rules.yaml`)
- 보다 일반화된 extractor/scorer/schemas 계층

## 3. Decision Outputs

현재 코드가 생성하는 주요 라벨은 아래와 같다.

- `Positive Candidate`
- `Negative Candidate`
- `Watchlist Positive Bias`
- `Watchlist Neutral`
- `Watchlist Negative Bias`
- `Excluded`

모든 결과에는 아래 설명이 포함된다.

- `WHY`: 현재 판단의 핵심 긍정 근거
- `RISK`: 판단을 무너뜨릴 수 있는 리스크 또는 하방 요인

## 4. Repository Structure

```text
.
├── README.md
├── AGENTS.md
├── SKILL.md
├── config/
│   ├── backfill-rules.yaml
│   ├── disclosure-rules.yaml
│   ├── exclusion-rules.yaml
│   ├── market-regime.yaml
│   ├── report-rules.yaml
│   └── scoring-weights.yaml
├── docs/
│   ├── 01-plan/features/
│   ├── 02-design/features/
│   ├── collection-strategy.md
│   ├── glossary.md
│   ├── market-regime.md
│   ├── report-spec.md
│   ├── scoring-model.md
│   └── selection-criteria.md
├── src/
│   ├── README.md
│   └── dart_stock_discovery/
│       ├── __main__.py
│       ├── cli.py
│       ├── config.py
│       ├── dart_api.py
│       ├── models.py
│       ├── storage.py
│       ├── backfill/
│       ├── classifiers/
│       ├── collectors/
│       ├── explainers/
│       ├── parsers/
│       └── reports/
├── data/
│   ├── raw/
│   ├── normalized/
│   └── snapshots/
└── tests/
```

## 5. Commands

프로젝트 루트에서 아래 명령으로 실행할 수 있다.

```bash
python3 -m dart_stock_discovery sync-corp-codes
python3 -m dart_stock_discovery sync-disclosures
python3 -m dart_stock_discovery classify-disclosures
python3 -m dart_stock_discovery plan-periodic-backfill
python3 -m dart_stock_discovery sync-periodic-index --max-windows 1
python3 -m dart_stock_discovery archive-periodic-reports --limit 5
python3 -m dart_stock_discovery snapshot-periodic-reports --limit 5
python3 -m dart_stock_discovery compare-periodic-reports
python3 -m dart_stock_discovery build-periodic-candidates
python3 -m dart_stock_discovery build-periodic-daily-report
```

패키지 설치 후에는 console script도 사용할 수 있다.

```bash
dart-stock-discovery --help
```

## 6. Environment Variables

주요 환경 변수는 아래와 같다.

- `DART_API_KEY`
- `DART_CORP_CODE_URL`
- `DART_DISCLOSURES_URL`
- `DART_PAGE_COUNT`
- `LOOKBACK_DAYS`
- `OVERLAP_DAYS`
- `CORP_CODE_REFRESH_DAYS`
- `DART_TIMEOUT_SECONDS`

예시는 `.env.example`를 참고한다.

## 7. Collection Approach

수집은 아래 원칙을 따른다.

- `corpCode.xml`: 전체 동기화
- `list.json`: 날짜 기준 증분 수집
- 정기보고서: 백필 계획에 따라 청크 단위 인덱싱/아카이브/스냅샷화
- 원문과 세부 API: 필요한 흐름에서만 선택적으로 조회

상세 운영 규칙은 [collection-strategy.md](docs/collection-strategy.md)를 따른다.

## 8. Non-Goals

- 실시간 매매 신호 생성
- 시세 데이터 기반 백테스트
- 뉴스/커뮤니티/수급 데이터까지 포함한 멀티소스 분석
- 이번 정리 범위에서 시장 레짐/제외 규칙의 새 기능 연결 추가

## 9. Related Documents

- Plan: [dart-stock-discovery.plan.md](docs/01-plan/features/dart-stock-discovery.plan.md)
- Design: [dart-stock-discovery.design.md](docs/02-design/features/dart-stock-discovery.design.md)
- Selection Criteria: [selection-criteria.md](docs/selection-criteria.md)
- Scoring Model: [scoring-model.md](docs/scoring-model.md)
- Report Spec: [report-spec.md](docs/report-spec.md)
- Collection Strategy: [collection-strategy.md](docs/collection-strategy.md)
- Source Layout: [src/README.md](src/README.md)
- Test Layout: [tests/README.md](tests/README.md)
