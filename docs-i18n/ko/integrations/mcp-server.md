# MCP 서버 { #mcp-server }

TokenFlash는 상태를 유지하지 않는 **읽기 전용** [Model Context Protocol(MCP)](https://modelcontextprotocol.io/) 서버를 내장하고 있으며 Streamable HTTP로 `/mcp`에서 제공합니다. 외부 AI 에이전트와 IDE 클라이언트는 `/mcp`에 연결해 클러스터 리소스를 확인하고, 독립 실행형 배포나 프리필·디코드(PD) 분리 배포를 계획하며, 설정 변경 사항을 미리 볼 수 있습니다. 로그, 메트릭, 요청 추적을 분석하고 기본 제공 문서를 검색하는 등 내장 [어시스턴트](../user-guide/assistant.md)와 독립적으로 작업할 수 있습니다.

## 개요 { #overview }

- **엔드포인트**는 `<tokenflash-server-url>/mcp`입니다.
- **전송 방식**은 Streamable HTTP(`stateless=True`, JSON 응답)입니다.
- **읽기 전용 접근** — `/mcp`의 모든 도구는 `readOnlyHint: true` 및 `destructiveHint: false`로 표시되며 리소스를 변경할 수 없습니다. 표에서 **외부 조회**로 표시한 도구 10개는 `openWorldHint: true`를 반환합니다. 배포 평가 시 Hugging Face 또는 ModelScope에서 모델 메타데이터를 읽거나 진단 시 미리 설정한 Prometheus, Loki, Tempo 등의 서비스를 조회할 수 있습니다. 그 밖의 도구는 `openWorldHint: false`를 반환합니다. 이 속성은 동작을 나타내며 권한을 부여하지 않습니다. 승인된 변경을 적용하려면 별도의 권한으로 REST API를 호출해야 합니다. [에이전트 스킬](agent-skills.md)을 참고하세요.
- **권한에 따른 도구 필터링** — `tools/list`에는 호출자의 역할과 현재 조직에서 허용하는 도구만 표시됩니다.

## 인증 및 테넌트 범위 { #authentication-and-tenant-scope }

`/mcp`에 대한 모든 요청은 MCP 전송 계층에 전달되기 전에 인증을 거칩니다.

- **지원하는 인증 방식**
  - `Authorization: Bearer <api-key>` (권장)
  - `X-API-Key: <api-key>`
  - HTTP 기본 인증 또는 유효한 웹 콘솔 세션 쿠키
- **필수 API 키 범위**는 `management` 또는 `*`입니다. `inference` 범위만 있는 키는 거부됩니다. 일반 워커 계정과 시스템 계정은 `/mcp`에 접근할 수 없습니다. 기존 HTTP 기본 인증에서 사용하는 플랫폼 서버 토큰은 예외입니다. 외부 에이전트에는 범위가 제한된 API 키를 사용하세요. [API 키 관리](../user-guide/api-key-management.md)를 참고하세요.
- **조직 선택**
  - 조직에 연결된 API 키는 해당 조직의 범위에서만 작동합니다.
  - 특정 조직에 연결되지 않은 플랫폼 관리자 키는 요청 헤더에 `X-Organization-Id: <org-id>`를 추가해 대상 조직을 지정할 수 있습니다.

## 전송 보안(Host 및 Origin) { #transport-security-host-and-origin }

TokenFlash는 DNS 리바인딩과 교차 출처 요청의 악용을 방지하기 위해 `/mcp` 요청의 `Host` 및 `Origin` 헤더를 검증합니다.

- **Host 검증** — `--trusted-hosts`를 설정하지 않으면 기본값은 `*`이며 네이티브 MCP 클라이언트는 어떤 호스트 이름으로든 접속할 수 있습니다. `--trusted-hosts` 또는 `--server-external-url`을 설정하면 요청의 `Host` 헤더가 신뢰할 수 있는 호스트 목록의 항목 중 하나와 일치해야 합니다.
- **브라우저 `Origin` 검증** — 브라우저를 사용하지 않는 네이티브 클라이언트는 `Origin` 헤더를 보내지 않으므로 별도 설정이 필요 없습니다. 브라우저 기반 MCP 클라이언트가 보내는 `Origin` 헤더는 다음 중 하나와 일치해야 합니다.
  - `--trusted-hosts`에 지정한 호스트를 사용하는 HTTP 또는 HTTPS 출처
  - `--trusted-hosts`가 `*`인 경우 HTTP 루프백 출처(`http://localhost`, `http://127.0.0.1`, `http://[::1]`의 모든 포트)
  - `--server-external-url`의 출처
  - `--enable-cors`를 활성화한 경우 `--allow-origins`에 지정한 와일드카드가 없는 항목

옵션에 대한 자세한 내용은 [CLI 참조의 시작 명령](../cli-reference/start.md#server-options)을 참고하세요.

## 클라이언트 설정 { #client-configuration }

`https://tokenflash.example.com`은 TokenFlash 서버 URL로, `tokenflash_...`은 `management` 또는 `*` 범위의 API 키로 바꿉니다.

### Claude Code { #claude-code }

Claude Code CLI로 TokenFlash를 Streamable HTTP 방식의 MCP 서버로 등록합니다.

```bash
claude mcp add --transport http tokenflash https://tokenflash.example.com/mcp \
  --header "Authorization: Bearer tokenflash_your_management_api_key"
```

특정 조직에 연결되지 않은 플랫폼 관리자 키로 세션을 한 조직에 한정하려면 `--header "X-Organization-Id: <org-id>"`를 추가합니다.

### Codex { #codex }

Codex CLI로 TokenFlash를 Streamable HTTP 방식의 MCP 서버로 등록합니다. API 키를 저장한 환경 변수의 **이름**을 지정하세요.

```bash
export TOKENFLASH_API_KEY="tokenflash_your_management_api_key"
codex mcp add tokenflash \
  --url https://tokenflash.example.com/mcp \
  --bearer-token-env-var TOKENFLASH_API_KEY
```

또는 `~/.codex/config.toml`(프로젝트별 설정은 `.codex/config.toml`)에 직접 서버를 추가합니다.

```toml
[mcp_servers.tokenflash]
url = "https://tokenflash.example.com/mcp"
bearer_token_env_var = "TOKENFLASH_API_KEY"
```

특정 조직에 연결되지 않은 플랫폼 관리자 키의 사용 범위를 한 조직으로 제한하려면 `[mcp_servers.tokenflash]` 아래에 `http_headers = { "X-Organization-Id" = "<org-id>" }`를 추가합니다.

### Antigravity { #antigravity }

`~/.gemini/config/mcp_config.json`에 TokenFlash를 추가합니다. 워크스페이스별로 설정하려면 `.agents/mcp_config.json`를 사용합니다. **MCP 서버** > **Manage MCP 서버** > **View raw config** 또는 CLI의 `/mcp`로 설정 파일을 열 수도 있습니다.

```json
{
  "mcpServers": {
    "tokenflash": {
      "serverUrl": "https://tokenflash.example.com/mcp",
      "headers": {
        "Authorization": "Bearer tokenflash_your_management_api_key"
      }
    }
  }
}
```

특정 조직에 연결되지 않은 플랫폼 관리자 키로 세션을 한 조직에 한정하려면 `headers`에 `"X-Organization-Id": "<org-id>"`를 추가합니다.

### Streamable HTTP를 지원하는 일반 MCP 클라이언트(Cursor, VS Code 등) { #generic-streamable-http-mcp-clients-cursor-vs-code-etc }

```json
{
  "mcpServers": {
    "tokenflash": {
      "type": "http",
      "url": "https://tokenflash.example.com/mcp",
      "headers": {
        "Authorization": "Bearer tokenflash_your_management_api_key"
      }
    }
  }
}
```

### `curl`로 연결 확인 { #verify-connectivity-with-curl }

Streamable HTTP로 직접 인증을 테스트하고 사용 권한이 있는 도구 목록을 확인할 수 있습니다.

```bash
curl -sS https://tokenflash.example.com/mcp \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

## 사용 가능한 도구 { #available-tools }

`/mcp`는 TokenFlash 어시스턴트의 읽기 전용 도구 **30개**를 제공합니다. 웹 콘솔 전용 대화형 도구(`ask_user_questions`, `propose_deployment`, `propose_benchmark`, `enable_capabilities`)는 `/mcp`에서 제공하지 않습니다.

### 문서 및 설정 { #documentation-and-configuration }

| 도구 | 필요한 역할 | 설명 |
| --- | --- | --- |
| `search_docs` | 인증된 모든 사용자 | TokenFlash에 포함된 오프라인 문서(`/help/`)를 검색합니다. |
| `read_doc` | 인증된 모든 사용자 | 경로나 `/help/` URL을 지정해 오프라인 문서의 해당 부분을 읽습니다. 호출당 최대 6,144바이트까지 읽을 수 있습니다. |
| `lookup_runtime_config` | 인증된 모든 사용자 | 설치된 패키지에서 정적 런타임 설정 항목, 환경 변수, CLI 옵션 정의를 조회합니다. 민감한 기본값은 가려지며 실행 중인 서버의 비밀 정보는 노출되지 않습니다. |
| `get_deployment_guide` | 인증된 모든 사용자 | 주제별(`standard_deploy`, `pd_disaggregation`, `compatibility_rules`, `backend_parameters`)로 기본 제공 배포 절차서를 읽습니다. |

### 클러스터, 리소스 및 카탈로그 조회 { #cluster-resource-and-catalog-discovery }

| 도구 | 필요한 역할 | 설명 |
| --- | --- | --- |
| `get_resources` | 인증된 모든 사용자 | 조회 권한이 있는 클러스터, 워커, GPU 목록과 메모리 및 할당 정보를 확인합니다. |
| `inspect_cluster_context` | 인증된 모든 사용자 | 배포 가능한 클러스터, GPU, 백엔드 버전을 한 번에 조회합니다. 필요하면 모델이나 PD 배포 정보도 포함합니다. 조직 구성원은 카탈로그를 검색하고 조회 가능한 클러스터를 지정할 수 있지만 배포 가능한 클러스터와 모델 파일은 결과에 포함되지 않습니다. 조회 가능한 리소스는 `get_resources`로 확인합니다. |
| `get_deployments` | 조직 소유자 / 플랫폼 관리자 | 배포한 모델과 인스턴스 상태를 확인합니다. |
| `get_model_config` | 조직 소유자 / 플랫폼 관리자 | 모델 배포에서 편집할 수 있는 설정을 조회합니다. |
| `search_catalog` | 인증된 모든 사용자 | 모델 이름, 작업이나 기능을 나타내는 키워드 또는 범주로 모델 카탈로그를 검색하거나 탐색합니다. |
| `get_catalog_specs` | 인증된 모든 사용자 | 카탈로그 항목 ID로 배포 가능한 사양을 조회합니다. |
| `get_inference_backends` | 인증된 모든 사용자 | 사용 가능한 추론 백엔드와 버전을 나열합니다. |
| `resolve_pd_modes` | 인증된 모든 사용자 | 클러스터와 백엔드에서 지원하는 프리필·디코드 분리 모드와 라우터를 확인합니다. |
| `get_cluster_topology` | 인증된 모든 사용자 | 활성 상태인 클러스터 토폴로지 계층과 집계 도메인을 조회합니다. |
| `get_cache_services` | 조직 소유자 / 플랫폼 관리자 | 공유 KV 캐시 서비스 목록을 조회합니다. |
| `get_model_files` | 조직 소유자 / 플랫폼 관리자 | 캐시된 모델 파일 목록과 저장 위치를 조회합니다. |

### 배포, 변경 및 벤치마크 계획 { #deployment-change-and-benchmark-planning }

`/mcp`에서 모든 계획 도구는 상태를 유지하지 않는 읽기 전용 모드로 작동합니다. 실제로 변경하지 않고 배치 가능성을 평가하고 차이를 계산하며 매개변수를 검증합니다.

| 도구 | 필요한 역할 | 설명 |
| --- | --- | --- |
| `plan_deployment` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 독립 실행형 또는 PD 분리 배포를 계획하고 평가해 후보 사양과 정적 배치 미리 보기를 반환합니다. |
| `evaluate_deployment` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 대상 클러스터에서 배포 사양의 호환성과 리소스 요구 사항을 정적으로 평가합니다. |
| `propose_model_change` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 모델 수정(`config`), 복제본 수 변경(`replicas`), 재시작, 삭제 또는 이전 버전으로의 롤백(`revision`)을 실행하기 전에 매개변수 차이와 배치 결과를 미리 확인합니다. |
| `get_benchmarks` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 벤치마크 목록과 개별 실행 결과를 조회하고 기준 실행 결과와 비교합니다. |
| `plan_benchmark` | 조직 소유자 / 플랫폼 관리자 | 준비된 언어 모델의 벤치마크 계획을 검증합니다. 워크로드 매개변수가 없으면 원하는 조건을 묻는 질문을 반환합니다. |

### 진단, 메트릭 및 요청 추적 { #diagnostics-metrics-and-request-tracing }

| 도구 | 필요한 역할 | 설명 |
| --- | --- | --- |
| `inspect_model_diagnostics` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 모델 상태, 인스턴스 요약, 배치 정보, 제한된 범위의 로그, 감지한 장애 유형 및 이용 가능한 메트릭을 종합합니다. |
| `inspect_model_instance` | 조직 소유자 / 플랫폼 관리자 | 모델 인스턴스 하나의 상태, 배치 정보, 상위 모델 및 최근 로그를 확인합니다. |
| `get_model_instance_logs` | 조직 소유자 / 플랫폼 관리자 | 모델 인스턴스 로그의 일부를 조회합니다. 키워드나 재시작 차수로 필터링할 수 있습니다. |
| `get_resource_metrics` | 인증된 모든 사용자 | **외부 조회** · 워커나 GPU 장치의 과거 하드웨어 메트릭을 요약합니다. |
| `get_model_metrics` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 모델의 과거 추론 메트릭을 요약합니다. 첫 토큰 응답 시간(TTFT), 출력 토큰당 소요 시간(TPOT), 지연 시간 백분위수, 대기열 길이, KV 캐시, 선점 횟수, 접두사 캐시 등을 포함합니다. |
| `lookup_request_traces` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · 정확한 요청 ID, 조회 기간(기본값 `24h`), 진입 지점의 `instance_id`, `http_status` 또는 `min_duration_ms`로 플랫폼 요청 표본을 최대 10건까지 검색합니다. 최종 처리 결과는 상세 화면에서 확인합니다. |
| `inspect_request_trace` | 조직 소유자 / 플랫폼 관리자 | **외부 조회** · `trace_id`, `request_id` 또는 요청 추적 URL로 요청 하나를 조회해 게이트웨이, 프록시, PD 라우터, 대기열, 프리필, 디코드 단계별 지연 시간을 분석합니다. |

인스턴스 로그를 조회하는 세 가지 도구 모두 `log_round`에 `auto`(기본값), `current` 또는 `previous`를 지정할 수 있습니다.

### 플랫폼 관리 { #platform-administration }

| 도구 | 필요한 역할 | 설명 |
| --- | --- | --- |
| `inspect_system_health` | 플랫폼 관리자 | 데이터베이스 상태 확인 지연 시간, 이벤트 버스 대기열 포화도, 워커와 모델 인스턴스의 이상 여부, 로그 및 추적 기능을 점검해 제어 영역의 상태를 확인합니다. |
| `query_system_logs` | 플랫폼 관리자 | **외부 조회** · `TOKENFLASH_LOG_QUERY_URL`를 설정하면 내보낸 플랫폼 로그(`tokenflash.server`, `tokenflash.worker`, `higress`, `tokenflash.engine`)를 구조화된 필터로 검색합니다. [관측 가능성](../user-guide/observability.md#system-health-and-exported-log-queries)을 참고하세요. |
| `inspect_tokenflash_source` | 플랫폼 관리자 | 예외 발생 위치를 파악하기 위해 허용된 TokenFlash 패키지 소스에서 위치, 오류 메시지 또는 키워드에 해당하는 코드의 일부를 조회합니다. 호스트 파일을 임의로 읽을 수 없습니다. |

## 관련 문서 { #related-documentation }

- [에이전트 스킬 초기 설정 프롬프트](agent-skills.md#one-prompt-bootstrap)로 `/llms.txt`에서 `/mcp`를 찾고 기본 제공 스킬을 읽거나 설치합니다.
- [어시스턴트](../user-guide/assistant.md) — 대화형 확인 카드를 제공하는 웹 콘솔 내장 어시스턴트를 사용합니다.
- [관측 가능성](../user-guide/observability.md) — 진단 도구에 사용할 Prometheus, Tempo 및 Loki(`TOKENFLASH_LOG_QUERY_URL`)를 설정합니다.
