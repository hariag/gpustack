# 환경 변수 { #environment-variables }

환경 변수를 사용해 TokenFlash의 여러 설정을 지정할 수 있습니다.

대부분의 명령줄 매개변수는 이름을 대문자로 바꾸고 `TOKENFLASH_` 접두사를 붙인 환경 변수로도 설정합니다. 예를 들어 `--data-dir`은 `TOKENFLASH_DATA_DIR`로 설정할 수 있습니다.

환경 변수로 지정할 수 있는 명령줄 매개변수 목록은 [CLI 참조](cli-reference/start.md#available-environment-variables)에서 확인하세요.

### 우선순위 { #priority-order }

설정값은 다음 순서대로 적용됩니다. 위에 있는 항목일수록 우선순위가 높습니다.

1. 명령줄 인수
2. 환경 변수
3. 설정 파일
4. 설정 화면에서 저장해 활성화한 값(지원하는 항목에 한함)
5. 기본값

명령줄 인수는 환경 변수보다, 환경 변수는 설정 파일보다 우선합니다.

### 일반 설정 및 문제 해결 { #general-and-troubleshooting }

플랫폼 관리자로 **설정 → 일반 설정 및 문제 해결**을 엽니다. 배포 시 명시적으로 지정한 값이 우선 적용되며 해당 항목은 화면에서 읽기 전용으로 표시됩니다. 배포 시 지정한 값을 제거한 뒤 보류 중인 설정을 다시 적용하려면 내용을 확인하고 저장하세요.

- **외부 서버 URL**(`TOKENFLASH_SERVER_EXTERNAL_URL`)에 로그인 콜백과 클러스터 접속에 사용할 HTTPS 기본 URL을 입력합니다. URL을 저장하거나 지운 뒤에는 **모든 서버**를 다시 시작합니다.
- **기본 컨테이너 레지스트리**(`TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY`)에 `registry.example.com:5000/team`처럼 스킴을 제외한 레지스트리 주소를 입력합니다. 워커는 등록할 때 이 기본값을 받습니다. 변경 사항을 이후 배포에 적용하려면 기존 워커를 다시 시작합니다. 클러스터에 지정한 레지스트리가 우선합니다.
- **서버 로그 수준**은 배포 시 `TOKENFLASH_DEBUG`로 디버그 모드를 제어합니다. 각 서버는 5초마다 TokenFlash 애플리케이션 로그 수준이 바뀌었는지 확인합니다. 로그 수준이 `DEBUG` 또는 `TRACE`이면 디버그 모드가 켜지고, 디버그 모드를 끄면 `INFO`로 돌아갑니다. 워커 로그에는 영향을 주지 않습니다.

**업데이트 확인**으로 버전 정보를 조회하려면 `TOKENFLASH_UPDATE_CHECK_URL`에 버전 확인 주소를 지정하세요. 주소가 없으면 수동으로 확인해도 버전 정보를 가져올 수 없습니다. OTA 콘텐츠 미러(`TOKENFLASH_OTA_SERVER_URL`)와는 별도의 설정입니다. 같은 화면에서 모델 카탈로그, 백엔드, 라우터, KV 캐시 공급자의 업데이트 소스도 관리합니다.

## TokenFlash 핵심 환경 변수 { #tokenflash-core-environment-variables }

주로 외부 서비스와 연동할 때 사용하는 환경 변수입니다.

**적용 대상** 열은 환경 변수를 설정할 위치를 나타냅니다.

- **서버**는 TokenFlash 서버에 적용됩니다.
- **워커**는 TokenFlash 워커에 적용됩니다.
- **모델**은 모델 배포 설정에 적용됩니다.

### 프록시 설정 { #proxy-configuration }

| <div style="width:100px">변수</div> | 설명 | 기본값 | 적용 대상 |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- | ------- | --------------- |
| `HTTP_PROXY` | HTTP 프록시 URL입니다. 예를 들어 `http://proxy-server:port`를 사용할 수 있습니다. | (비어 있음) | 서버 및 워커 |
| `HTTPS_PROXY` | HTTPS 프록시 URL입니다. 예를 들어 `https://proxy-server:port`를 사용할 수 있습니다. | (비어 있음) | 서버 및 워커 |
| `NO_PROXY` | 프록시를 거치지 않을 호스트를 쉼표로 구분해 지정합니다. 예를 들어 `127.0.0.1,10.0.0.0/8,192.168.0.0/16,172.16.0.0/16,localhost,cluster.local`와 같이 입력합니다. | (비어 있음) | 서버 및 워커 |

### Hugging Face Hub { #hugging-face-hub }

| <div style="width:100px">변수</div> | 설명 | 기본값 | 적용 대상 |
| --------------------------------------- | -------------------------------------------------------- | ------- | --------------- |
| `HF_ENDPOINT` | Hugging Face Hub 엔드포인트입니다. 예를 들어 `https://hf-mirror.com`을 지정할 수 있습니다. | (비어 있음) | 서버 및 워커 |
| `HF_TOKEN` | Hugging Face Hub 액세스 토큰입니다. | (비어 있음) | 서버 및 워커 |

### 디버깅 { #debugging }

| 변수 | 설명 | 기본값 | 적용 대상 |
| --- | --- | --- | --- |
| `TOKENFLASH_DEBUG_ENABLE_TRACEMALLOC` | 시작할 때 Python 메모리 할당 추적을 활성화합니다. `--debug`와 별도로 동작하며 CPU와 메모리 사용량이 늘어납니다. 변경한 뒤 TokenFlash를 다시 시작하세요. | `false` | 서버 및 워커 |

### 서버 가비지 컬렉션 { #server-garbage-collection }

| 변수 | 설명 | 기본값 | 적용 대상 |
| --- | --- | --- | --- |
| `TOKENFLASH_SERVER_GC_THRESHOLD2` | 서버에서 `gc.set_threshold()`을 호출해 Python의 2세대 가비지 컬렉션 임계값을 설정합니다. 양의 정수를 지정하세요. 값이 유효하지 않으면 경고를 기록하고 기존 임계값을 유지합니다. | 미설정(Python의 현재 임계값) | 서버 |

임계값을 `500` 등으로 높이면 전체 가비지 컬렉션(GC) 빈도는 줄어들 수 있지만 메모리 사용량이 늘어날 수 있습니다. 변수를 설정하거나 제거한 뒤 서버를 다시 시작합니다. [서버 메트릭](user-guide/observability.md#server-metrics)에서 전체 GC로 인한 일시 정지 시간과 메모리 사용량을 확인하세요.

### 내장 Prometheus { #built-in-prometheus }

| 변수 | 설명 | 기본값 | 적용 대상 |
| --- | --- | --- | --- |
| `TOKENFLASH_BUILTIN_PROMETHEUS_RETENTION_TIME` | 메트릭의 최대 보관 기간입니다. 예를 들어 `90d`로 설정합니다(`--storage.tsdb.retention.time`). | (비어 있음) | 서버 |
| `TOKENFLASH_BUILTIN_PROMETHEUS_RETENTION_SIZE` | 메트릭 저장 공간의 상한입니다. 예를 들어 `80GB`로 설정합니다(`--storage.tsdb.retention.size`). | (비어 있음) | 서버 |

서버 컨테이너에 변수를 설정한 뒤 컨테이너를 다시 시작합니다. 값이 비어 있으면 해당 옵션이 전달되지 않습니다. 두 제한을 모두 설정하면 Prometheus는 먼저 도달한 한도를 적용합니다. 쓰기 전 로그(WAL)와 임시 파일에 필요한 디스크 공간을 남겨 두세요.

### 데이터베이스 설정 { #database-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| -------------------------- | -------------------------------------------- | ------- | ---------- |
| `TOKENFLASH_DB_ECHO` | 데이터베이스 쿼리 로깅을 활성화합니다. | `false` | 서버 |
| `TOKENFLASH_DB_POOL_SIZE` | 데이터베이스 연결 풀의 크기입니다. | `30` | 서버 |
| `TOKENFLASH_DB_MAX_OVERFLOW` | 연결 풀이 가득 찼을 때 추가로 허용할 수 있는 최대 연결 수입니다. | `20` | 서버 |
| `TOKENFLASH_DB_POOL_TIMEOUT` | 연결 풀에서 연결을 얻기 위해 대기하는 최대 시간(초)입니다. | `30` | 서버 |
| `TOKENFLASH_DB_POOL_RECYCLE` | 데이터베이스 연결을 교체하기 전까지의 사용 시간(초)입니다. | `1800` | 서버 |
| `TOKENFLASH_DB_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_SECONDS` | PostgreSQL의 `idle_in_transaction_session_timeout` 값(초)입니다. 트랜잭션을 열어 둔 채 유휴 상태가 된 세션을 종료해 연결 풀 고갈을 방지합니다. 실행 중인 쿼리에는 영향을 주지 않습니다. `0`으로 설정하면 비활성화됩니다. PostgreSQL 이외의 데이터베이스에서는 무시됩니다. | `28800` | 서버 |
| `TOKENFLASH_DATA_MIGRATION` | `true`로 설정하면 시작 시 데이터 디렉터리에 있는 기존 내장 SQLite 데이터베이스를 마이그레이션합니다. [마이그레이션](migration.md)을 참고하세요. | `false` | 서버 |

### 네트워크 설정 { #network-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------- | --------------- |
| `TOKENFLASH_PROXY_TIMEOUT_SECONDS` | 프록시를 거치는 추론 요청의 전체 처리 시간 상한(초)입니다. | `1800` | 서버 및 워커 |
| `TOKENFLASH_LOG_STREAM_TIMEOUT_SECONDS` | 워커에 모델 인스턴스, 벤치마크, KV 캐시의 실시간 로그를 요청할 때 적용하는 총 제한 시간(초)입니다. `0`으로 설정하면 총 제한 시간이 해제됩니다. 출력 없이 유휴 상태인 스트림에는 `TOKENFLASH_PROXY_TIMEOUT_SECONDS`에 지정된 시간 제한(기본값 `1800`초)이 계속 적용됩니다. | `TOKENFLASH_PROXY_TIMEOUT_SECONDS`의 값(기본값 `1800`초) | 서버 |
| `TOKENFLASH_PROXY_TTFT_TIMEOUT_SECONDS` | 스트리밍 응답의 첫 번째 청크를 기다리는 최대 시간(초)입니다. 대기열에서 기다리는 시간과 프리필 시간을 포함하므로 여유 있게 설정하세요. | `300` | 서버 및 워커 |
| `TOKENFLASH_PROXY_STREAM_IDLE_TIMEOUT_SECONDS` | 스트리밍 응답이 시작된 뒤 청크 간에 허용되는 최대 간격(초)입니다. 본문 전체를 마지막에 보내는 비스트리밍 응답에는 적용되지 않습니다. 긴 도구 호출 인수를 생성하는 동안 데이터를 보내지 않는 백엔드도 있으므로 여유 있게 설정하세요. `0`으로 설정하면 간격 검사가 비활성화되고 `TOKENFLASH_PROXY_TIMEOUT_SECONDS`만 적용됩니다. | `300` | 서버 및 워커 |
| `TOKENFLASH_PROXY_UPSTREAM_IDLE_TIMEOUT_SECONDS` | Higress의 업스트림 연결 풀에서 유휴 연결을 정리하기까지의 시간(초)입니다. 요청 처리 시간은 제한하지 않습니다. | `3` | 서버 |
| `TOKENFLASH_TUNNEL_COALESCE_MS` | 터널 모드에서 워커가 연속된 응답 청크를 하나의 메시지로 묶어 보내기 위해 기다리는 시간(밀리초)입니다. 묶음마다 추가되는 지연은 이 값을 넘지 않습니다. 한동안 데이터가 없다가 도착한 첫 청크는 곧바로 보냅니다. `0`이면 청크를 묶지 않습니다. | `5` | 워커 |
| `TOKENFLASH_TCP_CONNECTOR_LIMIT` | HTTP 클라이언트의 최대 TCP 연결 수입니다. | `1000` | 서버 및 워커 |
| `TOKENFLASH_SKIP_RESERVE_EPHEMERAL_PORTS` | 시작할 때 TokenFlash에 설정된 포트 범위를 `/proc/sys/net/ipv4/ip_local_reserved_ports`에 기록하는 단계를 건너뜁니다. 호스트가 이미 포트 예약을 관리하거나 예약으로 인해 임시 포트가 부족해질 수 있을 때 사용합니다. | `false` | 워커 |

### 서버 캐시 설정 { #server-cache-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ----------------------------------- | ---------------------------- | ------- | ---------- |
| `TOKENFLASH_SERVER_CACHE_TTL_SECONDS` | 서버 캐시의 유효 시간(TTL, 초)입니다. | `600` | 서버 |
| `TOKENFLASH_AUTH_CACHE_TTL_SECONDS` | 단일 노드 서버에서 커밋 후 무효화되는 인증 캐시(`UserService.get_by_id`, `APIKeyService.get_by_access_key`)의 유효 시간(초)입니다. 복제본이 여러 개일 때는 계속 `TOKENFLASH_SERVER_CACHE_TTL_SECONDS`를 사용합니다. ORM 훅을 거치지 않고 데이터베이스에서 인증 정보를 직접 변경하면 단일 노드에서는 반영에 최대 이 시간(기본값 1시간)이 걸릴 수 있습니다. | `3600` | 서버 |

### 인증 및 보안 { #authentication-security }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------- | --------------- |
| `TOKENFLASH_JWT_TOKEN_EXPIRE_MINUTES` | 웹 UI의 각 세션 토큰과 쿠키의 유효 기간(분)입니다. 1부터 525600까지 설정할 수 있습니다. 사용 중인 세션은 만료 전에 갱신할 수 있습니다. | `120` | 서버 |
| `TOKENFLASH_SYSTEM_SETTINGS_KEY` | 설정 화면에 저장한 인증 정보를 암호화하는 Fernet 키입니다. 명시적으로 지정한 값이 로컬 키보다 우선합니다. JWT 서명 키와 다른 키를 사용하세요. | (미설정) | 서버 |
| `TOKENFLASH_SYSTEM_SETTINGS_READ_ONLY` | 버전이 다른 서버가 함께 실행되는 동안 관리자가 시스템 설정을 변경하거나 테스트할 수 없도록 합니다. 기존 설정은 계속 적용됩니다. | `false` | 서버 |
| `TOKENFLASH_PROVIDER_TEST_EGRESS_ALLOWLIST` | 호출자가 지정하는 기본 URL에 접속하는 공급자 엔드포인트(`/get-models`, `/test-model`, `/test-decision-model`)의 허용 대상 목록입니다. CIDR, IP 주소, DNS 이름을 지정할 수 있습니다. 호스트 이름이 지정한 이름과 일치하거나 그 하위 도메인이거나, 이름을 해석한 모든 주소가 허용 범위에 있어야 합니다. 이외의 대상과 HTTP 또는 HTTPS가 아닌 URL은 거부됩니다. 비워 두면 이 목록에 따른 제한이 없습니다. 입력 예시는 `api.openai.com,10.0.1.0/24,vllm.internal.corp`입니다. | (비어 있음) | 서버 |
| `TOKENFLASH_WORKER_ALLOWED_MODEL_PATHS` | 워커의 `/files/*` 엔드포인트가 `cache_dir` 외에 조회할 수 있는 디렉터리의 절대 경로를 쉼표로 구분합니다. 목록이 있으면 모든 `/files/*` 요청은 심볼릭 링크를 해석한 뒤 허용된 디렉터리 또는 `cache_dir` 안에 있어야 합니다. 목록의 상대 경로, `..`을 포함하는 경로, 파일 시스템 루트는 무시합니다. 목록이 비어 있으면 `local_path`를 사용하는 기존 배포에서 `cache_dir` 외부 경로를 계속 사용할 수 있습니다. 단, `data_dir` 아래에서 `cache_dir` 외부에 있는 워커 상태 파일에는 접근할 수 없습니다. 입력 예시는 `/models,/mnt/nfs/models`입니다. | (비어 있음) | 워커 |

내장 데이터베이스를 사용하는 독립 Docker 서버에 키를 지정하지 않으면 처음 시작할 때 `<data_dir>/system_settings_key`을 만들고 재시작 시 다시 사용합니다. 이 파일을 데이터베이스와 별도로 백업하세요. 암호화된 설정이 있는 상태에서 키를 잃어버리거나 키가 손상되면 백업에서 복원해야 합니다. TokenFlash는 대체 키를 생성하지 않습니다.

Helm이나 외부 데이터베이스를 사용할 때는 인증 정보를 읽거나 저장하는 모든 서버에 동일한 영구 키를 `TOKENFLASH_SYSTEM_SETTINGS_KEY`로 지정하세요. Helm에서는 이 항목을 포함하는 Secret의 이름을 `server.settingsKeySecretName`에 설정합니다.

키를 교체하려면 모든 서버에 먼저 `old,new`를 적용한 다음 다시 모든 서버에 `new,old`를 적용합니다. 실제 키 값을 쉼표로 구분하세요. 새 데이터를 암호화할 때는 첫 번째 키만 사용합니다. 보류 중인 그룹을 포함해 암호화된 인증 정보가 있는 모든 그룹을 새 키로 다시 저장하고 새 키만으로 복호화할 수 있는지 확인할 때까지 이전 키를 보관하세요. 키 교체를 위해 보류 중인 그룹을 활성화하지 마세요.

### 게이트웨이 설정 { #gateway-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------- | ---------- |
| `TOKENFLASH_GATEWAY_PORT_CHECK_INTERVAL` | TokenFlash 서버가 내장 게이트웨이의 수신 포트를 확인하는 간격(초)입니다. | `2` | 서버 |
| `TOKENFLASH_GATEWAY_PORT_CHECK_RETRY_COUNT` | TokenFlash 서버가 내장 게이트웨이의 수신 포트 확인을 재시도하는 횟수입니다. | `300` | 서버 |
| `TOKENFLASH_GATEWAY_AUTH_RECONCILE_INTERVAL_SECONDS` | 서버가 게이트웨이에서 자체 인증할 API 키 목록을 데이터베이스에서 다시 계산하는 간격입니다. ORM을 거치지 않고 키를 삭제하면 이벤트가 발생하지 않으므로 공개 라우트에서는 삭제가 반영될 때까지 최대 이 시간이 걸릴 수 있습니다. | `30` | 서버 |
| `TOKENFLASH_GATEWAY_AUTH_ALLOW_CUSTOM_KEYS` | 사용자가 값을 직접 지정한 API 키를 게이트웨이에서 자체 인증할지 결정합니다. 비활성화해도 키는 사용할 수 있으며 요청마다 서버가 인증합니다. 활성화하면 게이트웨이 설정에 키의 해시가 저장됩니다. `custom` 유형에는 키의 무작위성에 대한 요구 사항이 없으므로 사용자가 직접 키를 지정하는 환경에서는 이 옵션을 끄세요. 게이트웨이 설정을 동기화할 때마다 이 값을 다시 읽으며 비활성화 시 이전에 등록한 사용자 지정 키도 게이트웨이 설정에서 제거됩니다. | `true` | 서버 |
| `TOKENFLASH_GATEWAY_AUTH_MAX_CR_BYTES` | 서버가 게이트웨이 인증 플러그인에 기록하는 키 테이블과 공개 라우트 규칙의 최대 크기(바이트)입니다. etcd의 객체 크기 제한인 약 1.5MiB보다 작게 설정하세요. 상한을 초과하는 키는 요청마다 서버에서 인증합니다. | `1100000` | 서버 |
| `TOKENFLASH_GATEWAY_TLS_MIN_PROTOCOL_VERSION` | 게이트웨이의 HTTPS 리스너가 허용하는 최소 TLS 버전입니다. `TLSv1.0`, `TLSv1.1`, `TLSv1.2`, `TLSv1.3` 중에서 지정합니다. 다른 값은 시작 시 거부됩니다. 비워 두면 TLS 1.0 및 1.1을 허용하는 Higress 기본값이 유지됩니다. `incluster` 모드에서는 무시됩니다. 아래 설명을 참고하세요. | (비어 있음) | 서버 |
| `TOKENFLASH_GATEWAY_TLS_MAX_PROTOCOL_VERSION` | 해당 리스너가 허용하는 최대 TLS 버전입니다. 지정할 수 있는 값과 적용 범위는 최소 버전과 같으며 보통은 지정할 필요가 없습니다. | (비어 있음) | 서버 |

TLS 프로토콜 버전 설정은 `TOKENFLASH_GATEWAY_MIRROR_INGRESS_NAME`로 지정한 인그레스에 기록됩니다. TokenFlash가 LLM 라우트용으로 생성하는 각 인그레스는 이 설정의 하한과 상한을 복사합니다. `incluster` 모드에서는 Helm 차트가 해당 인그레스를 관리하므로 차트의 `server.ingress.tls.minProtocolVersion` 및 `maxProtocolVersion`를 설정하세요. 이 모드에서 환경 변수를 지정하면 경고가 기록되고 값이 무시됩니다. 변경 내용은 기준 인그레스에 즉시 반영되며 기존 LLM 라우트에는 다음 동기화 시 반영됩니다. 모든 라우트에 즉시 적용하려면 서버를 다시 시작하세요.

게이트웨이 **플러그인 내부 설정**은 설정 파일의 `gateway_plugin` 아래에 지정합니다. 설정 파일의 값은 다음 동기화 시 반영되고 환경 변수는 서버를 다시 시작할 때 반영됩니다. 아래 두 변수는 설정 파일로 옮겨져 더 이상 사용을 권장하지 않습니다. 업그레이드 후에도 기존 값을 유지할 수 있도록 환경 변수 값을 기본값으로 사용하며, 설정 파일에 값이 있으면 그 값이 우선합니다. 두 환경 변수 중 하나라도 지정하면 경고가 기록됩니다.

| 사용 중단 예정 변수 | 설명 | 대체 설정 | 기본값 | 적용 대상 |
| ----------------------------------------------------- | -------------------------------------------------------- | ---------------------------------------------------------- | ------------------------------------ | ---------- |
| `TOKENFLASH_HIGRESS_EXT_AUTH_TIMEOUT_MS` | 게이트웨이에서 인증을 요청할 때 적용하는 제한 시간(밀리초)입니다. | `gateway_plugin.tokenflash-ext-auth.config.authz.timeout` | `30000` | 서버 |
| `TOKENFLASH_GATEWAY_AI_STATISTICS_PLUGIN_CONTENT_TYPES` | 토큰 사용량을 집계할 콘텐츠 유형을 쉼표로 구분한 목록입니다. | `gateway_plugin.ai-statistics.config.enable_content_types` | `application/json,text/event-stream` | 서버 |

### 추론 관측 가능성 설정 { #inference-observability-configuration }

| 변수 | 설명 | 기본값 | 적용 범위 |
| --- | --- | --- | --- |
| `TOKENFLASH_MANAGED_TRACE_EXPORT` | 내장 Tempo를 사용해 설정 화면에서 관리하는 트레이스 파이프라인을 활성화합니다. | `false` | 서버 |
| `TOKENFLASH_MANAGED_LOG_EXPORT` | 설정 화면에서 관리하는 로그 파이프라인에 구조화된 로깅을 활성화합니다. | `false` | 서버 및 워커 |
| `TOKENFLASH_DISABLE_TRACING` | TokenFlash가 관리하는 추적 데이터 내보내기와 내장 Tempo를 비활성화합니다. | `false` | 서버 및 워커 |
| `TOKENFLASH_TRACE_OTLP_ENDPOINT` | 트레이스를 내보낼 외부 OTLP/gRPC 수신기의 `host:port`입니다. 지정하면 기본 내장 Tempo 수신기를 대체합니다. | — | 서버 및 워커 |
| `TOKENFLASH_TRACE_ADVERTISE_ENDPOINT` | 새 워커 등록 명령에 포함되는 외부 OTLP/gRPC 수신기의 `host:port`입니다. 내장 Tempo를 사용하는 등 서버의 트레이스 수집 기능이 활성화된 경우에는 이 설정을 무시합니다. | — | 서버 |
| `TOKENFLASH_TRACE_QUERY_URL` | 배포 상세 화면에서 트레이스를 조회할 때 사용하는 Tempo의 HTTP(S) 기본 URL입니다. | — | 서버 |
| `TOKENFLASH_TRACE_INGEST_PORT` | 인증된 워커의 업로드를 받는 트레이스 수집 프로세스의 내부 HTTP 포트입니다. 내부 네트워크에서만 접근할 수 있도록 설정하세요. | `30082` | 서버 |
| `TOKENFLASH_WORKER_TRACE_INGEST_PORT` | 워커가 트레이스를 업로드할 서버 호스트의 포트입니다. 내장 Tempo와 기본 서버 URL을 사용하는 동일 릴리스의 워커에는 Helm이 이 값을 설정합니다. 이 포트 지정은 HTTP에만 적용되며 HTTPS 업로드에는 설정된 게이트웨이 URL을 사용합니다. | — | 워커 |
| `TOKENFLASH_LOG_OTLP_ENDPOINT` | `http://<collector-host>:4318/v1/logs`와 같이 OTLP/HTTP 로그 수집 URL 전체를 지정합니다. 값을 설정하면 구조화된 로그 내보내기가 활성화됩니다. | — | 서버 및 워커 |
| `TOKENFLASH_LOG_QUERY_URL` | `GET /v2/system/logs`와 어시스턴트 또는 MCP의 `query_system_logs` 도구로 내보낸 플랫폼 로그를 조회할 때 사용하는 Loki의 HTTP(S) 기본 URL입니다. [시스템 상태 및 내보낸 로그 조회](user-guide/observability.md#system-health-and-exported-log-queries)를 참고하세요. | — | 서버 |
| `TOKENFLASH_LOG_QUERY_AUTHORIZATION` | HTTPS로 Loki 로그를 조회할 때 사용하는 `Authorization` 헤더 값입니다. `TOKENFLASH_LOG_QUERY_URL`에 `https://`로 시작하는 주소를 지정해야 합니다. | — | 서버 |
| `TOKENFLASH_LOG_QUERY_CA_FILE` | HTTPS로 Loki 로그를 조회할 때 서버 인증서를 검증하는 사용자 지정 CA 번들 경로입니다. `TOKENFLASH_LOG_QUERY_URL`에 `https://`로 시작하는 주소를 지정해야 합니다. | — | 서버 |
| `TOKENFLASH_LOG_REDACT_PATTERNS` | 내보내는 로그에서 일치하는 내용을 마스킹할 RE2 정규식의 JSON 배열입니다. 빈 정규식은 허용되지 않습니다. [내보내는 로그 마스킹](user-guide/observability.md#redact-exported-logs)을 참고하세요. | `[]` | 서버 및 워커 |

### 트레이스 저장소 설정 { #trace-storage-configuration }

| 변수 | 설명 | 기본값 | 적용 범위 |
| --- | --- | --- | --- |
| `TOKENFLASH_BUILTIN_TEMPO_OTLP_LISTEN_ADDRESS` | Docker에 내장된 Tempo의 OTLP/gRPC 수신기가 사용할 IP 주소입니다(기본 포트 `4317`). 원격 워커를 사용할 때는 기본 루프백 주소를 유지하세요. 워커의 로컬 트레이스 프록시는 인증이 필요한 서버 API를 통해 스팬을 전송하며 Tempo 클라이언트 인증서는 서버에 보관됩니다. | `127.0.0.1` | 서버 |
| `TOKENFLASH_BUILTIN_TEMPO_RETENTION` | Docker에 내장된 Tempo의 블록 보관 기간입니다. `72h`처럼 Go에서 지원하는 시간 형식으로 양수 값을 지정하세요. 값이 유효하지 않으면 경고를 기록하고 `168h`를 사용합니다. [추론 로그 및 트레이스](user-guide/observability.md#inference-logs-and-traces)를 참고하세요. | `168h` | 서버 |

### 사용량 추적 설정 { #usage-tracking-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ | ---------- |
| `TOKENFLASH_TIMEZONE` | 모든 사용량 화면에서 시간 구간을 나누고 마지막 활동 시각과 이벤트 시각을 표시할 때 사용하는 플랫폼 공통 IANA 시간대입니다(예: `Asia/Shanghai`). 자세한 내용은 아래 참고 사항을 확인하세요. 비워 두면 운영 체제의 현지 시간대(`TZ` 또는 `/etc/localtime`)를 사용합니다. 기존 `TOKENFLASH_USAGE_ROLLUP_TIMEZONE`도 별칭으로 계속 사용할 수 있습니다. | (비어 있음) | 서버 |
| `TOKENFLASH_USAGE_ESTIMATED_BYTES_PER_INPUT_TOKEN` | 게이트웨이 보고서에 `completed=false`로 표시되고 `input_token` 값이 없을 때 프롬프트 토큰 수를 추정하기 위해 바이트 수를 나누는 값입니다. 기본값은 주로 영어를 처리하는 GPT 계열 토크나이저에 맞춰져 있습니다. 한중일 텍스트가 많다면 `2` 등으로 낮추세요. | `4` | 서버 |
| `TOKENFLASH_USAGE_ESTIMATED_TOKENS_PER_OUTPUT_CHUNK` | 스트림이 완료되지 않고 `output_token` 값이 없을 때 출력 토큰 수를 추정하기 위해 청크 수에 곱하는 값입니다. | `1` | 서버 |
| `TOKENFLASH_USAGE_DETAILS_RETENTION_MONTHS` | 요청별 감사 테이블 `model_usage_details`의 보관 기간입니다. `COALESCE(completed_at, created_at)` 기준으로 이 기간이 지난 행은 리더에서만 실행되는 보관 작업이 `model_usage_details_archive`로 옮깁니다. | `13` | 서버 |
| `TOKENFLASH_USAGE_DETAILS_ARCHIVE_CRON` | 사용량 상세 기록을 정기적으로 보관하는 일정의 Cron 표현식(UTC)입니다. 이 일정과 별개로 서버가 시작될 때도 한 번 실행됩니다. | `0 3 * * *` | 서버 |
| `TOKENFLASH_USAGE_DETAILS_ARCHIVE_BATCH_SIZE` | 한 번에 보관할 행 수입니다. 배치를 작게 하면 복제 지연에 민감한 환경에서 트랜잭션을 짧게 유지할 수 있고, 크게 하면 데이터베이스와 통신하는 횟수를 줄일 수 있습니다. | `1000` | 서버 |
| `TOKENFLASH_USAGE_DETAILS_BUFFER_MAX_SIZE` | 다음 저장 시점까지 요청별 상세 기록을 메모리에 보관하는 버퍼의 상한입니다. 데이터베이스 중단이나 스키마 불일치 등으로 기록에 계속 실패해도 메모리 사용량이 무한히 늘어나지 않도록 제한합니다. 상한을 초과하면 가장 오래된 보고서부터 폐기하므로 해당 감사 기록과 사용량 모두 누락됩니다. `WARNING` 로그는 빈도를 제한해 남깁니다. | `100000` | 서버 |
| `TOKENFLASH_RESOURCE_USAGE_TICK_SECONDS` | 인스턴스 사용량 수집기의 실행 간격(초)입니다. 이전 실행 이후 수명 주기 이벤트가 없었던 장기 실행 GPU 및 CPU 인스턴스의 누적 가동 시간을 저장합니다. | `300` | 서버 |
| `TOKENFLASH_STORAGE_USAGE_TICK_SECONDS` | 영구 볼륨(스토리지) 사용량 수집기의 실행 간격(초)입니다. | `300` | 서버 |
| `TOKENFLASH_METERED_USAGE_SEAL_GRACE_SECONDS` | 시간별 구간이 끝난 뒤 집계를 확정하기까지 기다리는 유예 시간(초)입니다. `now >= bucket_end + grace` 조건을 만족하는 시점에 확정해 늦게 도착한 이벤트와 시계 오차를 반영합니다. 수집기 실행 간격보다 길게 설정하세요. 확정된 구간은 변경할 수 없습니다. | `900` | 서버 |
| `TOKENFLASH_METERED_USAGE_RETENTION_MONTHS` | 시간별 리소스 사용량 집계 테이블 `metered_usage`의 보관 기간입니다. 리더에서만 실행되는 보관 작업이 이 기간이 지난 확정 행을 `metered_usage_archive`로 옮깁니다. 수집기가 정산 대상으로 삼는 기간보다 충분히 길게 설정하세요. | `13` | 서버 |
| `TOKENFLASH_METERED_USAGE_ARCHIVE_CRON` | 계량한 사용량을 정기적으로 보관하는 일정의 Cron 표현식(UTC)입니다. 이 일정과 별개로 서버가 시작될 때도 한 번 실행됩니다. | `0 4 * * *` | 서버 |
| `TOKENFLASH_METERED_USAGE_ARCHIVE_BATCH_SIZE` | 계량한 사용량을 보관할 때 한 번에 옮길 행 수입니다. 배치가 작으면 트랜잭션이 짧아지고, 크면 데이터베이스와 통신하는 횟수가 줄어듭니다. | `5000` | 서버 |
| `TOKENFLASH_USAGE_EVENTS_RETENTION_MONTHS` | 리소스 수명 주기 및 감사 로그 테이블 `resource_events`의 보관 기간입니다. 리더에서만 실행되는 보관 작업이 이 기간이 지난 행을 `resource_events_archive`로 옮깁니다. | `13` | 서버 |
| `TOKENFLASH_USAGE_EVENTS_ARCHIVE_CRON` | 리소스 이벤트를 정기적으로 보관하는 일정의 Cron 표현식(UTC)입니다. 이 일정과 별개로 서버가 시작될 때도 한 번 실행됩니다. | `30 3 * * *` | 서버 |
| `TOKENFLASH_USAGE_EVENTS_ARCHIVE_BATCH_SIZE` | 리소스 이벤트를 보관할 때 한 번에 옮길 행 수입니다. | `5000` | 서버 |
| `TOKENFLASH_USAGE_BREAKDOWN_MAX_NO_PAGINATION_ROWS` | 페이지를 나누지 않는 상세 조회(`page=-1`)에서 반환할 수 있는 최대 구간 수입니다. 추세 차트와 내보내기는 전체 시계열을 한 번에 가져옵니다. 상한을 초과하면 결과 일부만 반환하지 않고 HTTP 400 오류로 요청을 거부합니다. 대시보드의 조회 범위가 넓으면 값을 높이고 메모리 사용량을 제한하려면 낮추세요. | `50000` | 서버 |
| `TOKENFLASH_USAGE_EXPORT_MAX_ROWS` | 사용량 내보내기 시 시트별 최대 행 수입니다. 시트 하나라도 한도를 넘으면 내보내기가 거부됩니다. 단, 요청에 `split: auto`를 지정하면 행을 여러 파일로 나눠 하나의 아카이브로 반환하므로 전체 행 수가 이 값을 넘을 수 있습니다. 데이터베이스가 먼저 각 결과 전체를 계산하므로 값을 높일 때는 주의하세요. | `100000` | 서버 |
| `TOKENFLASH_USAGE_EXPORT_SOFT_ROWS` | 가장 큰 시트의 행 수가 이 값을 넘으면 화면에 사용량을 내보내는 데 시간이 걸릴 수 있다는 경고가 표시됩니다. 내보내기는 계속 진행됩니다. | `10000` | 서버 |

!!! note "`TOKENFLASH_TIMEZONE`의 적용 범위와 일광 절약 시간제"

    공통 시간대는 `model_usages`의 일별 토큰 집계, GPU 및 스토리지의 시간 구간, 마지막 활동 시각과 리소스 이벤트 시각 등 모든 사용량 화면에 적용됩니다. **일광 절약 시간제(DST)**를 사용하는 지역에서는 다음 두 가지에 유의하세요.

    - DST 전환 시점 전후에는 이벤트의 표시 날짜와 해당 이벤트가 집계되는 날짜가 다를 수 있습니다.
    - DST 전환 후 같은 과거 기간을 다시 조회하면 이전 기록이 한 시간 차이로 다른 구간에 집계되어 결과가 달라질 수 있습니다.

    UTC나 `Asia/Shanghai`처럼 DST를 적용하지 않는 시간대에서는 이 문제가 발생하지 않습니다.

### 클러스터 설정 { #cluster-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------- | ------- | ---------- |
| `TOKENFLASH_DEFAULT_CLUSTER_KUBERNETES` | 이 변수가 설정된 상태에서 기본 클러스터가 자동으로 생성되면 `Kubernetes` 공급자를 사용합니다. | `false` | 서버 |

### 콘텐츠 소스 설정 { #content-source-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------- | ---------- |
| `TOKENFLASH_MODEL_CATALOG_SOURCE` | 패키지에 포함된 카탈로그와 공식 OTA 카탈로그의 모델 허브를 선택합니다. `modelscope` 또는 `huggingface`를 지정하면 연결 확인을 건너뜁니다. `auto`에서는 서버가 ModelScope에는 연결할 수 있고 Hugging Face에는 연결할 수 없는 경우에만 ModelScope를 사용합니다. `--model-catalog-file`을 명시하면 패키지의 카탈로그보다 우선합니다. | `auto` | 서버 |
| `TOKENFLASH_BOOTSTRAP_WITH_EMBEDDED_SOURCES` | `true`로 설정하면 새 공식 소스의 초기 콘텐츠로 패키지에 포함된 자료를 사용합니다. 기존 소스나 관리자가 이후에 선택한 설정에는 영향을 주지 않습니다. | `false`(개발 빌드에서는 `true`) | 서버 |
| `TOKENFLASH_OTA_SERVER_URL` | 색인과 콘텐츠 파일을 제공하는 OTA 미러의 기본 URL입니다. 값을 지정하지 않으면 공식 소스를 원격으로 갱신하지 않습니다. 사용자 지정 소스에는 별도로 설정한 URL을 사용합니다. | (비어 있음) | 서버 |

### 스케줄러 설정 { #scheduler-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| --------------------------------------------------- | --------------------------------------------------------------------------- | ------- | ---------- |
| `TOKENFLASH_SCHEDULER_VALIDATION` | 모든 배포에 대한 엔진 호환성 검사에 `strict` 또는 `warn`를 적용합니다. 비워 두면 모델과 역할의 개별 설정을 따릅니다. | (미설정) | 서버 |
| `TOKENFLASH_SCHEDULER_SCALE_UP_PLACEMENT_MAX_SCORE` | 스케줄러가 배치 위치를 평가할 때 부여할 수 있는 최대 점수입니다. | `100` | 서버 |
| `TOKENFLASH_SCHEDULER_SCALE_UP_LOCALITY_MAX_SCORE` | 모델 파일이 이미 있는 경우 배치 점수에 추가할 수 있는 최대 지역성 점수입니다. | `5` | 서버 |
| `TOKENFLASH_SCHEDULER_SCALE_DOWN_STATUS_MAX_SCORE` | 축소 시 상태 점수가 기여하는 최대 비중(정규화한 값)입니다. | `100` | 서버 |
| `TOKENFLASH_SCHEDULER_SCALE_DOWN_OFFLOAD_MAX_SCORE` | 축소 시 오프로딩 점수가 기여하는 최대 비중(정규화한 값)입니다. | `10` | 서버 |
| `TOKENFLASH_SCHEDULER_SCALE_DOWN_PLACEMENT_MAX_SCORE` | 축소 시 배치 점수가 기여하는 최대 비중(정규화한 값)입니다. | `1` | 서버 |
| `TOKENFLASH_SCALING_SCHEDULER_INTERVAL` | 예약된 시간대에 따라 모델별 복제본 수를 다시 계산하는 간격(초)입니다. 스케줄러는 현재 상태를 기준으로 필요한 복제본 수를 계산하므로 이 간격은 시간대 변경을 감지하는 데 걸리는 시간에만 영향을 줍니다. 최솟값은 `1`초입니다. | `30` | 서버 |

#### 엔진 호환성 검사 { #engine-compatibility-checks }

추론 엔진이 지원하는 구성을 시험하려면 모델이나 `roles` 항목의 `scheduler_validation`을 `warn`으로 설정하세요. 예를 들어 비전 어텐션 헤드 수를 패딩할 수 있는 엔진은 헤드가 16개여도 `--tensor-parallel-size=3`을 허용할 수 있습니다. TokenFlash는 요청한 병렬도를 유지하고 불일치 경고를 표시합니다. GPU 수를 자동으로 정하는 경우에는 계속 호환되는 병렬도를 찾습니다.

서버의 `--scheduler-validation` 옵션이 모델과 역할의 개별 설정보다 우선합니다. 환경 변수 값이 비어 있거나 공백만 있으면 YAML 설정을 사용합니다. YAML 값도 비어 있으면 서버 정책이 지정되지 않습니다. 서버 정책이 적용되는 동안에는 수정해도 기존의 개별 설정이 유지되고 새 배포에는 개별 설정이 저장되지 않습니다. 서버 정책을 해제하면 자체 설정이 없는 역할은 모델 설정을 상속합니다. 개별 설정을 지우려면 `null`을 지정하세요. 두 역할을 함께 검사할 때는 양쪽 모두 경고 후 진행을 허용해야 불일치가 있어도 진행할 수 있습니다.

서버, 모델, 역할에 적용되는 정책이 없으면 TokenFlash는 기본값인 `strict`를 사용하며 이전 버전과의 호환성을 위해 다음과 같이 동작합니다.

- 미리 보기에서 아키텍처가 알려지지 않았거나 지원되지 않는다고 표시되어도 스케줄러는 모델을 대기열에 넣을 수 있습니다. `strict`를 명시하면 대기열에 추가할 때 거부됩니다.
- `TOKENFLASH_SKIP_MODEL_EVALUATION=1`으로 아키텍처 및 프리필과 디코드 간 호환성 검사를 건너뛸 수 있습니다. 정책을 명시하면 이 플래그를 설정해도 해당 정책에 따라 검사합니다.
- GPU를 수동으로 선택하면 `TOKENFLASH_SKIP_GPU_COUNT_CHECK=1` 또는 vLLM의 `TOKENFLASH_MANUAL_DP=1`로 최종 텐서 병렬도(TP) 나눗셈의 나머지가 0인지 확인하는 검사도 생략할 수 있습니다. 정책을 명시해도 GPU 수 검사는 면제되지만, 병렬 구성을 확인할 수 있으면 TP로 균등하게 나눌 수 있는지 검사합니다.

`strict` 모드에서 GPU를 수동으로 선택할 때 단일 복제본이 예상 용량을 초과하도록 배치할 수 있습니다. `warn` 모드에서는 아직 엔진 경고가 없어도 스케줄러가 용량 초과 배치를 거부합니다.

평가 응답의 `results[].validation_warnings`에 예외가 허용된 규칙이 나열됩니다. 진행하기 전에 `compatible` 및 `error`를 확인하세요. 자동 배치는 GPU 용량 제한을 계속 적용합니다. 두 모드 모두 포트 예약, 워커 적격성, 권한, 랭크 할당, 필수 설정 구조를 검사합니다. 엔진이 시작하거나 역할 간에 처음 데이터를 교환할 때 인수를 거부할 수 있습니다. 인스턴스의 `scheduler_validation_result`에서 배치 모드와 경고를 확인하고 엔진 로그에서 시작 오류를 확인하세요.

#### 다중 역할 그룹 스케줄링 { #multi-role-group-scheduling }

이 가중치와 시간 설정은 프리필과 디코드를 분리한 그룹 및 라우터처럼 역할을 선언한 배포에 적용됩니다. 일반적인 단일 역할 배포에는 영향을 주지 않습니다. 각 점수는 스케줄러의 종합 점수에 기여할 수 있는 최댓값입니다. `0`으로 설정하면 해당 요소를 고려하지 않습니다.

| 변수 | 설명 | 기본값 | 적용 대상 |
| ---------------------------------------------------- | --------------------------------------------------------------------------- | ------- | ---------- |
| `TOKENFLASH_SCHEDULER_TOPOLOGY_PROXIMITY_MAX_SCORE` | 역할을 수평 확장하거나 라우터를 배치할 때 후보 워커가 이미 배치된 그룹 구성원과 공유하는 토폴로지 계층당 최대 점수입니다. 배치 점수의 변동 폭인 100점보다 크게 설정하면 남는 용량만으로 토폴로지 한 계층의 우선순위가 뒤집히지 않습니다. `0`으로 설정하면 이후 구성원을 배치할 때 리소스 적합성만 고려합니다. | `150` | 서버 |
| `TOKENFLASH_SCHEDULER_PAIRING_AFFINITY_MAX_SCORE` | 분리형 그룹에서 한 역할을 확장할 때 후보 워커에 이미 있는 상대 역할 구성원 한 명당 부여하는 점수로, KV 전송이 같은 호스트 내에서 이루어지도록 합니다. 이 값은 실제 가중치의 **하한**입니다. 스케줄러는 설정값과 다른 점수의 상한 합계에 1을 더한 값 중 큰 쪽을 사용합니다. 따라서 어떤 평가 항목을 사용해도 상대 역할 구성원이 많은 워커가 우선하며 수가 같으면 용량으로 결정합니다. `0`은 비활성화를 의미하므로 하한을 적용하지 않습니다. | `200` | 서버 |
| `TOKENFLASH_SCHEDULER_SCALE_DOWN_PAIRING_MAX_SCORE` | 그룹에서 특정 역할을 축소할 때 같은 워커에 있는 상대 역할 구성원이 유지 점수에 기여하는 최댓값입니다. 축소 후보가 모두 정상이고 상태 점수와 오프로딩 점수가 같으면 이 값이 삭제 대상을 결정합니다. 상태 점수에서 시작 중과 실행 중의 차이인 **50점 미만**으로 유지하세요. 그 이상이면 주변에 구성원이 많은 시작 중 인스턴스가 단독으로 실행되는 정상 인스턴스보다 높은 점수를 받아 비정상 인스턴스를 먼저 제거하지 못할 수 있습니다. `0`으로 설정하면 상태와 배치만으로 삭제 대상을 정합니다. | `20` | 서버 |
| `TOKENFLASH_SCHEDULER_DRAIN_WINDOW_SECONDS` | 축소할 구성원이 라우터의 등록 목록에서 빠진 뒤에도 실행을 유지하는 시간입니다. 이 구성원에서 KV 캐시를 가져오는 디코드 작업이 완료될 때까지 기다리기 위한 시간으로, 엔진 자체는 해당 작업의 완료 시점을 알 수 없습니다. `0`으로 설정하면 즉시 삭제합니다. 역할이 없는 배포는 설정에 관계없이 즉시 삭제합니다. | `60` | 서버 |
| `TOKENFLASH_SCHEDULER_GATHER_BLOCKED_DWELL_SECONDS` | `MustGather` 그룹의 구성원이 배치되지 않은 채 기다리다가 배포 상태에 `gather_blocked_scale_out`가 표시되기까지의 시간입니다. 이 시간이 지나도 배치 요청은 만료되지 않습니다. 아직 스케줄러가 실행되지 않은 경우와 실행했지만 지정된 배치 범위 안에 자리가 없는 경우를 구분하기 위한 시간입니다. 확장할 때마다 첫 번째 상태를 거치므로 유예 시간이 없으면 모든 확장 작업에 표시가 나타날 수 있습니다. `0`으로 설정하면 미배치 구성원이 생기는 즉시 거부 상태를 표시합니다. | `120` | 서버 |

### GPU 인스턴스 설정 { #gpu-instance-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------- | ---------- |
| `TOKENFLASH_GPU_INSTANCE_TRANSITIONING_REQUEUE_INTERVAL` | 컨트롤러가 상태 전환 중인 GPU 인스턴스를 메모리 내 대기열에 다시 넣어 확인하는 간격(초)입니다. PV 및 PVT 정리 컨트롤러도 종료 처리 중인 인스턴스를 확인할 때 이 값을 사용합니다. 준비 완료 상태의 변경은 하위 리소스에 대한 감시로 감지합니다. 최솟값은 `1`초입니다. | `15` | 서버 |
| `TOKENFLASH_GPU_INSTANCE_READY_SWEEP_INTERVAL` | 준비 완료 상태로 안정된 GPU 인스턴스를 낮은 빈도로 다시 확인하는 선택적 작업의 실행 간격(초)입니다. 재연결 과정에서 하위 리소스 감시가 놓칠 수 있는 워커 측 변경 사항을 보완합니다. 기본값인 `0`은 비활성화를 뜻합니다. 실제로 변경이 누락되는 경우에만 낮은 빈도로 실행하세요. | `0` | 서버 |
| `TOKENFLASH_GPU_INSTANCE_PV_FINALIZING_UNREACHABLE_TOLERANCE` | 영구 볼륨(PV 및 PVT) 정리 작업이 모든 워커가 중단된 Kubernetes 클러스터를 기다리는 시간(초)입니다. 워커가 전혀 없는 클러스터는 해당 볼륨을 보유한 적이 없으므로 즉시 건너뜁니다. 대기 시간이 지나도 연결할 수 없으면 해당 레코드를 삭제하며 클러스터에 볼륨이 남아 있을 수 있습니다. `0`으로 설정하면 기다리지 않습니다. 반면 `TOKENFLASH_GPU_INSTANCE_UNREADABLE_CR_TOLERANCE`에서는 `0`이 대기 시간 제한 해제를 의미합니다. | `1800` | 서버 |
| `TOKENFLASH_GPU_INSTANCE_FINALIZING_UNREACHABLE_TOLERANCE` | GPU 인스턴스 삭제 시 워커가 모두 중단되었거나 네트워크가 끊겼거나 삭제된 클러스터에 연결할 수 없을 때 대기하는 시간(초)입니다. 기다리는 동안 클러스터 이름이 포함된 메시지를 표시하며 시간이 지나면 레코드를 삭제합니다. 해당 클러스터에 인스턴스의 사용자 지정 리소스가 남아 있을 수 있습니다. `0`은 `TOKENFLASH_GPU_INSTANCE_PV_FINALIZING_UNREACHABLE_TOLERANCE`와 마찬가지로 대기하지 않음을 의미합니다. 반면 `TOKENFLASH_GPU_INSTANCE_UNREADABLE_CR_TOLERANCE`에서는 `0`이 대기 시간 제한 해제를 의미합니다. | `1800` | 서버 |

### 워커 및 모델 설정 { #worker-and-model-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
|------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|---------|----------------|
| `TOKENFLASH_WORKER_HEARTBEAT_INTERVAL` | 워커 하트비트 전송 간격(초)입니다. | `30` | 워커 |
| `TOKENFLASH_WORKER_STATUS_SYNC_INTERVAL` | 워커 상태 동기화 간격(초)입니다. | `30` | 워커 |
| `TOKENFLASH_KV_TRANSFER_IFNAME` | 내장 vLLM NIXL 및 SGLang NIXL 배포에서 KV 전송에 사용할 인터페이스를 워커 시작 시 지정합니다. Linux 인터페이스 `ens5f0`, RDMA HCA 포트 `mlx5_2:1` 또는 쉼표로 구분한 장치 목록 `ens5f0,ens6f0` 등을 사용할 수 있습니다. [KV 전송 인터페이스 선택](user-guide/pd-disaggregation.md#the-kv-transfer-interface)을 참고하세요. | (비어 있음) | 워커 |
| `TOKENFLASH_WORKER_UNREACHABLE_CHECK_MODE` | 워커 연결 가능 여부 검사 모드입니다. `auto`, `enabled`, `disabled` 중에서 선택합니다. `auto`에서는 워커 수가 50개를 초과하면 검사를 비활성화합니다. | `auto` | 서버 |
| `TOKENFLASH_WORKER_HEARTBEAT_GRACE_PERIOD` | 워커 하트비트 유예 시간(초)입니다. | `150` | 서버 |
| `TOKENFLASH_MODEL_INSTANCE_RESCHEDULE_GRACE_PERIOD` | 모델 인스턴스 재스케줄링 유예 시간(초)입니다. | `300` | 서버 |
| `TOKENFLASH_MODEL_EVALUATION_CACHE_MAX_SIZE` | 모델 평가 캐시의 최대 크기입니다. | `1000` | 서버 |
| `TOKENFLASH_MODEL_EVALUATION_CACHE_TTL` | 모델 평가 캐시의 유효 시간(초)입니다. | `3600` | 서버 |
| `TOKENFLASH_WORKER_ORPHAN_WORKLOAD_CLEANUP_GRACE_PERIOD` | 워커에서 관리 대상이 사라진 워크로드를 정리하기 전의 유예 시간(초)입니다. | `300` | 워커 |
| `TOKENFLASH_WORKER_ORPHAN_BENCHMARK_WORKLOAD_CLEANUP_GRACE_PERIOD` | 워커에서 관리 대상이 사라진 벤치마크 워크로드를 정리하기 전의 유예 시간(초)입니다. | `300` | 워커 |
| `TOKENFLASH_WORKER_STATUS_COLLECTION_LOG_SLOW_SECONDS` | 워커 상태를 수집하는 시간이 이 값(초)을 초과하면 수집 지연에 관한 디버그 로그를 기록합니다. | `180` | 워커 |
| `TOKENFLASH_MODEL_INSTANCE_HEALTH_CHECK_INTERVAL` | 모델 인스턴스 상태 확인 간격(초)입니다. | `3` | 워커 |
| `TOKENFLASH_DISABLE_OS_FILELOCK` | 운영 체제의 파일 잠금을 비활성화합니다. | `false` | 워커 |
| `TOKENFLASH_ENABLE_CUDA_MINOR_VERSION_COMPATIBILITY` | CUDA 부 버전이 낮은 장치에서 더 높은 부 버전의 이미지를 실행할 수 있도록 허용합니다. 워커 전체 또는 모델별로 설정할 수 있으며 모델별 설정이 우선합니다. | `false` | 워커 및 모델 |
| `TOKENFLASH_HOST_IPC` | 추론 컨테이너가 호스트의 IPC 네임스페이스를 공유할지 결정합니다. 값을 지정하지 않으면 CUDA IPC 기반 무복사 전송을 위해 [캐시 서비스](user-guide/cache-service-management.md)에 연결된 배포만 호스트 IPC를 사용합니다. 워커 전체 또는 모델별로 `true`나 `false`를 지정해 기본 동작을 변경할 수 있으며 모델별 설정이 우선합니다. 예를 들어 Kubernetes 클러스터에서 `false`로 설정하면 Pod 보안 정책이 `hostIPC` 파드를 거부하는 환경에서도 캐시가 호스트 메모리를 거치는 복사 방식으로 동작합니다. 호스트 IPC를 사용하면 Docker는 `shm_size`를 무시합니다. 캐시 서비스의 환경 변수로 캐시 서비스 컨테이너에도 적용할 수 있습니다. | (비어 있음) | 워커 및 모델 |
| `TOKENFLASH_RESTART_IN_FLIGHT_LAPSE_SECONDS` | 첫 번째 재시작으로 리소스를 다시 만드는 동안 `POST /models/{id}/restart`가 추가 요청을 HTTP 409로 거부하는 시간입니다. 이 보호 장치가 없으면 두 번째 재시작에서 앞서 생성한 리소스가 삭제될 수 있습니다. `running` 상태에 이르지 못한 배포도 다시 시작할 수 있도록 일정 시간이 지나면 자동으로 해제됩니다. 이미지를 가져오고 디스크에서 가중치를 읽는 콜드 스타트 시간보다 길게 설정하세요. | `900` | 서버 |
| `TOKENFLASH_SERVE_LOG_MAX_BYTES` | 서빙 로그 하나의 재시작 회차별 용량 한도(바이트)입니다. 초과하면 앞부분은 보존하고 뒷부분은 순환 기록하며 중간에 표시를 남깁니다. `0`으로 설정하면 제한이 해제됩니다. | `67108864` | 워커 |
| `TOKENFLASH_SERVE_LOG_HEAD_BYTES` | 한 번 기록한 뒤 덮어쓰지 않고 보존할 로그 앞부분의 크기입니다. 전체 한도의 절반까지만 지정할 수 있습니다. `0`이면 첫 줄만 유지합니다. | `8388608` | 워커 |

### 벤치마크 설정 { #benchmark-configuration }

| 변수 | 설명 | 기본값 | 적용 대상 |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------- | ---------- |
| `TOKENFLASH_BENCHMARK_DATASET_SHAREGPT_PATH` | `dataset_name`이 `ShareGPT`로 설정된 경우 벤치마크 컨테이너에서 사용할 ShareGPT 데이터세트 경로입니다. 기본 이미지에 이 데이터세트가 포함되어 있습니다. | `/workspace/benchmark-runner/sharegpt_data/ShareGPT_V3_unfiltered_cleaned_split.json` | 워커 |
| `TOKENFLASH_BENCHMARK_REQUEST_TIMEOUT` | 벤치마크 요청별 제한 시간(초)입니다. | `3600` | 워커 |

### 모델 배포 설정 { #model-deployment-configuration }

!!! note

    다음 환경 변수는 모델 서빙 동작을 조정합니다. 모델을 배포할 때 **고급 > 환경 변수**에서 지정하세요. TokenFlash를 시작할 때 지정하는 설정과 구분해야 합니다.

| <div style="width:180px">변수</div> | 설명 | 기본값 | 적용 대상 |
|-----------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------|----------------|
| `TOKENFLASH_MODEL_SERVING_COMMAND_SCRIPT_DISABLED` | 서빙 명령 스크립트의 자동 실행을 비활성화합니다. `1` 또는 `true`로 설정하면 패키지 설치 등 시작 준비를 담당하는 스크립트가 실행되지 않습니다. | `0` | 모델 |
| `PYPI_PACKAGES_INSTALL` | 모델 서빙 또는 벤치마크 컨테이너가 시작되기 전에 추가로 설치할 PyPI 패키지입니다. 여러 패키지는 공백으로 구분합니다. 스크립트는 `uv pip install`을 사용할 수 있으면 해당 명령을 사용하고, 그렇지 않으면 `pip install`을 사용합니다. 벤치마크의 경우 `env` 필드에서 지정합니다. 예를 들어 `transformers`를 업그레이드하거나 토크나이저에 필요한 패키지를 설치할 수 있습니다. | (비어 있음) | 모델 및 벤치마크 |
| `TOKENFLASH_NON_MODEL_WORKLOAD` | 모델 가중치를 불러오지 않는 독립 서비스에 가속기를 할당하지 않고 예약할 수 있게 합니다. `true`, `1`, `yes`, `on` 중 하나를 대소문자 구분 없이 지정합니다. [모델을 사용하지 않는 워크로드](#non-model-workloads)를 참고하세요. | `false` | 모델 |
| `TOKENFLASH_MODEL_CPU_CLAIM` | 모델을 사용하지 않는 워크로드에 선택적으로 지정하는 CPU 코어 수입니다. 유한한 양수여야 하며 컨테이너 리소스에만 적용됩니다. TokenFlash의 스케줄링 용량에는 반영되지 않습니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MODEL_RAM_CLAIM` | 스케줄러가 용량을 계획할 때 사용하는 사용자 지정 RAM 요구량(바이트)입니다. `TOKENFLASH_NON_MODEL_WORKLOAD=true`을 사용하면 기본 스케줄러 예약량 2GiB와 컨테이너 메모리 한도를 이 값으로 대체합니다. 64MiB(67108864바이트) 이상의 정수여야 합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MODEL_VRAM_CLAIM` | 모델에 필요한 VRAM 용량(바이트)을 사용자가 지정합니다. 스케줄러가 용량을 계획할 때 사용합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_SKIP_MODEL_EVALUATION` | 배포의 최상위 `env`에 `1`처럼 비어 있지 않은 값을 지정하면 모델 메타데이터 평가에 오류가 발생해도 미리 보기를 계속합니다. 카탈로그의 모델 사양에서 기본값을 제공할 수 있습니다. 미리 보기에서 입력을 계속 검증하며 가능하면 리소스 사용량도 추정합니다. PD 구성에서는 가속기 유형 사전 검사를 건너뛰고 검증 정책이 지정되지 않은 경우에만 P/D 쌍의 호환성 검사도 건너뜁니다. 실제 스케줄링과 시작 시 검사는 계속 적용됩니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MANUAL_DP` | TokenFlash 2.3.1 이후에 추가되었습니다. 새 버전의 vLLM MP에서 여러 독립 배포에 걸쳐 수동 데이터 병렬 처리(DP) 구성을 유지하려면 `1`로 설정하세요. | `0` | 모델 |
| `TOKENFLASH_SKIP_GPU_COUNT_CHECK` | 수동으로 선택한 GPU 수가 전체 병렬 처리 규모(tp×pp×dp)와 같은지 확인하는 검사를 생략합니다. GPU를 수동으로 선택한 경우에만 적용되며 자동 스케줄링에는 영향을 주지 않습니다. 단일 노드에서 병렬 처리 설정과 선택한 GPU 수를 의도적으로 다르게 지정한 수동 배포에 사용합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_DISABLE_METRICS` | 모델의 메트릭 공개 및 수집을 비활성화합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MODEL_HEALTH_CHECK_PATH` | 모델이 제공하는 HTTP 상태 확인 경로를 지정합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MODEL_RUNTIME_UID` | 컨테이너에서 실행되는 프로세스의 사용자 권한을 제어합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MODEL_RUNTIME_GID` | 컨테이너에서 실행되는 프로세스의 그룹 권한을 제어합니다. | (비어 있음) | 모델 |
| `TOKENFLASH_MODEL_RUNTIME_SHM_SIZE_GIB` | 컨테이너의 공유 메모리(`/dev/shm`) 크기(GiB)입니다. 기본값은 워커에서 할당 가능한 RAM의 50%입니다. 컨테이너에 메모리 한도가 설정되어 있으면 그 한도의 50%를 넘지 않습니다. 워커 메모리 정보를 사용할 수 없으면 `10.0`GiB를 적용합니다. 호스트 IPC가 활성화된 경우(`TOKENFLASH_HOST_IPC=true` 또는 캐시 서비스 연결 시) 이 값은 무시됩니다. | `50% RAM` | 모델 |
| `TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_ENABLED` | 실행 중인 인스턴스의 상태를 주기적으로 확인합니다. 지원되는 경우 최소한의 추론 요청을 전송하고, 그렇지 않으면 사용 가능한 준비 상태 확인 엔드포인트를 이용합니다. | `false` | 모델 |
| `TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_INTERVAL` | 추론 상태 확인 간격(초)입니다. 최솟값은 `60`초입니다. 이 시간 안에 성공한 추론 요청이 확인되면 능동적인 상태 확인을 건너뜁니다. | `300` | 모델 |
| `TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_TIMEOUT` | 상태 확인 요청별 제한 시간(초)입니다. SGLang PD 엔진 역할과 역할 지정 없이 상태 확인 엔드포인트를 대신 사용하는 SGLang 인스턴스의 기본값은 25초입니다. 그 외의 기본값은 15초입니다. 명시적으로 지정한 값이 우선합니다. | `15/25` | 모델 |
| `TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_FAILURE_THRESHOLD` | 추론 상태 확인이 연속으로 이 횟수만큼 실패하면 인스턴스를 비정상으로 표시합니다. | `3` | 모델 |
| `TOKENFLASH_ENABLE_CUDA_MINOR_VERSION_COMPATIBILITY` | CUDA 부 버전이 낮은 장치에서 더 높은 부 버전의 이미지를 실행할 수 있도록 허용합니다. 워커 전체 또는 모델별로 설정할 수 있으며 모델별 설정이 우선합니다. | `false` | 워커 및 모델 |

#### 사용 예시 { #usage-example }

모델을 배포할 때 **고급 > 환경 변수**에서 다음 항목을 추가합니다.

```bash
# Install additional packages before model serving starts
PYPI_PACKAGES_INSTALL=torch-audio==2.0.0 transformers==4.30.0

# Disable the serving command script entirely
TOKENFLASH_MODEL_SERVING_COMMAND_SCRIPT_DISABLED=1
```

서빙 명령 스크립트는 다음 작업을 자동으로 처리합니다.

- `PYPI_PACKAGES_INSTALL`에 지정한 추가 PyPI 패키지를 설치합니다.
- 패키지 설치에 `uv pip`와 `pip`를 모두 지원합니다.
- `PIP_INDEX_URL`와 `PIP_EXTRA_INDEX_URL`를 통해 사용자 지정 PyPI 색인을 사용합니다.

#### 모델을 사용하지 않는 워크로드 { #non-model-workloads }

Dynamo 프런트엔드처럼 모델 가중치를 불러오지 않는 독립 서비스는 배포 환경에 `TOKENFLASH_NON_MODEL_WORKLOAD=true`를 설정합니다.

```yaml
env:
  TOKENFLASH_NON_MODEL_WORKLOAD: "true"
  TOKENFLASH_MODEL_RAM_CLAIM: "4294967296"  # Optional: 4 GiB
  TOKENFLASH_MODEL_CPU_CLAIM: "1.5"  # Optional: 1.5 CPU cores
```

이 모드에서는 모델 아키텍처와 가중치를 바탕으로 한 리소스 평가를 건너뜁니다. TokenFlash는 GPU를 할당하거나 VRAM을 예약하지 않습니다. 소스 파일 확인, 다운로드, 마운트는 계속 수행하므로 토크나이저 파일을 사용할 수 있습니다. 이 플래그는 백엔드 버전의 프레임워크와 독립적으로 동작하며 일반적인 CPU 모델 추론에는 영향을 주지 않습니다.

롤링 업그레이드 중에는 스케줄러가 이 워크로드의 CPU와 메모리 설정을 지원한다고 보고한 워커에만 배치합니다. 조건을 충족하는 워커가 없으면 호환되는 워커가 나타날 때까지 인스턴스가 대기 상태로 유지됩니다.

스케줄러는 Custom 이외의 백엔드를 포함한 모든 독립 배포에 대해 GPU 유형 선택 등 리소스 요구 사항을 기록합니다. 각 인스턴스는 이후에도 시작할 때마다 기록된 할당량을 사용합니다. 이 플래그, CPU 및 RAM 요구량, GPU 유형 선택을 변경해도 기존 할당량은 바뀌지 않습니다. 다른 백엔드에서 Custom으로 전환하고 같은 인스턴스를 제자리에서 다시 시작하는 경우에도 마찬가지입니다. 새 리소스 설정은 인스턴스를 다시 스케줄링하거나 새로 생성할 때 적용됩니다. 모델을 사용하지 않는 워크로드는 기록된 RAM 할당량이 컨테이너 메모리 한도로 적용됩니다. 이 방식으로 유지되는 것은 리소스 설정뿐이며 이미지, 명령어 등 다른 백엔드 설정은 고정되지 않습니다. 기록이 없는 이전 인스턴스는 호환성을 위해 기존 방식으로 동작합니다. TokenFlash는 현재 배포 설정으로 이전 기록을 새로 만들지 않으므로 동일한 리소스 보장을 받으려면 인스턴스를 다시 스케줄링해야 합니다.

모델을 사용하지 않는 워크로드의 기본 RAM 예약량은 2GiB이고 컨테이너 메모리의 절대 한도는 2GiB입니다. `TOKENFLASH_MODEL_RAM_CLAIM`을 지정하면 두 값 모두 해당 값으로 바뀝니다. CPU 리소스는 `TOKENFLASH_MODEL_CPU_CLAIM`을 설정한 경우에만 선언됩니다. 유효하지 않은 리소스 선언은 배포를 생성하거나 수정할 때 거부됩니다.

CPU 값을 지정하면 Docker는 상대 가중치인 CPU 공유 값을 사용하고 Kubernetes는 CPU 요청량과 상한을 같은 값으로 설정해 사용량을 제한합니다. 두 런타임 모두 메모리 한도를 적용합니다. Docker는 메모리 한도와 메모리 및 스왑의 합계 한도를 동일하게 설정해 추가 스왑도 막습니다. Kubernetes는 메모리 요청량과 상한을 동일하게 설정하며 기본값은 2GiB입니다. CPU를 선언하지 않으면 파드의 QoS 등급은 Burstable입니다. CPU를 선언하면 다른 컨테이너의 리소스 설정도 QoS 등급에 영향을 줍니다. [Kubernetes 파드 QoS](https://kubernetes.io/docs/concepts/workloads/pods/pod-qos/)를 참고하세요.

모델을 사용하지 않는 모드는 사용자 지정 백엔드 버전을 사용하거나 **Custom** 백엔드에 이미지와 명령어를 명시한 독립 배포만 지원합니다. `gpu_selector.gpu_ids`를 수동으로 지정하거나 `gpu_selector.gpus_per_replica`, `gpu_type_selector`, `TOKENFLASH_MODEL_VRAM_CLAIM`, `distributed_inference_across_workers=true`를 명시한 구성과 기본 다중 역할 및 PD 배포는 허용되지 않습니다. 해당 설정을 사용하려면 이 플래그를 비활성화하세요. 컨테이너 권한과 환경 변수는 Custom 백엔드의 일반 동작을 따릅니다. 컨테이너가 GPU 장치에 접근할 수 있고 Docker 미러 배포가 워커의 장치 요청을 상속할 수 있으므로 이미지와 애플리케이션을 CPU에서 실행하도록 설정하세요.

## TokenFlash Runtime 환경 변수 { #tokenflash-runtime-environment-variables }

TokenFlash Runtime에서 사용하는 환경 변수입니다. 주로 Docker 또는 Kubernetes에서 실행되는 추론 백엔드의 동작을 조정합니다.

워커에서만 사용할 수 있습니다. 설정이 적용되도록 워커 컨테이너에 환경 변수를 지정하세요.

### 전역 변수 { #global-variables }

| 변수 | 설명 | 기본값 |
| -------------------------------- | -------------------------- | ------- |
| `TOKENFLASH_RUNTIME_LOG_LEVEL` | 로그 수준입니다. | `INFO` |
| `TOKENFLASH_RUNTIME_LOG_TO_FILE` | 런타임 로그를 기록할 파일 경로입니다. 생략하면 표준 오류 스트림으로 출력합니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_LOG_WARNING` | 경고를 로그에 기록합니다. | `0` |
| `TOKENFLASH_RUNTIME_LOG_EXCEPTION` | 예외를 로그에 기록합니다. | `1` |

### 장치 감지기 변수 { #detector-variables }

| 변수 | 설명 | 기본값 |
| -------------------------------------------------- |--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------| --------------------------------------- |
| `TOKENFLASH_RUNTIME_DETECT` | 사용할 장치 감지기를 선택합니다. Auto, AMD, ASCEND, CAMBRICON, DENGLIN, HYGON, ILUVATAR, INTEL, METAX, MTHREADS, NVIDIA를 지원합니다. | `Auto` |
| `TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK` | 장치 감지 시 PCI 검사를 생략합니다. WSL 환경에서 유용합니다. | WSL에서는 `1`, 그 외에는 `0` |
| `TOKENFLASH_RUNTIME_DETECT_PCI_CLASS_PREFIXES` | 장치 감지 시 확인할 PCI 클래스 접두사입니다. `TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK`가 false이면 장치의 PCI 클래스가 지정한 접두사 중 하나로 시작하는지 확인합니다. | 02,03,0b,12 |
| `TOKENFLASH_RUNTIME_DETECT_NO_HEALTH_CHECK` | 이 기능을 지원하는 장치를 감지할 때 장치 상태 확인을 생략합니다. 추론 상태 확인과 별도로 설정합니다. | `1` |
| `TOKENFLASH_RUNTIME_DETECT_INFO_CACHE_TTL` | 장치 식별 정보의 캐시 유효 시간(초)입니다. | `15` |
| `TOKENFLASH_RUNTIME_DETECT_BACKEND_MAP_RESOURCE_KEY` | 감지한 백엔드와 리소스 키의 매핑입니다. 예를 들어 `{"cuda": "nvidia.com/devices", "rocm": "amd.com/devices"}`처럼 지정합니다. tokenflash-runner의 백엔드 이름을 해당 리소스 키에 연결합니다. | 공급업체별 기본값 |
| `TOKENFLASH_RUNTIME_DETECT_DENGLIN_METRICS` | DLML을 통해 Denglin GPU의 선택적 메트릭인 온도와 소비 전력을 조회합니다. | `0` |
| `TOKENFLASH_RUNTIME_DETECT_PHYSICAL_INDEX_PRIORITY` | 장치 감지 시 물리 인덱스를 우선합니다. | `0` |

#### ROCm 감지기 전용 변수 { #rocm-detector-specific-variables }

!!! note

    Hygon 등 ROCm 기반 백엔드에도 적용됩니다.

| 변수 | 설명 | 기본값 |
| -------------------- | ----------------------- | ----------- |
| `ROCM_SMI_LIB_PATH` | ROCm SMI 라이브러리 경로입니다. | (비어 있음) |
| `ROCM_HOME` | ROCm 홈 디렉터리입니다. | (비어 있음) |
| `ROCM_PATH` | ROCm 경로입니다. | `/opt/rocm` |
| `ROCM_CORE_LIB_PATH` | ROCm 핵심 라이브러리 경로입니다. | (비어 있음) |

### 배포 도구 변수 { #deployer-variables }

| 변수 | 설명 | 기본값 |
| ------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| `TOKENFLASH_RUNTIME_DEPLOY` | 사용할 배포 도구를 선택합니다. Auto, Docker, Kubernetes, Podman(실험적 기능)을 지원합니다. | `Auto` |
| `TOKENFLASH_RUNTIME_DEPLOY_API_CALL_ERROR_DETAIL` | 배포 중 API 호출 오류의 상세 정보를 표시합니다. | `1` |
| `TOKENFLASH_RUNTIME_DEPLOY_PRINT_CONVERSION` | 배포 과정에서 변환 결과를 출력합니다. TokenFlash Runtime은 통합 워크로드 정의 API를 제공하며 이 정의를 Docker SDK, Kubernetes API, Podman SDK 등 각 컨테이너 런타임의 API 호출로 변환합니다. 활성화하면 디버깅을 위해 최종 변환된 API 호출을 INFO 수준 로그에 기록합니다. | `0` |
| `TOKENFLASH_RUNTIME_DEPLOY_ASYNC` | 비동기 배포를 활성화합니다. | `1` |
| `TOKENFLASH_RUNTIME_DEPLOY_ASYNC_THREADS` | 스레드 풀의 스레드 수입니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT` | 워크로드가 배포 도구의 런타임, 환경 변수, 마운트, 장치 요청 및 컨테이너 권한을 상속하도록 허용합니다. 활성화하기 전에 상속 항목을 검토하세요. | `0` |
| `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME` | 배포 도구의 이름입니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_ENVIRONMENTS` | 미러 배포 시 무시할 환경 변수 이름입니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_VOLUMES` | 미러 배포 시 무시할 볼륨 마운트 대상 경로입니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_HOST_ROOT` | 배포 도구 컨테이너에서 호스트의 루트 파일 시스템을 읽기 전용으로 마운트하는 경로입니다. | `/host` |
| `TOKENFLASH_RUNTIME_DEPLOY_CORRECT_RUNNER_IMAGE` | 호스트에서 감지한 가속기에 맞게 실행기 이미지 경로를 조정합니다. | `1` |
| `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY` | 런타임이 이미지를 가져올 기본 레지스트리입니다. 생략하면 플랫폼의 기본 레지스트리 설정이 있을 때 해당 값을 사용합니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME` | 기본 컨테이너 레지스트리의 사용자 이름입니다. TokenFlash 실행기 이미지가 인증이 필요한 레지스트리에 있으면 각 TokenFlash 워커 또는 일체형 서버를 시작할 때 이 변수로 사용자 이름을 지정할 수 있습니다. 실제 운영 환경에서는 컨테이너 런타임에서 직접 인증 정보를 설정하는 것이 좋습니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD` | 기본 컨테이너 레지스트리의 비밀번호입니다. TokenFlash 실행기 이미지가 인증이 필요한 레지스트리에 있으면 각 TokenFlash 워커 또는 일체형 서버를 시작할 때 이 변수로 비밀번호를 지정할 수 있습니다. 실제 운영 환경에서는 컨테이너 런타임에서 직접 인증 정보를 설정하는 것이 좋습니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE` | 실행기 컨테이너 이미지의 기본 네임스페이스입니다. TokenFlash 실행기 이미지가 `tokenflash` 외부에 있는 경우, 예를 들어 `tokenflash-ai`에 있다면 이 변수를 `tokenflash-ai`로 설정합니다. `awesome.com/amazing-group/amazing-subgroup/tokenflash-ai`처럼 네임스페이스가 여러 단계라면 `--system-default-container-registry` 옵션, 워커의 `system_default_container_registry` 설정 키 또는 `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY` 환경 변수에 상위 네임스페이스를 포함한 레지스트리를 지정합니다. 예를 들어 `--system-default-container-registry=awesome.com/amazing-group/amazing-subgroup`처럼 지정합니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DEPLOY_IMAGE_PULL_POLICY` | 배포 도구가 이미지를 가져오는 정책입니다. Always, IfNotPresent, Never 등을 지정할 수 있습니다. | `IfNotPresent` |
| `TOKENFLASH_RUNTIME_DEPLOY_LABEL_PREFIX` | 배포 도구가 생성하는 레이블의 접두사입니다. | `runtime.tokenflash.ai` |
| `TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY` | 배포 시 컨테이너 장치 인터페이스(CDI) 명세를 읽거나 생성할 디렉터리 경로입니다. | `/var/run/cdi` |
| `TOKENFLASH_RUNTIME_DEPLOY_AUTOMAP_RESOURCE_KEY` | 이 리소스 키를 지정하면 장치를 감지한 뒤 백엔드에 노출할 장치를 매핑합니다. | `tokenflash.ai/devices` |
| `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_CDI` | 컨테이너 런타임이 컨테이너에 연결할 장치를 결정하도록 CDI를 수동으로 매핑합니다. `nvidia.com/devices=nvidia.com/gpu;amd.com/devices=amd.com/gpu`처럼 리소스 키에 해당 CDI 키를 연결합니다. | 공급업체별 기본값 |
| `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_CLASS` | Kubernetes 가속기 리소스 이름을 RuntimeClass 이름에 매핑합니다. 생략하면 내장 매핑을 사용합니다. | 내장 매핑 |
| `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_DOCKER_RUNTIME` | 가속기 리소스 키를 Docker OCI 런타임 이름에 매핑합니다. | `denglinai.com/devices=dlrt` |
| `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES` | 컨테이너 런타임이 컨테이너에 연결할 장치를 결정하도록 장치 노출 환경 변수를 수동으로 매핑합니다. `nvidia.com/devices=NVIDIA_VISIBLE_DEVICES;amd.com/devices=AMD_VISIBLE_DEVICES`처럼 리소스 키에 해당 환경 변수 이름을 연결합니다. | 공급업체별 기본값 |
| `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_BACKEND_VISIBLE_DEVICES` | ROCm, CUDA, OneAPI 등의 장치 런타임이 컨테이너에서 사용할 장치를 결정하도록 백엔드의 장치 노출 환경 변수를 수동으로 매핑합니다. `nvidia.com/devices=CUDA_VISIBLE_DEVICES;amd.com/devices=ROCR_VISIBLE_DEVICES`처럼 리소스 키에 해당 환경 변수 이름 목록을 연결합니다. | 공급업체별 기본값 |
| `TOKENFLASH_RUNTIME_DEPLOY_RUNTIME_VISIBLE_DEVICES_VALUE_UUID` | 지정한 런타임 장치 노출 환경 변수에 UUID를 사용합니다. | `NVIDIA_VISIBLE_DEVICES,INTEL_VISIBLE_DEVICES` |
| `TOKENFLASH_RUNTIME_DEPLOY_BACKEND_VISIBLE_DEVICES_VALUE_ALIGNMENT` | 지정한 백엔드 장치 노출 환경 변수의 값을 서로 일치시킵니다. | `ASCEND_RT_VISIBLE_DEVICES,NPU_VISIBLE_DEVICES` |
| `TOKENFLASH_RUNTIME_DEPLOY_CPU_AFFINITY` | 배포한 워크로드에 CPU 선호도를 적용합니다. | `0` |
| `TOKENFLASH_RUNTIME_DEPLOY_NUMA_AFFINITY` | 배포한 워크로드에 NUMA 선호도를 적용합니다. 활성화하면 `TOKENFLASH_RUNTIME_DEPLOY_CPU_AFFINITY`도 함께 활성화됩니다. | `0` |

#### Docker 배포 도구 전용 변수 { #docker-deployer-specific-variables }

| 변수 | 설명 | 기본값 |
| --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| `TOKENFLASH_RUNTIME_DOCKER_HOST` | Docker에 연결할 호스트입니다. 기본 Docker 호스트를 재정의합니다. | `http+unix:///var/run/docker.sock` |
| `TOKENFLASH_RUNTIME_DOCKER_MIRRORED_NAME_FILTER_LABELS` | 미러 배포의 원본 컨테이너를 찾을 때 레이블로 후보 컨테이너를 필터링합니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_DOCKER_IMAGE_NO_PULL_VISUALIZATION` | 이미지를 가져오는 진행 상태를 숨깁니다. | `0` |
| `TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE` | Docker의 pause 컨테이너에 사용할 이미지입니다. | `tokenflash/runtime:pause` |
| `TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE` | Docker에서 비정상 컨테이너의 재시작을 담당하는 컨테이너 이미지입니다. | `tokenflash/runtime:health` |
| `TOKENFLASH_RUNTIME_DOCKER_MUTE_ORIGINAL_HEALTHCHECK` | 컨테이너 이미지에 정의된 기본 상태 확인을 비활성화합니다. | `1` |
| `TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY` | Docker 배포 도구의 리소스 주입 정책입니다.<br/>`Env`는 `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES` 설정에 따라 표준 환경 변수를 사용합니다.<br/>`CDI`는 `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_CDI` 설정에 따라 CDI를 사용합니다. | `Env` |
| `TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE` | CDI 리소스 주입 정책을 사용할 때 배포 과정에서 CDI 명세를 생성합니다. `TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY` 경로가 있어야 하며 `TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY`가 `CDI`로 설정된 경우에만 동작합니다. 배포 도구의 내장 정보를 바탕으로 명세를 생성합니다. NVIDIA Container Toolkit 등 다른 도구가 생성한 CDI 명세와 충돌하면 이 기능을 끄고 이 기능으로 생성한 파일을 직접 제거하세요. | `Env`에서는 `0`, `CDI`에서는 `1` |

#### Kubernetes 배포 도구 전용 변수 { #kubernetes-deployer-specific-variables }

| 변수 | 설명 | 기본값 |
| ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------- |
| `TOKENFLASH_RUNTIME_KUBERNETES_NODE_NAME` | 워크로드를 배포할 Kubernetes 노드의 이름입니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_KUBERNETES_NAMESPACE` | 워크로드를 배포할 Kubernetes 네임스페이스입니다. | `default` |
| `TOKENFLASH_RUNTIME_KUBERNETES_DOMAIN_SUFFIX` | Kubernetes 서비스의 도메인 접미사입니다. | `cluster.local` |
| `TOKENFLASH_RUNTIME_KUBERNETES_SERVICE_TYPE` | Kubernetes 서비스 유형입니다. ClusterIP, NodePort, LoadBalancer 중에서 선택합니다. | `ClusterIP` |
| `TOKENFLASH_RUNTIME_KUBERNETES_QUORUM_READ` | Kubernetes 서비스 조회 시 쿼럼 읽기를 사용할지 결정합니다. | `0` |
| `TOKENFLASH_RUNTIME_KUBERNETES_DELETE_PROPAGATION_POLICY` | Kubernetes 리소스 삭제 전파 정책입니다. Foreground, Background, Orphan 중에서 선택합니다. | `Foreground` |
| `TOKENFLASH_RUNTIME_KUBERNETES_RESOURCE_INJECTION_POLICY` | Kubernetes 배포 도구의 리소스 주입 정책입니다.<br/>`Auto`는 환경에 맞춰 리소스 주입 정책을 자동으로 선택합니다.<br/>`Env`는 `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES` 설정에 따라 표준 환경 변수를 사용하며 기반 Container Toolkit의 지원이 필요합니다.<br/>`KDP`는 Kubernetes Device Plugin으로 리소스를 주입합니다. | `Auto` |
| `TOKENFLASH_RUNTIME_KUBERNETES_KDP_NO_KUEUE_ADMISSION` | Kubernetes 장치 플러그인을 사용하는 InstanceType 워크로드에 대한 Kueue 승인 여부를 설정합니다. 기본값에서는 Operator가 관리하는 대기열을 사용합니다. | `0` |

#### Podman 배포 도구 전용 변수 { #podman-deployer-specific-variables }

!!! note

    Podman 배포 도구는 실험적 기능이며 Podman 4.9 이상이 필요합니다.

| 변수 | 설명 | 기본값 |
| ------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| `TOKENFLASH_RUNTIME_PODMAN_HOST` | Podman에 연결할 호스트입니다. 기본 Podman 호스트를 재정의합니다. | `http+unix:///run/podman/podman.sock` |
| `TOKENFLASH_RUNTIME_PODMAN_MIRRORED_NAME_FILTER_LABELS` | 미러 배포의 원본 컨테이너를 찾을 때 레이블로 후보 컨테이너를 필터링합니다. | (비어 있음) |
| `TOKENFLASH_RUNTIME_PODMAN_IMAGE_NO_PULL_VISUALIZATION` | 이미지를 가져오는 진행 상태를 숨깁니다. | `0` |
| `TOKENFLASH_RUNTIME_PODMAN_PAUSE_IMAGE` | Podman의 pause 컨테이너에 사용할 이미지입니다. 기본값은 `TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE`와 같습니다. | `tokenflash/runtime:pause` |
| `TOKENFLASH_RUNTIME_PODMAN_UNHEALTHY_RESTART_IMAGE` | Podman에서 비정상 컨테이너의 재시작을 담당하는 컨테이너 이미지입니다. 기본값은 `TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE`와 같습니다. | `tokenflash/runtime:health` |
| `TOKENFLASH_RUNTIME_PODMAN_MUTE_ORIGINAL_HEALTHCHECK` | 컨테이너 이미지에 정의된 기본 상태 확인을 비활성화합니다. | `1` |
| `TOKENFLASH_RUNTIME_PODMAN_CDI_SPECS_GENERATE` | 배포 시 CDI 명세를 생성합니다. `TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY` 경로가 있어야 합니다. 내장 정보를 바탕으로 생성한 명세가 NVIDIA Container Toolkit 등 다른 도구에서 생성한 CDI 명세와 충돌하면 이 기능을 끄고 이 기능으로 생성한 파일을 직접 제거하세요. 기본값은 `TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE`와 같습니다. | `1` |
