# dart-stock-discovery - Plan Document

> Version: 1.0.0 | Date: 2026-04-13 | Status: Draft
> Level: Starter

---

## 1. Overview

### 1.1 Purpose

DART 전자공시를 기반으로 기업의 개선 가능성과 악화 가능성을 조기에 판별하고, 각 후보 종목에 대해 `WHY / RISK`를 함께 제공하는 종목 발굴 시스템을 설계한다.

### 1.2 Background

공시 기반 분석은 기업의 실질 변화가 시장 가격에 완전히 반영되기 전에 근거를 확보할 수 있다는 장점이 있다. 다만 제목 중심 해석, 일회성 호재 과대평가, 회계 및 차입 리스크 과소평가가 빈번하므로, 재무/공시/환원/리스크를 함께 보는 구조가 필요하다.

## 2. Goals

### 2.1 Primary Goals

- [x] DART 공시에서 긍정 후보와 부정 후보를 동시에 찾는 기준을 정의한다
- [x] 재무 분석, 특이 공시, 정기보고서 비교를 하나의 후보 판정 흐름으로 통합한다
- [x] 후보 종목마다 `WHY / RISK`를 설명 가능한 형태로 출력한다

### 2.2 Non-Goals

- 실시간 자동매매 시스템 구축
- 시세, 뉴스, 커뮤니티 데이터까지 포함한 멀티소스 투자 모델 구축

## 3. Scope

### 3.1 In Scope

- DART 공시 수집과 정규화
- 정기보고서 백필 계획과 인덱스 구축
- 정기보고서 원문/XBRL 아카이브
- 정기보고서 스냅샷과 기업별 비교 뷰 생성
- 공시 제목 분류
- 긍정/부정/관찰/제외 후보 판정
- 일간 리포트 초안 정의

### 3.2 Out of Scope

- 매수/매도 가격 신호 생성
- 트레이딩 자동 실행
- 시장 레짐 자동 반영 로직 구현

## 4. Success Criteria

- [x] 긍정 후보, 부정 후보, 제외 후보의 판정 기준이 문서화됨
- [x] 점수 체계와 출력 포맷이 문서화됨
- [x] DART 수집, 정기보고서 백필, 후보 카드, 리포트 흐름의 기본 구현이 존재함
- [ ] 문서/패키징/테스트 정합성 정리 완료

## 5. Schedule

| Phase | Target Date | Status |
|-------|------------|--------|
| Plan | 2026-04-13 | Completed |
| Design | 2026-04-13 | Completed |
| Implementation | 2026-04-13 이후 | In Progress |
| Review | TBD | Pending |

## 6. Risks & Mitigations

| Risk | Impact | Probability | Mitigation |
|------|--------|-------------|------------|
| 제목만으로 공시를 오판 | High | High | 본문 수치와 연결 가능성을 반드시 재확인 |
| 일회성 실적을 구조 개선으로 오인 | High | Medium | 본업 매출, 수주 지속성, 현금흐름과 분리 평가 |
| 감사/희석 리스크를 과소평가 | High | Medium | 하드 필터와 별도 하방 점수 운영 |
| 시장 적합도를 과대평가 | Medium | Medium | 현재 구현에서는 시장 레짐을 핵심 판정 로직에 직접 연결하지 않음 |

## 7. References

- [README.md](../../../README.md)
- [Selection Criteria](../../selection-criteria.md)
- [Scoring Model](../../scoring-model.md)
- [Report Spec](../../report-spec.md)
- [Collection Strategy](../../collection-strategy.md)
