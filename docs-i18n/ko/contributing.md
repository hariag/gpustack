# TokenFlash에 기여하기 { #contributing-to-tokenflash }

TokenFlash에 기여해 주셔서 감사합니다.

[행동 강령](./code-of-conduct.md)을 읽고 준수하세요.

모델 실행 설정을 추가하거나 수정하려면 `recipes/CONTRIBUTING.md`를 참고하세요.

## 이슈 등록 { #filing-issues }

버그를 발견하거나 문제가 발생하면 먼저 기존 이슈를 검색하세요. 같은 문제가 이미 보고되었거나 해결 중일 수 있습니다.

관련 이슈가 없다면 새 이슈를 등록하세요. 원인을 파악하고 문제를 해결할 수 있도록 다음 정보를 최대한 자세히 적어 주세요.

- 소프트웨어 정보에는 TokenFlash 버전, 설치 방법, 운영 체제 정보 등을 포함합니다.
- 하드웨어 정보에는 노드와 GPU에 관한 정보 등을 포함합니다.
- 재현 단계에는 문제가 발생하기까지 수행한 작업을 가능한 한 자세히 적습니다.
- 로그를 첨부할 때는 서버와 워커의 관련 기록에서 비밀번호, 토큰, 개인 정보를 먼저 삭제하세요.

## 코드 기여 { #contributing-code }

개발 환경을 설정하는 방법은 [개발 가이드](./development.md)를 참고하세요.

간단한 수정은 바로 풀 리퀘스트(PR)를 제출해도 됩니다. 새 기능을 구현하거나 복잡한 버그를 수정하는 등 변경 범위가 크면 먼저 이슈를 열어 변경 내용과 이유를 설명하세요. 버그를 수정하는 경우 재현 방법도 알려 주세요.

## 문서 업데이트 { #updating-documentation }

문서를 수정하려면 `documentation` 레이블을 붙여 이슈를 등록하거나 풀 리퀘스트를 제출하세요.

`docs/`의 영어 문서를 원본으로 사용합니다. 중국어 간체, 일본어, 한국어 번역은 각각 `docs-i18n/zh/`, `docs-i18n/ja/`, `docs-i18n/ko/` 아래에서 같은 상대 경로에 저장합니다. 이미지 등 공용 자료는 `docs/`에서 가져옵니다. 언어를 바꿔도 같은 절로 이동할 수 있도록 `#installation`과 같은 영어 제목 ID를 그대로 유지하세요.

탐색 메뉴와 테마 문구는 `docs-i18n/mkdocs/zh.yml`, `docs-i18n/mkdocs/ja.yml`, `docs-i18n/mkdocs/ko.yml`에서 번역합니다. 명령어, 설정 키, 코드 예시, 링크 및 모델 이름은 그대로 유지하세요. 번역이 없거나 `translation_status: pending`으로 표시된 페이지에는 안내 문구와 영어 원문이 표시됩니다.

`make build-docs`로 네 언어의 문서를 모두 빌드합니다. `mkdocs serve` 또는 `make serve-docs`를 실행하면 `docs-i18n/`의 변경 사항을 `/`, `/zh/`, `/ja/`, `/ko/`에서 미리 볼 수 있습니다. `bash hack/build-docs.sh --offline`으로 오프라인 문서를 `tokenflash/help/`에 생성합니다. TokenFlash는 `/help/`와 `/help/<language>/`에서 문서를 제공합니다. 언어마다 로컬 검색 색인이 따로 있습니다.

`mkdocs build`와 `mike deploy`도 모든 언어를 처리합니다. 번역본은 `/latest/ja/`, `/2.3/ko/`처럼 버전별 디렉터리에 넣습니다. 로컬 빌드는 파일만 생성합니다. 기존 릴리스 절차에 따라 사이트 전체를 게시하세요.
