# Collection Strategy

> Summary: DART 데이터 수집을 `전건 다운로드`가 아니라 `증분 인덱스 + 선별 상세조회 + 정기보고서 백필`로 운영하기 위한 규칙
>
> Author: Codex
> Created: 2026-04-13
> Status: Draft

---

## 1. Goal

수집 단계의 목적은 DART 전체 원문을 모두 저장하는 것이 아니라, 필요한 공시를 빠짐없이 추적하면서 요청량과 저장량을 통제하는 것이다.

## 2. Collection Layers

### 2.1 Reference Sync

- 대상: `corpCode.xml`
- 방식: 전체 다운로드
- 주기: 하루 1회 또는 주 1회
- 이유: 기업 고유번호는 기준 테이블이므로 전체 동기화 비용이 낮다

### 2.2 Index Sync

- 대상: `list.json`
- 방식: 날짜 범위 기반 증분 수집
- 주기: 매일 또는 매시간
- 이유: 시장 전체 공시 메타데이터를 인덱싱하고 필요한 공시만 후속 조회하기 위함

### 2.3 Title Classification

- 대상: 저장된 공시 메타데이터
- 방식: `disclosure-rules.yaml` 기반 제목 분류
- 목적: 상세 조회와 후속 흐름의 우선순위 결정

### 2.4 Periodic Report Backfill

- 대상: 최근 5년 이내 `사업보고서`, `반기보고서`, `분기보고서`
- 방식: 청크 기반 백필 + 로컬 원문 보관 + 스냅샷화
- 이유: 기업별 비교와 후보 판정의 기준 데이터이기 때문

## 3. Why Not Full Download

- 시장 전체 공시 원문을 전부 저장하면 요청량과 저장량이 빠르게 커진다
- 많은 공시는 종목 판별에 직접 쓰이지 않는다
- 제목 및 메타데이터 수준에서 우선순위를 정한 뒤 상세 조회하는 편이 효율적이다

## 4. Incremental Sync Rule

증분 수집은 `마지막 성공일`을 기준으로 한다.

1. 이전 성공일이 없으면 `LOOKBACK_DAYS`만큼 뒤에서 시작
2. 이전 성공일이 있으면 `OVERLAP_DAYS`만큼 겹쳐서 다시 수집
3. 새로 받은 공시는 `rcept_no` 기준으로 중복 제거
4. 성공 시 `sync_state.json`에 마지막 성공일 저장

겹침 수집을 넣는 이유는 같은 날짜 안에서도 정정공시, 지연 반영, 페이지 분산이 있을 수 있기 때문이다.

## 5. Detail Fetch Rule

현재 구현에서 상세 조회/원문 다운로드는 아래 흐름에서 수행된다.

- 정기보고서 백필 인덱스에 포함된 공시 아카이브
- 정기보고서 스냅샷 생성용 원문 파싱
- 필요 시 XBRL 다운로드

일반 공시의 세부 API 확장은 설계 주제이지만 현재 핵심 자동 흐름은 정기보고서 중심이다.

## 6. Storage Rule

- 원본 응답은 `data/raw/`에 저장
- 정규화 결과는 `data/normalized/`에 저장
- 동기화 상태는 `data/normalized/sync_state.json`에 저장
- 실행별 결과 요약은 `data/snapshots/`에 저장

## 7. API Usage Rule

- 기업코드 동기화는 전체 다운로드를 허용한다
- 공시목록은 페이지네이션으로 수집한다
- 회사별 전수 조회보다 시장 전체 인덱스 조회를 우선한다
- 정기보고서 원문/XBRL은 백필 계획과 archive 단계에서 선택적으로 요청한다

## 8. Current Execution Sequence

1. `sync-corp-codes`
2. `sync-disclosures`
3. `classify-disclosures`
4. `plan-periodic-backfill`
5. `sync-periodic-index`
6. `archive-periodic-reports`
7. `snapshot-periodic-reports`
8. `compare-periodic-reports`
9. `build-periodic-candidates`
10. `build-periodic-daily-report`

## 9. Periodic Report Policy

정기보고서는 일반 공시와 다르게 운영한다.

- 최근 5년 범위를 별도 백필한다
- 원문을 로컬에 보관한다
- 정정 공시는 삭제하지 않고 함께 유지한다
- 비교 분석에는 같은 기간의 최신본을 우선 사용한다
