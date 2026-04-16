# Test Layout

## Current Coverage

현재 테스트는 아래 영역을 다룬다.

- DART API 보조 로직과 상태 처리
- 공시 수집 윈도우 계산
- storage 병합/직렬화 로직
- 공시 제목 분류 규칙
- 정기보고서 백필 계획과 인덱스 구축
- 정기보고서 아카이브
- 정기보고서 문서 파싱과 스냅샷
- 기업별 비교 뷰 생성
- 후보 카드 생성
- 일간 리포트 출력

## Principle

- 네트워크 호출 대신 fake client, patch, temp directory를 우선 사용한다.
- 실제 공시 샘플을 축약한 fixture를 우선 사용한다.
- 외부 API 가용성에 의존하지 않는 테스트를 기본으로 한다.

## Current Gaps

이번 정리 기준으로 우선 메우려는 공백은 아래와 같다.

- CLI parser와 명령 디스패치
- collector sync 동작 전체
- config 설정 로딩
- storage read/write와 sync state round-trip
