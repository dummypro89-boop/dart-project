# Scoring Model

> Summary: DART 공시 기반 종목 판별을 위한 양방향 점수 체계 정의
>
> Author: Codex
> Created: 2026-04-13
> Status: Draft

---

## 1. Score Philosophy

이 시스템은 `상승 가능성`과 `하락 가능성`을 동시에 본다.

- `Upside Score`: 좋아질 근거의 총합
- `Downside Score`: 나빠질 근거와 리스크의 총합
- `Net Score`: `Upside Score - Downside Score`

최종 판정은 `Net Score`와 하드 필터를 함께 사용한다.

## 2. Upside Score

| Item | Range | Description |
|------|-------|-------------|
| Catalyst Score | 0-25 | 공급계약, 투자, 주주환원, 사업 확장 등 직접적인 호재 신호 |
| Durability Score | 0-20 | 반복 가능성, 본업 연결성, 지속 가능성 |
| Earnings Linkage Score | 0-20 | 공시가 실제 매출/이익/현금흐름으로 연결될 가능성 |
| Financial Quality Score | 0-15 | 영업이익률, 순이익률, 영업현금흐름, 차입 부담 |
| Shareholder Return Score | 0-10 | 배당, 자사주 매입, 자사주 소각, 환원 정책 |
| Market Fit Score | 0-10 | 현재 시장 선호 스타일과의 정합성 |

`Upside Score` 최대값은 100점이다.

## 3. Downside Score

| Item | Range | Description |
|------|-------|-------------|
| Earnings Deterioration Risk | 0-20 | 매출/이익 악화, 수익성 하락, 현금흐름 저하 |
| Dilution Risk | 0-20 | 유상증자, CB, BW, 전환 행사 확대 |
| Audit and Accounting Risk | 0-25 | 감사 이슈, 회계 신뢰성, 계속기업 우려 |
| Leverage and Liquidity Risk | 0-20 | 부채비율, 단기차입금, 상환 부담 |
| Governance and Event Risk | 0-15 | 횡령/배임, 소송, 최대주주 불안정성 |

`Downside Score` 최대값은 100점이다.

## 4. Net Score

```text
Net Score = Upside Score - Downside Score
```

`Net Score` 범위는 `-100`부터 `+100`까지로 본다.

## 5. Decision Thresholds

| Net Score | Label | Meaning |
|-----------|-------|---------|
| 35 to 100 | Positive Candidate | 긍정 근거가 리스크보다 충분히 강함 |
| 15 to 34 | Watchlist Positive Bias | 긍정 방향이지만 추가 확인 필요 |
| -14 to 14 | Watchlist Neutral | 신호가 상충하거나 증거가 약함 |
| -34 to -15 | Watchlist Negative Bias | 부정 방향이지만 추가 확인 필요 |
| -100 to -35 | Negative Candidate | 부정 근거와 리스크가 충분히 강함 |

즉시 제외 규칙이 발동되면 점수와 관계없이 `Excluded`로 처리한다.

## 6. Interpretation Rules

- `Catalyst Score`가 높아도 `Earnings Linkage Score`가 낮으면 강한 긍정으로 올리지 않는다.
- `Shareholder Return Score`는 단독으로 강한 긍정 판정을 만들지 못한다.
- `Audit and Accounting Risk`는 가장 강한 감점 축으로 취급한다.
- `Leverage and Liquidity Risk`는 영업현금흐름과 함께 해석한다.

## 7. Confidence Layer

점수와 별개로 `Confidence`를 부여한다.

- `High`: 최근 공시, 재무 추세, 현금흐름, 사업 지속성 근거가 모두 존재
- `Medium`: 핵심 근거는 있으나 일부 보강 필요
- `Low`: 제목 또는 단일 근거 위주로 추정한 상태

최종 리포트에는 `Net Score`와 `Confidence`를 같이 표시한다.

## 8. Why and Risk Generation Rules

- `WHY`는 높은 점수를 준 항목 상위 2개를 중심으로 생성한다.
- `RISK`는 하방 점수 항목 상위 2개를 중심으로 생성한다.
- `Upside Score`와 `Downside Score`가 모두 높으면 `Watchlist` 우선으로 보수적으로 처리한다.
