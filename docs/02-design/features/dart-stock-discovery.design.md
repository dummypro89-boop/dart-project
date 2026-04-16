# dart-stock-discovery - Design Document

> Summary: DART 공시 기반 종목 발굴 시스템의 현재 구현 중심 모듈 구조와 데이터 흐름 정의
>
> Author: Codex
> Created: 2026-04-13
> Status: Draft

---

## Version History

| Version | Date | Changes | Author |
|---------|------|---------|--------|
| 0.1 | 2026-04-13 | Initial draft | Codex |
| 0.2 | 2026-04-16 | Updated to match current implementation | GPT |

## Related Documents

- Plan: [dart-stock-discovery.plan.md](../../01-plan/features/dart-stock-discovery.plan.md)
- README: [README.md](../../../README.md)
- Criteria: [selection-criteria.md](../../selection-criteria.md)
- Scoring: [scoring-model.md](../../scoring-model.md)
- Collection Strategy: [collection-strategy.md](../../collection-strategy.md)

## 1. Architecture Overview

현재 구현은 아래 패키지/모듈을 중심으로 구성된다.

1. `collectors`: 기업코드와 공시 목록 수집
2. `classifiers`: 공시 제목 기반 라우팅과 우선순위 분류
3. `backfill`: 정기보고서 백필 계획, 인덱스, 아카이브, 스냅샷, 비교
4. `parsers`: 정기보고서 원문 zip 파싱
5. `explainers`: 후보 카드와 `WHY / RISK` 생성
6. `reports`: Markdown, JSON 리포트 생성
7. `dart_api.py`: OpenDART API 접근 계층
8. `config.py` / `storage.py`: 설정과 JSON 저장 계층

`extractors`, `scorers`, `schemas`를 독립 패키지로 분리하는 구조는 설계상 가능하지만 현재 구현의 중심은 아니다.

## 2. Core Data Objects

### 2.1 DisclosureRecord

현재 공시 메타데이터 레코드는 아래 필드를 기준으로 저장한다.

- `corp_cls`
- `corp_code`
- `corp_name`
- `stock_code`
- `report_name`
- `receipt_no`
- `filed_by`
- `receipt_date`
- `remarks`

### 2.2 Periodic Snapshot

정기보고서 스냅샷은 아래 정보를 포함한다.

- 회사/공시 식별 정보
- `report_family`, `fiscal_year`, `fiscal_month`
- `viewer_url`, `document_path`, `snapshot_path`
- `toc_titles`, `key_sections`, `attachments`
- `extracted_metrics`

### 2.3 Candidate Card

후보 카드에는 아래 항목이 포함된다.

- `label`
- `upside_score`
- `downside_score`
- `net_score`
- `confidence`
- `one_line_summary`
- `why`
- `risk`
- `key_disclosures`
- `key_financial_changes`
- `primary_metrics`
- `primary_deltas`
- `exclusion_reason`

## 3. Processing Sequence

현재 구현 흐름은 아래와 같다.

1. 기업코드 동기화
2. 공시 목록 증분 수집
3. 제목 기준 1차 분류
4. 정기보고서 백필 계획 생성
5. 정기보고서 인덱스 수집
6. 정기보고서 원문/XBRL 아카이브
7. 정기보고서 스냅샷 생성
8. 기업별 비교 뷰 생성
9. 후보 카드 생성
10. 일간 리포트 출력

정기보고서는 일반 공시 증분 흐름과 별도의 백필/아카이브 흐름을 가진다.

## 4. Configuration Strategy

현재 코드가 직접 참조하는 주요 설정은 아래와 같다.

- `disclosure-rules.yaml`: 공시 제목 분류 규칙
- `scoring-weights.yaml`: 후보 라벨 임계값과 confidence 기준
- `report-rules.yaml`: 일간 리포트 섹션/출력 규칙
- `backfill-rules.yaml`: 정기보고서 백필/아카이브/저장 규칙

아래 파일은 저장소에 존재하지만 현재 구현에 직접 연결된 범위는 제한적이다.

- `exclusion-rules.yaml`
- `market-regime.yaml`

## 5. Decision Rules

- 즉시 제외는 현재 `PeriodicCandidateBuilder` 내부 규칙으로 처리한다.
- 점수는 `Upside / Downside / Net` 기반으로 계산한다.
- 점수가 높아도 근거 수가 적으면 `Confidence`를 낮춘다.
- 상충 신호 구간은 `Watchlist*` 라벨로 보수적으로 처리한다.

## 6. Output Design

일간 리포트는 아래 순서로 구성한다.

1. 오늘의 신규 후보
2. 부정 전환 후보
3. 추적 중인 종목 업데이트
4. 제외 종목 목록

각 종목 카드에는 `점수`, `WHY`, `RISK`, `핵심 공시`, `핵심 재무 변화`를 포함한다.

## 7. Implementation Notes

- 현재 구현은 실제 동작하는 파이프라인을 우선 제공한다.
- 시장 레짐 반영과 YAML 기반 제외 규칙 일반화는 향후 확장 주제다.
- SQLite 경로는 설정에 포함돼 있으나 현재 흐름의 중심 저장소는 JSON이다.

## 8. Test Strategy

- API/collector 테스트: 날짜 윈도우, 상태 코드, 저장 결과 확인
- 분류 테스트: 키워드 기반 카테고리/우선순위 확인
- 백필 테스트: 청크 분할, 재시작, 최신본 선택 확인
- 비교/후보/리포트 테스트: 필수 필드와 라벨/점수 출력 확인
- CLI/config/storage 테스트: 명령 디스패치와 공통 저장 계층 검증

## 9. Open Decisions

- 시장 레짐을 실제 점수화에 연결할 시점
- YAML 기반 제외 규칙을 코드에 일반화할 시점
- 정기보고서 비교 저장소의 JSON -> SQLite 전환 시점
