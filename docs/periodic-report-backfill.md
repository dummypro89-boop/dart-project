# Periodic Report Backfill Architecture

> Summary: 최근 5년 이내 정기보고서(사업보고서, 반기보고서, 분기보고서)를 로컬에 보관하고 즉시 비교 가능하게 만들기 위한 백필 아키텍처
>
> Author: Codex
> Created: 2026-04-13
> Status: Draft

---

## 1. Goal

정기보고서 계열은 종목 판별의 기준 데이터이므로, 최근 5년 이내 자료를 로컬에 선제적으로 확보한다.

목표는 아래 3가지를 동시에 만족하는 것이다.

- 원문을 보관해 재파싱 가능하게 유지
- 정규화된 비교용 재무 스냅샷을 즉시 조회 가능하게 유지
- 백필 작업이 중간에 멈춰도 이어서 재개 가능하게 유지

## 2. Scope

백필 대상은 아래 공시로 한정한다.

- `사업보고서`
- `반기보고서`
- `분기보고서`
- `[기재정정]사업보고서`
- `[기재정정]반기보고서`
- `[기재정정]분기보고서`

백필 기간은 실행 시점 기준 최근 5년으로 둔다.

## 3. Constraint

시장 전체 공시검색은 장기 구간을 한 번에 조회하지 않고 분할해서 백필해야 한다. 따라서 백필은 `한 번에 다 끝내는 작업`이 아니라 `청크 기반 배치 작업`으로 설계한다.

핵심 제약은 아래와 같다.

- 조회 구간은 작은 날짜 청크로 분할해야 한다
- 요청 실패와 중단에 대비해 상태를 저장해야 한다
- 정정 공시를 별도로 보존하되, 분석 시에는 최신본을 우선 참조해야 한다

## 4. Architecture

### 4.1 Planner Layer

백필 계획을 생성한다.

- 최근 5년 범위를 날짜 청크로 분할
- 기본 청크 크기는 `45일`
- 청크는 최신 구간부터 역순으로 처리
- 각 청크는 고유 `window_id`를 가짐

### 4.2 Index Backfill Layer

각 청크별로 공시 인덱스를 수집한다.

- 입력: `window_start`, `window_end`
- 출력: `receipt_no`, `corp_code`, `corp_name`, `stock_code`, `report_name`, `receipt_date`
- 시장 전체 공시목록을 받은 뒤 제목 기준으로 정기보고서만 보존

### 4.3 Report Archive Layer

선정된 정기보고서의 원문을 로컬에 보관한다.

- 공시 원문 ZIP/XML
- 가능하면 XBRL 원본도 보관
- 동일 `receipt_no`는 중복 다운로드하지 않음

### 4.4 Normalization Layer

원문을 비교 가능한 구조로 정규화한다.

- 보고서 종류: annual / semiannual / quarterly
- 회계연도와 결산월
- 개별/연결 여부
- 정정 여부
- 핵심 재무 지표

### 4.5 Comparison Store Layer

즉시 비교를 위한 로컬 저장소를 운영한다.

- 원문 저장소는 파일 기반 유지
- 비교용 스냅샷은 구조화 저장소에 적재
- MVP 이후에는 `SQLite`를 기준 저장소로 삼는 방향을 권장

이유는 표준 라이브러리만으로 다룰 수 있고, 회사/기간/지표 기준 질의가 빠르기 때문이다.

## 5. Storage Design

### 5.1 Raw Archive

```text
data/raw/
  backfill/
    periodic_index/
      2026/
        20260101_20260331/
          page_0001.json
  periodic_reports/
    00126380/
      20260413000001/
        metadata.json
        document.zip
        xbrl.zip
```

### 5.2 Normalized Store

```text
data/normalized/
  periodic_report_index.json
  periodic_report_documents.json
  periodic_financial_snapshots.json
  backfill_state.json
  dart_archive.sqlite3
```

초기 단계에서는 JSON도 유지하되, 비교 질의의 기준 저장소는 점진적으로 `dart_archive.sqlite3`로 옮긴다.

### 5.3 Snapshot Tables

비교용 저장은 아래 엔터티를 기준으로 한다.

- `report_index`
  - receipt_no
  - corp_code
  - stock_code
  - report_name
  - report_family
  - fiscal_year
  - fiscal_month
  - receipt_date
  - amended_flag
  - latest_for_period
- `document_archive`
  - receipt_no
  - document_path
  - xbrl_path
  - fetched_at
  - parse_status
- `financial_snapshot`
  - corp_code
  - report_key
  - revenue
  - operating_income
  - net_income
  - operating_margin
  - net_margin
  - debt_ratio
  - short_term_borrowings
  - operating_cash_flow

## 6. Identity Rules

### 6.1 Physical Filing Key

물리적 공시 단위의 기준 키는 `receipt_no`다.

### 6.2 Logical Report Key

같은 기간의 정정 공시를 묶기 위한 논리 키를 별도로 둔다.

```text
logical_report_key =
  corp_code + report_family + fiscal_year + fiscal_month + statement_scope
```

### 6.3 Latest Selection Rule

- 정정 공시도 원본과 함께 모두 보관
- 다만 비교 분석 시에는 같은 `logical_report_key` 내 최신 `receipt_date`를 우선 사용
- 이전 판본은 감사 및 변경 이력 추적용으로 유지

## 7. Backfill Workflow

1. `corpCode` 최신화
2. 최근 5년 범위의 청크 계획 생성
3. 각 청크의 공시 인덱스 수집
4. 제목 기준으로 정기보고서만 필터링
5. `receipt_no` 중복 제거
6. 원문 및 XBRL 다운로드 큐 생성
7. 로컬 원문 저장
8. 핵심 재무 지표 정규화
9. 비교용 저장소 업데이트
10. 청크 상태를 `completed`로 변경

## 8. Resume and Checkpoint Design

백필은 반드시 재시작 가능해야 한다.

`backfill_state.json`에는 아래 정보를 저장한다.

- `plan_id`
- `lookback_years`
- `chunk_days`
- `started_at`
- `last_updated_at`
- `windows`

각 `window`는 아래 필드를 가진다.

- `window_id`
- `window_start`
- `window_end`
- `status`: pending / in_progress / completed / failed / skipped
- `page_cursor`
- `fetched_index_count`
- `selected_periodic_count`
- `downloaded_document_count`
- `downloaded_xbrl_count`
- `normalized_snapshot_count`
- `last_error`

## 9. Quality Rules

- 동일 `receipt_no`는 한 번만 인덱스에 저장
- 동일 `logical_report_key` 내 최신본을 별도 표시
- 원문 없는 스냅샷은 `incomplete` 상태 표시
- 재무 추출 실패 문서는 오류와 함께 별도 큐에 남김

## 10. Why This Design

이 구조를 택하는 이유는 다음과 같다.

- 최근 5년 정기보고서를 로컬에서 즉시 비교 가능
- 원문 재파싱이 가능해 추출 로직 개선 시 재사용 가능
- 증분 수집과 과거 백필을 분리할 수 있음
- 중단 후 재개가 가능해 장시간 작업에 적합

## 11. Implementation Order

1. 백필 설정 파일 정의
2. 청크 플래너 구현
3. 정기보고서 인덱스 백필러 구현
4. 원문/XBRL 아카이버 구현
5. 정규화 추출기 구현
6. 비교용 저장소 구현
7. 최신본 선택 로직 구현

## 12. Deferred Decisions

- XBRL을 항상 받는지, 실패 시 원문만 받을지
- 비교 저장소를 JSON에서 SQLite로 언제 전환할지
- 연결/개별 재무를 동시에 저장할지 우선순위를 둘지
