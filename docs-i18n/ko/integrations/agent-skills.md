# 에이전트 스킬 { #agent-skills }

## 프롬프트 하나로 연결 설정 { #one-prompt-bootstrap }

예시 URL을 사용 중인 TokenFlash 서버 URL로 바꾼 다음 아래 프롬프트를 Claude Code, Codex, OpenClaw 또는 Antigravity에 붙여 넣으세요.

> `https://tokenflash.example.com/llms.txt` 파일을 읽고 이 서버에 있는 링크를 따라가세요. 환경 변수 `TOKENFLASH_API_KEY`를 사용해 Streamable HTTP로 읽기 전용 `/mcp` 엔드포인트에 연결하고 `tools/list`로 권한을 확인하세요. 채팅에 키를 붙여 넣으라고 요청하거나 키를 출력하지 마세요. 스킬을 온라인으로 읽을지, `references/` 구조를 유지한 채 Markdown 파일 4개를 모두 로컬에 설치할지 먼저 저에게 물어보세요. 쓰기 전에 저장 경로를 확인하세요. 리소스를 변경하는 REST 요청을 보낼 때마다 영향을 설명하고 제 명시적인 승인을 받으세요.

## 기본 제공 스킬 { #bundled-skills }

| 스킬 | 포함된 파일 | 개요 |
| --- | --- | --- |
| `tokenflash-model-management` | `SKILL.md`, `references/api.md`, `references/gotchas.md`, `references/openclaw.md` | 에이전트가 TokenFlash 모델을 점검하고 배포, 확장 및 축소, 재시작, 라우팅, 벤치마크, 롤백, 문제 해결을 수행하도록 안내합니다. 프리필과 디코드가 분리된 배포도 지원합니다. 변경을 요청할 때마다 먼저 사용자에게 명시적인 승인을 받도록 안내합니다. |

## 스킬 검색 및 다운로드 엔드포인트 { #discovery-and-download-endpoints }

이 공개 경로는 정적 문서만 제공합니다. API 키가 필요하지 않으며 클러스터나 테넌트 데이터는 공개되지 않습니다.

- `GET /`의 응답 헤더 `Link: </llms.txt>; rel="describedby"`에서 시작 지점을 확인할 수 있습니다.
- `GET /llms.txt`는 [llms.txt v2.1](https://llmstxt.org/) 형식의 가이드를 반환합니다. 상대 링크의 절대 주소를 구할 때는 문서를 가져온 URL을 기준으로 합니다.
- `GET /skills/<name>/<file_path>`는 Markdown 파일을 반환합니다. 예를 들어 `/skills/tokenflash-model-management/SKILL.md`에서 스킬 문서를 받을 수 있습니다.

## 작동 모드 { #operating-modes }

`tokenflash-model-management` 스킬은 TokenFlash에 내장된 [어시스턴트](../user-guide/assistant.md)와 별도로 두 가지 작업 방식을 지원합니다.

1. **REST 전용 모드**에서는 `TOKENFLASH_URL`(끝에 슬래시 제외)과 `TOKENFLASH_API_KEY`를 설정하세요. `/v2`용 키에는 `management` 또는 `*` 범위가 필요합니다. `/v1` 추론 엔드포인트를 검증할 때 별도의 `inference` 범위 키를 사용하려면 `TOKENFLASH_INFERENCE_KEY`도 설정합니다.
2. **MCP와 스킬을 함께 사용(권장)** 같은 관리용 API 키로 에이전트를 TokenFlash의 읽기 전용 [MCP 서버](mcp-server.md)(`<tokenflash-server-url>/mcp`)에 연결한 다음 `tokenflash-model-management` 스킬을 온라인에서 읽거나 로컬에 설치합니다. 에이전트는 `/mcp` 도구로 클러스터 점검, 배포 및 PD 분리 계획 수립, 변경 사항 미리 보기, 요청 추적, 지정 범위의 로그와 메트릭 조회, 오프라인 문서 검색을 수행합니다. 사용자가 승인한 변경 작업과 추론 확인에는 REST를 사용합니다.

!!! note

    모델, 라우트, 평가, 리비전 및 벤치마크를 관리하려면 `management` 또는 `*` 범위가 있는 **조직 소유자** 또는 **플랫폼 관리자**의 API 키가 필요합니다. 특정 조직에 고정되지 않은 플랫폼 관리자 키라면 `X-Organization-Id: <org-id>` 헤더로 대상 조직을 지정할 수 있습니다.

## 스킬 설치 { #install-the-skill }

### TokenFlash 서버에서 직접 다운로드 { #direct-download-from-your-tokenflash-server }

읽기 전용 작업에서는 파일을 온라인으로 참조해도 됩니다. 직접 설치하려면 `skills_dir`을 에이전트의 스킬 디렉터리로 설정하세요. Claude Code는 `$HOME/.claude/skills`, OpenClaw는 `$HOME/.openclaw/workspace/skills`를 사용합니다. 아래 명령을 실행하면 같은 이름의 기존 파일 네 개를 덮어씁니다.

```bash
export TOKENFLASH_URL="https://tokenflash.example.com"
skills_dir="./.agents/skills"
name="tokenflash-model-management"
(
  set -e
  mkdir -p "$skills_dir/$name/references"
  for file in SKILL.md references/api.md references/gotchas.md references/openclaw.md; do
    curl -fsS "$TOKENFLASH_URL/skills/$name/$file" -o "$skills_dir/$name/$file"
  done
)
```

### 환경 변수 설정 { #configure-environment-variables }

에이전트를 시작하기 전에 셸에서 인증 정보를 환경 변수로 설정합니다.

`/v1` 검증에는 필요에 따라 별도의 추론용 키를 사용하세요.

```bash
export TOKENFLASH_URL="https://tokenflash.example.com"
export TOKENFLASH_API_KEY="tokenflash_your_management_api_key"
export TOKENFLASH_INFERENCE_KEY="tokenflash_your_inference_api_key"
```

OpenClaw에서는 설정 파일의 `skills.entries` 아래에 환경 변수를 선언할 수도 있습니다.

```json5
{
  skills: {
    entries: {
      "tokenflash-model-management": {
        enabled: true,
        env: {
          TOKENFLASH_URL: "https://tokenflash.example.com",
          TOKENFLASH_API_KEY: "tokenflash_your_management_api_key",
        },
      },
    },
  },
}
```

TokenFlash에서 호스팅하는 모델을 Claude Code 또는 OpenClaw의 언어 모델로 사용하려면 [Claude Code 연동](integrate-with-claude-code.md) 및 [OpenClaw 연동](integrate-with-openclaw.md)을 참조하세요.

## 승인 절차와 감사 기록 연결 { #approval-workflow-and-audit-correlation }

스킬은 에이전트에 사용자의 사전 승인을 받도록 지시합니다. TokenFlash 서버는 REST 호출 권한을 확인하지만 에이전트 대화에서 사용자가 직접 승인했는지는 확인할 수 없습니다. 필요한 권한만 부여한 API 키를 사용하고 에이전트에도 확인 절차를 설정하세요.

- **추가 확인이 필요 없는 읽기 전용 작업**에는 `GET` 조회, `/mcp` 도구 호출, 읽기 전용 배치 평가(`POST /v2/model-evaluations`)가 포함됩니다.
- **변경할 때마다 명시적 승인 받기** 그 밖의 `POST`, `PUT`, `DELETE` 요청이나 벤치마크 중지(`PATCH /v2/benchmarks/{id}/state`) 요청을 보내기 전에 에이전트는 대상 조직 및 리소스, 정확한 매개변수 또는 설정 변경 내역, 예상 영향(재시작, 서비스 중단, GPU 할당, 벤치마크 부하 등)을 제시하고 사용자의 명시적인 승인을 기다립니다.
- **결과가 불분명할 때는 상태부터 확인** 시간 초과가 발생하거나 응답만으로 결과를 판단하기 어려우면 생성, 재시작, 롤백, 벤치마크 변경 요청을 다시 보내기 전에 실제 리소스 상태를 확인합니다.
- **감사 헤더** 스킬은 외부 에이전트에 다음 헤더를 포함하도록 지시합니다.
  - `X-TokenFlash-Source: external-agent`
  - `X-TokenFlash-Correlation-Id: <uuid>`(선택 사항, 같은 작업 흐름에 속한 여러 요청을 연결하는 데 사용)

TokenFlash의 `ManagementAudit`는 모델 생성, 수정, 재시작, 삭제, 리비전 롤백, 라우트 변경 등 관리 작업이 수행될 때 클라이언트가 제공한 연관 정보와 서버에서 확인한 실행자, 조직, 대상 리소스, 처리 결과를 함께 기록합니다.

두 헤더는 모두 클라이언트가 지정합니다. 요청을 서로 연결하는 데 유용하지만 호출자 신원이나 사용자 승인을 증명할 수 없으며 같은 연관 ID를 다시 사용해도 중복 쓰기를 방지할 수 없습니다. 다음 예시는 모델 업데이트를 승인하고 요청 본문을 `approved-update.json`에 저장했다고 가정합니다. `MODEL_ID`에는 검토한 모델의 ID를 지정하고 `REVIEWED_UPDATED_AT`에는 검토 시점의 `GET /v2/models/{id}` 응답에서 확인한 `updated_at` 값을 그대로 입력합니다.

```bash
curl -fsS -X PUT "$TOKENFLASH_URL/v2/models/$MODEL_ID" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -H "X-TokenFlash-Expected-Updated-At: $REVIEWED_UPDATED_AT" \
  -H "Content-Type: application/json" \
  -H "X-TokenFlash-Source: external-agent" \
  -H "X-TokenFlash-Correlation-Id: 550e8400-e29b-41d4-a716-446655440000" \
  --data-binary @approved-update.json
```

## 관련 문서 { #related-documentation }

- [MCP 서버](mcp-server.md)에서는 외부 에이전트를 TokenFlash의 읽기 전용 `/mcp` Streamable HTTP 엔드포인트에 연결하는 방법을 설명합니다.
- [어시스턴트](../user-guide/assistant.md)에서는 TokenFlash 웹 UI에 내장된 어시스턴트 사용법을 설명합니다.
- [API 키 관리](../user-guide/api-key-management.md)에서는 `management` 및 `inference` 범위의 API 키를 만드는 방법을 설명합니다.
