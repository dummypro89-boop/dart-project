# Source Layout

활성 구현은 `src/dart_stock_discovery/` 패키지 아래에 있다.

## Modules

- `cli.py`: 명령행 인터페이스와 서브커맨드 디스패치
- `config.py`: 환경 변수 기반 설정과 데이터 경로 구성
- `dart_api.py`: OpenDART API 호출, 상태 코드 처리, viewer URL 생성
- `models.py`: 공통 dataclass 모델 정의
- `storage.py`: JSON 읽기/쓰기와 병합, sync state 저장
- `collectors/`: 기업코드와 공시목록 수집
- `classifiers/`: 공시 제목 기반 분류 규칙과 배치 분류 실행
- `backfill/`: 정기보고서 백필 계획, 인덱스, 아카이브, 스냅샷, 비교
- `parsers/`: 정기보고서 원문 zip 파싱
- `explainers/`: 후보 카드와 WHY/RISK 생성
- `reports/`: JSON/Markdown 일간 리포트 생성

## Notes

- 문서에 언급된 `extractors`, `scorers`, `schemas` 계층은 현재 별도 패키지로 분리되어 있지 않다.
- 일부 설계 개념은 `backfill/`, `explainers/`, `reports/` 내부에 실장되어 있다.
- 엔트리포인트는 `dart_stock_discovery.__main__`에서 `cli.main()`을 호출하는 형태다.
