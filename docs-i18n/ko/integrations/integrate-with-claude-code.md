# Claude Code 연동 { #integrate-with-claude-code }

Claude Code는 Anthropic의 코딩 에이전트입니다. TokenFlash의 Anthropic 호환 API를 지원하는 모델 라우트에 Claude Code를 연결한 다음 오프라인 토큰 사용량 계산기를 만들어 연동을 확인합니다.

## 사전 준비 { #prerequisites }

- VRAM이 합계 100GB 이상인 GPU 한 개 이상
- 설치되어 실행 중인 TokenFlash
- 모델 파일을 다운로드하기 위한 Hugging Face 또는 ModelScope 접근 권한

!!! note

    이 예시에서는 NVIDIA H200 GPU 한 개에서 FP8로 양자화된 `Qwen3-Coder-Next` 모델을 사용합니다.

## 모델 배포 { #deploy-the-model }

1. TokenFlash UI에서 **모델 서비스 → 모델 카탈로그**로 이동합니다.

2. `Qwen3-Coder-Next`를 검색하고 기본 설정으로 배포합니다.

3. 배포가 완료되면 Anthropic 호환 API를 사용해 추론할 수 있습니다.

## API 키 만들기 { #create-an-api-key }

1. **접근 제어 → API 키**에서 **API 키 추가**를 클릭합니다.

2. 이름을 입력한 후 **저장**을 클릭합니다.

3. API 키를 복사해 안전한 장소에 보관합니다.

## Claude Code 설치 { #install-claude-code }

[Claude Code 공식 문서](https://github.com/anthropics/claude-code)에 따라 시스템에 Claude Code를 설치합니다.

## CC-Switch 설치(선택 사항) { #install-cc-switch-optional }

여러 모델 공급자 사이를 전환하려면 CC-Switch와 같은 도구를 사용할 수 있습니다. 이 단계는 선택 사항입니다. Claude Code를 직접 설정하거나 다른 도구를 사용해도 됩니다.

[CC-Switch](https://github.com/farion1231/cc-switch) 문서의 안내에 따라 설치합니다.

## Claude Code에 TokenFlash 연결 설정 { #configure-claude-code-with-tokenflash }

1. CC-Switch를 열고 다음 설정으로 사용자 지정 공급자를 추가합니다.

   - **공급자 이름**은 `TokenFlash`로 지정합니다.
   - **API 엔드포인트**에는 TokenFlash 서버 URL을 입력합니다.
   - **API 키**에는 앞에서 만든 API 키를 입력합니다.

2. 모든 모델 항목에서 `qwen3-coder-next`를 사용하도록 설정합니다.

## 연동 테스트 { #test-the-integration }

1. 새 디렉터리를 만들고 Claude Code를 시작합니다.

   ```bash
   mkdir token-usage-demo && cd token-usage-demo
   claude
   ```

2. `/status` 명령으로 설정이 올바른지 확인합니다.

3. Claude Code에 HTML 파일 하나로 동작하는 오프라인 토큰 계산기를 만들어 달라고 요청하세요. 입력, 캐시 적중, 출력 토큰 수를 입력하면 캐시 미적중 입력 토큰 수, 전체 사용량, 캐시 적중률이 계산되어야 합니다. 캐시 적중 토큰은 입력에 포함됩니다. 0 이상의 정수만 허용하고 캐시 적중 토큰 수가 입력 토큰 수를 초과하면 오류를 표시합니다. 입력이 0이면 적중률은 0%로 표시합니다.

4. 생성된 HTML 파일을 브라우저에서 열고 아래의 가상 데이터를 입력해 결과를 확인하세요.

| 입력 | 캐시 적중 | 출력 | 캐시 미적중 입력 | 전체 사용량 | 적중률 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 400 | 200 | 600 | 1,200 | 40% |
| 0 | 0 | 20 | 0 | 20 | 0% |
| 50 | 80 | 10 | 입력 오류 | — | — |

## 요약 { #conclusion }

첫 번째 예시에서 입력 토큰 1,000개 중 400개가 캐시에 적중하므로 캐시 미적중 입력은 600개입니다. 입력에 출력 토큰 200개를 더하면 총 1,200개입니다. 적중률은 400을 1,000으로 나누어 계산합니다. 결과가 다르면 생성된 코드가 캐시 적중 토큰을 중복으로 더하는지 확인하세요.
