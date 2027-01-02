---
hide:
  - toc
---

# tokenflash start { #tokenflash-start }

TokenFlash 서버 또는 워커를 시작합니다.

```bash
tokenflash start [OPTIONS]
```

!!! note "컨테이너 시작 인수"

    `TOKENFLASH_IMAGE`에 사용할 이미지의 전체 경로를 지정합니다. Docker 옵션은 이미지 이름 앞에, `tokenflash start` 인수는 뒤에 넣습니다. Kubernetes에서는 컨테이너의 `args` 필드에 시작 인수를 지정합니다.

        docker run [docker options] "$TOKENFLASH_IMAGE" <start-args>

## 설정 { #configurations }

### 공통 옵션 { #common-options }

| <div style="width:180px">옵션</div> | <div style="width:100px">기본값</div> | 설명 |
|---------------------------------------------|----------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `--advertise-address` 값 | (비어 있음) | 외부 접근용으로 알릴 IP 주소입니다.<br/>지정하지 않으면 적절한 로컬 IP 주소를 자동으로 감지합니다. |
| `--config-file` 값 | (비어 있음) | YAML 설정 파일 경로입니다. |
| `-d` 값, `--debug` 값 | `False` | 디버그 모드를 활성화합니다. Windows에서는 PowerShell 공통 매개변수와 충돌하므로 짧은 옵션인 -d를 지원하지 않습니다. |
| `--data-dir` 값 | (비어 있음) | 데이터 저장 디렉터리입니다. 기본값은 운영 체제에 따라 다릅니다. |
| `--cache-dir` 값 | (비어 있음) | 모델 파일 등을 캐시하는 디렉터리입니다. 기본값은 `<data-dir>/cache`입니다. |
| `--huggingface-token` 값 | (비어 있음) | Hugging Face Hub 인증에 사용하는 사용자 액세스 토큰입니다. `HF_TOKEN` 환경 변수로도 설정할 수 있습니다. |
| `--insecure-tls` | `False` | 워커에서 서버로 또는 서버에서 외부 인증 ID 공급자로 연결할 때 HTTPS 인증서 검증을 생략합니다. 다른 방법으로 인증서를 검증할 수 없는 신뢰된 네트워크에서만 제한적으로 사용합니다. |
| `--bin-dir` 값 | (비어 있음) | 버전별 백엔드 실행 파일 등 추가 바이너리를 저장할 디렉터리입니다. |
| `--pipx-path` 값 | (비어 있음) | 버전별 백엔드를 설치할 때 사용하는 pipx 실행 파일의 경로입니다. |
| `--system-default-container-registry` 값 | `docker.io` | TokenFlash가 시스템 및 추론 이미지를 가져올 기본 컨테이너 레지스트리입니다.<br/>기본 구성에서는 모든 TokenFlash 이미지를 `tokenflash` 네임스페이스에 배치합니다. 여러 계층이 필요하면 마지막 단계가 `tokenflash`가 되도록 구성합니다(예: `awesome.com/amazing-group/amazing-subgroup/tokenflash`). 이 옵션이나 서버와 워커의 `system_default_container_registry` 설정 또는 `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY` 환경 변수에는 상위 경로를 지정합니다(예: `awesome.com/amazing-group/amazing-subgroup`).<br/>기본 워커, 실행기 및 런타임 이미지를 다른 네임스페이스로 옮기려면 서버와 워커의 `container_namespace`를 설정합니다. 개별 저장소는 `--image-repo` 및 `--benchmark-image-repo`로 지정합니다. |
| `--container-namespace` 값 | (비어 있음) | TokenFlash 워커, 실행기, 런타임, 벤치마크 및 캐시 서비스 이미지의 기본 네임스페이스입니다. `container_namespace` 설정이나 `TOKENFLASH_CONTAINER_NAMESPACE` 환경 변수로도 지정할 수 있습니다. |
| `--image-repo` 값 | `tokenflash/tokenflash` | TokenFlash 컨테이너의 기본 이미지 저장소를 재지정합니다. 버전 태그는 자동으로 추가되므로 값에 태그를 넣지 마세요.<br/>이미지 `tokenflash/tokenflash:<tag>`가 `tokenflash` 네임스페이스 외부(예: `awesome.com/amazing-group/amazing-subgroup/tokenflash-ai/tokenflash:<tag>`)에 있다면 먼저 `--system-default-container-registry=awesome.com/amazing-group/amazing-subgroup`에 상위 네임스페이스를 포함한 레지스트리를 지정합니다. 그런 다음 이 옵션이나 서버와 워커의 `image_repo` 설정 또는 `TOKENFLASH_IMAGE_REPO` 환경 변수에 `tokenflash-ai/tokenflash`를 지정합니다. |
| `--image-name-override` 값 | (비어 있음) | 태그나 다이제스트를 포함한 전체 컨테이너 이미지 경로입니다. 같은 설정 수준에서는 저장소 이름보다 우선합니다. |
| `--gateway-mode` 값 | `auto` | 게이트웨이 실행 모드입니다. embedded, in-cluster, external, disabled, auto(기본값) 중 하나를 선택합니다. |
| `--gateway-kubeconfig` 값 | (비어 있음) | 게이트웨이의 kubeconfig 파일 경로입니다. 게이트웨이 모드가 external일 때만 적용합니다. |
| `--gateway-namespace` 값 | `higress-system` | 게이트웨이 구성 요소를 배포할 네임스페이스입니다. |
| `--trusted-proxy-cidrs` 값 | (비어 있음) | 게이트웨이 앞단의 신뢰할 수 있는 프록시 네트워크를 CIDR로 지정합니다. 여러 네트워크는 옵션을 반복해 지정합니다. 클라이언트 IP를 확인할 때 `X-Forwarded-For`를 오른쪽부터 따라가며 등록한 프록시를 확인합니다. 지정하지 않으면 게이트웨이가 직접 확인한 주소만 사용하므로 클라이언트가 전달 헤더로 원본 주소를 조작할 수 없습니다. 프록시가 직접 `X-Forwarded-For`에 주소를 추가할 때만 해당 서브넷을 등록하세요. |
| `--service-discovery-name` 값 | (비어 있음) | DNS 서비스 검색에 사용하는 서비스 이름입니다. Kubernetes에서 서비스 검색을 사용할 때만 적용합니다. |
| `--namespace` 값 | (비어 있음) | TokenFlash가 게이트웨이 라우팅 규칙과 모델 인스턴스를 배포할 Kubernetes 네임스페이스입니다. |
| `--disable-tracing` | `False` | TokenFlash가 관리하는 추적 데이터 내보내기와 내장 Tempo를 비활성화합니다. |
| `--trace-otlp-endpoint` 값 | (비어 있음) | 추적 데이터를 외부 수신기로 보낼 OTLP/gRPC 주소(`host:port`)입니다. 지정하면 내장 Tempo 대신 이 수신기를 사용합니다. |
| `--log-otlp-endpoint` 값 | (비어 있음) | 구조화된 로그의 수집과 내보내기를 활성화할 전체 OTLP/HTTP 로그 URL입니다(예: `http://<collector-host>:4318/v1/logs`). |

### 서버 옵션 { #server-options }

| <div style="width:180px">옵션</div> | <div style="width:100px">기본값</div> | 설명 |
|--------------------------------------------------|--------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--port` 값 | `80` | 서버가 수신 대기할 포트입니다. |
| `-t` 값, `--token` 값 | (비어 있음) | 서버만 새로 설치할 때 토큰을 지정하면 기본 `Default Cluster`가 생성됩니다. `--enable-worker`를 사용하면서 토큰을 생략하면 서버가 토큰을 생성합니다. 내장 워커는 클러스터 토큰을 공유합니다. 기존 토큰이 있으면 유지하며 현재 값을 `<data-dir>/token`에 기록합니다. |
| `--tls-port` 값 | `443` | TLS 서버가 수신 대기할 포트입니다. |
| `--api-port` 값 | `30080` | TokenFlash API 서버가 수신 대기할 포트입니다. |
| `--proxy-port` 값 | `30079` | TokenFlash 프록시 서버가 수신 대기할 포트입니다. |
| `--database-port` 값 | `5432` | 내장 PostgreSQL 데이터베이스 포트입니다. |
| `--metrics-port` 값 | `10161` | 서버 메트릭을 제공할 포트입니다. |
| `--metrics-listen-address` 값 | `0.0.0.0` | 서버와 워커에서 메트릭을 제공할 IP 주소입니다. 모니터링 네트워크에서만 접근하도록 제한하세요. |
| `--disable-metrics` | `False` | 서버 메트릭을 비활성화합니다. |
| `--trace-ingest-port` 값 | `30082` | 인증된 워커의 추적 데이터를 받는 수집 프로세스의 내부 HTTP 포트입니다. |
| `--usage-ingest-port` 값 | `30081` | 게이트웨이의 사용량 보고를 수신하는 서비스의 수신 포트입니다. |
| `--usage-ingest-address` 값 | (비어 있음) | 사용량을 보고할 주소를 `host:port` 형식으로 지정합니다. 생략하면 내장 게이트웨이는 로컬 수집 서비스에, 그 외 구성에서는 API 서버에 사용량을 보고합니다. |
| `--gateway-watch-isolation` 값 | `auto` | 서버의 `/v2` API에 대한 GET 요청에 추론용 Wasm 필터를 적용하지 않아 장시간 모니터링 중에 이전 Wasm 인스턴스가 남는 것을 방지합니다. `auto`는 Higress 2.2.8 이상에서 격리를 활성화합니다. `on` 또는 `off`로 직접 설정할 수도 있습니다. |
| `--disable-usage-ingest` | `False` | 전용 수집 서비스를 거치지 않고 API 서버에 사용량을 직접 보고합니다. |
| `--disable-worker` | (비어 있음) | (지원 중단 예정) TokenFlash 서버의 내장 워커를 비활성화합니다. 신규 설치에서는 기본적으로 비활성화됩니다. 필요한 경우 --enable-worker로 활성화합니다. v2.0.1 이전에 설치한 환경에서는 하위 호환성을 위해 두 옵션을 모두 생략하면 내장 워커가 활성화됩니다. |
| `--enable-worker` | `False` | TokenFlash 서버의 내장 워커를 활성화합니다. |
| `--bootstrap-password` 값 | 자동 생성 | 기본 관리자 계정의 초기 비밀번호입니다. |
| `--jwt-token-expire-minutes` 값 | `120` | 웹 콘솔 세션 토큰과 쿠키의 유효 기간을 분 단위(1~525600)로 지정합니다. 활성 세션은 만료 전에 갱신할 수 있습니다. `TOKENFLASH_JWT_TOKEN_EXPIRE_MINUTES` 환경 변수로도 설정할 수 있습니다. |
| `--log-stream-timeout-seconds` 값 | `TOKENFLASH_PROXY_TIMEOUT_SECONDS` (기본값 `1800`) | 모델 인스턴스, 벤치마크 및 KV 캐시의 실시간 로그를 워커에 요청할 때 적용되는 전체 제한 시간(초)입니다. `0`으로 지정하면 전체 제한 시간이 해제됩니다. 출력이 없는 스트림은 여전히 `TOKENFLASH_PROXY_TIMEOUT_SECONDS`의 제한 시간(기본 `1800`초)이 지나면 종료됩니다. `TOKENFLASH_LOG_STREAM_TIMEOUT_SECONDS`로도 설정할 수 있습니다. |
| `--database-url` 값 | 내장 PostgreSQL | 데이터베이스 URL입니다. PostgreSQL 13.0 이상, MySQL 8.0.36 이상과 openGauss(postgresql://), OceanBase(mysql://) 등 호환 데이터베이스를 지원합니다. 예: postgresql://username:password@host:port/dbname 또는 mysql://username:password@host:port/dbname |
| `--redis-url` 값 | 없음 | 로드 밸런싱 플러그인처럼 빠른 상태 공유가 필요한 기능에 사용하는 외부 Redis URL입니다. 형식은 `redis://host[:port][/db]`입니다. 인증 정보가 게이트웨이 사용자 지정 리소스에 기록되지 않도록 인증 정보가 포함된 URL은 거부합니다. TLS(`rediss://`)는 지원하지 않습니다. |
| `--ssl-keyfile` 값 | (비어 있음) | SSL 개인 키 파일 경로입니다. |
| `--ssl-certfile` 값 | (비어 있음) | SSL 인증서 파일 경로입니다. |
| `--ssl-ca-certfile` 값 | (비어 있음) | 워커가 TokenFlash 서버를 검증하는 데 사용할 PEM 형식의 CA 번들 경로입니다. 사설 CA에서 서명한 서버 인증서를 사용하면 필수입니다. |
| `--force-auth-localhost` | (미설정) | (지원 중단 예정, 동작에 영향 없음) 로컬 호스트의 요청도 항상 인증 절차를 거칩니다. 이 옵션은 하위 호환성을 위해 유지되며 향후 제거될 예정입니다. |
| `--scheduler-validation` | (미설정) | [엔진 호환성 검사](../environment-variables.md#engine-compatibility-checks)에 `strict` 또는 `warn`를 강제로 적용합니다. 지정하지 않으면 모델과 역할에 설정한 값을 사용합니다. |
| `--disable-update-check` | `False` | 업데이트 확인을 비활성화합니다. |
| `--ota-server-url` 값 | (비어 있음) | 공식 소스용 OTA 미러의 기본 URL입니다. 생략하면 원격 갱신이 비활성화됩니다. 패키지에 포함된 콘텐츠는 오프라인에서도 사용할 수 있습니다. |
| `--disable-openapi-docs` | `False` | 자동으로 생성되는 OpenAPI 문서 엔드포인트(/docs의 Swagger UI, /redoc의 ReDoc, /openapi.json의 명세)를 비활성화합니다. |
| `--model-catalog-file` 값 | (비어 있음) | 모델 카탈로그 파일 경로 또는 URL입니다. |
| `--enable-cors` | `False` | 서버에서 교차 출처 리소스 공유(CORS)를 활성화합니다. |
| `--allow-credentials` | `False` | 교차 출처 요청에서 쿠키 및 인증 정보 사용을 허용합니다. |
| `--allow-origins` 값 | `["*"]` | 교차 출처 요청을 허용할 출처입니다. 여러 출처는 옵션을 반복해 지정합니다. 예: `--allow-origins https://example.com --allow-origins https://api.example.com` |
| `--allow-methods` 값 | `["GET", "POST"]` | 교차 출처 요청을 허용할 HTTP 메서드입니다. 여러 메서드는 옵션을 반복해 지정합니다. 예: `--allow-methods GET --allow-methods POST` |
| `--allow-headers` 값 | `["Authorization", "Content-Type", "X-API-Key"]` | 교차 출처 요청에서 허용할 HTTP 요청 헤더입니다. 여러 헤더는 옵션을 반복해 지정합니다. 예: `--allow-headers Authorization --allow-headers X-API-Key --allow-headers Content-Type` |
| `--oidc-issuer` 값 | (비어 있음) | OpenID Connect 발급자 URL입니다. |
| `--oidc-client-id` 값 | (비어 있음) | OpenID Connect 클라이언트 ID입니다. |
| `--oidc-client-secret` 값 | (비어 있음) | OpenID Connect 클라이언트 시크릿입니다. |
| `--oidc-redirect-uri` 값 | (비어 있음) | OIDC 애플리케이션에 등록한 리디렉션 URI입니다. `<server-url>/auth/oidc/callback`로 설정해야 합니다. |
| `--external-auth-post-logout-redirect-key` 값 | (비어 있음) | 로그아웃 후 리디렉션에 사용하는 매개변수 이름입니다. ID 공급자에 관계없이 OIDC와 SAML에 모두 적용됩니다. |
| `--oidc-pkce` | `False` | OIDC 로그인에서 `S256` 방식의 PKCE를 활성화합니다. |
| `--oidc-skip-userinfo` | `False` | OIDC userinfo_endpoint에 요청하지 않고 헤더에서 사용자 정보를 직접 읽습니다. |
| `--oidc-use-userinfo` | (비어 있음) | [지원 중단 예정] 인증 후 UserInfo 엔드포인트에서 사용자 정보를 가져옵니다. |
| `--saml-idp-server-url` 값 | (비어 있음) | SAML ID 공급자(IdP) 서버 URL |
| `--saml-idp-entity-id` 값 | (비어 있음) | SAML ID 공급자의 엔터티 ID |
| `--saml-idp-x509-cert` 값 | (비어 있음) | SAML ID 공급자의 X.509 인증서 |
| `--saml-sp-entity-id` 값 | (비어 있음) | SAML 서비스 공급자(SP)의 엔터티 ID |
| `--saml-sp-acs-url` 값 | (비어 있음) | SAML 서비스 공급자의 어설션 소비자 서비스(ACS) URL입니다. `<server-url>/auth/saml/callback`로 설정해야 합니다. |
| `--saml-sp-x509-cert` 값 | (비어 있음) | SAML 서비스 공급자의 X.509 인증서 |
| `--saml-sp-private-key` 값 | (비어 있음) | SAML 서비스 공급자의 개인 키 |
| `--saml-idp-logout-url` 값 | (비어 있음) | SAML ID 공급자의 통합 로그아웃 엔드포인트 URL |
| `--saml-sp-slo-url` 값 | (비어 있음) | SAML 서비스 공급자의 통합 로그아웃 서비스 콜백 URL(예: `<server-url>/auth/saml/logout/callback`) |
| `--saml-security` 값 | (비어 있음) | JSON 형식의 SAML 보안 설정 |
| `--cas-server-url` 값 | (비어 있음) | CAS(Central Authentication Service) 서버의 기본 URL입니다(예: `https://cas.example.com/cas`). 설정하면 CAS 로그인이 활성화되며 `--cas-callback-url` 또는 `--server-external-url`을 지정해야 합니다. |
| `--cas-callback-url` 값 | (비어 있음) | CAS 서버에 등록한 콜백 URL입니다. CAS를 활성화하면 필수입니다. 단, `--server-external-url`이 설정되어 있으면 기본값으로 `<server-external-url>/auth/cas/callback`을 사용합니다. |
| `--cas-validate-endpoint` 값 | `/p3/serviceValidate` | `--cas-server-url`을 기준으로 한 CAS 티켓 검증 엔드포인트의 상대 경로입니다. `/serviceValidate`는 CAS 3.0 이전 서버에서 사용하며 속성을 지원하지 않습니다. |
| `--cas-username-attribute` 값 | (비어 있음) | TokenFlash 사용자 이름으로 사용할 CAS XML 속성 이름입니다. 지정하지 않으면 CAS의 `cas:user` 요소를 사용합니다. |
| `--cas-full-name-attribute` 값 | (비어 있음) | 사용자의 전체 이름으로 사용할 CAS XML 속성 이름입니다. |
| `--cas-avatar-attribute` 값 | (비어 있음) | 사용자의 프로필 이미지 URL로 사용할 CAS XML 속성 이름 |
| `--external-auth-provider-name` 값 | (비어 있음) | 로그인 페이지의 SSO 버튼에 표시할 ID 공급자 이름입니다(예: `Okta`). 지정하지 않으면 프로토콜 이름(OIDC, SAML, CAS)을 표시합니다. |
| `--external-auth-name` 값 | (비어 있음) | 외부 인증 사용자 정보에서 사용자 이름으로 사용할 항목입니다. 예: preferred_username |
| `--external-auth-full-name` 값 | (비어 있음) | 외부 인증 사용자 정보에서 사용자의 전체 이름으로 사용할 항목입니다. `name` 또는 `firstName+lastName`처럼 여러 항목을 조합할 수도 있습니다. |
| `--external-auth-avatar-url` 값 | (비어 있음) | 외부 인증 사용자 정보에서 프로필 이미지 URL로 사용할 항목입니다. |
| `--external-auth-default-inactive` | `False` | 새 사용자를 기본적으로 비활성 상태로 생성하려면 true로 설정합니다. |
| `--external-auth-insecure-skip-tls-verify` | `False` | 외부 ID 공급자(OIDC 또는 CAS)와 통신을 시작할 때 TLS 인증서 검증을 생략합니다. 자체 서명 인증서를 사용하는 격리된 테스트 환경에서만 사용하며 운영 환경에서는 사용하지 마세요. |
| `--server-external-url` 값 | (비어 있음) | 워커 등록용 외부 서버 URL입니다. 클라우드 공급자를 통해 워커를 프로비저닝할 때 워커가 서버에 연결할 수 있도록 지정해야 합니다. |
| `--trusted-hosts` 값 | (비어 있음) | 리버스 프록시 뒤에서 허용할 `X-Forwarded-Host` 헤더 값 목록입니다. 지정하지 않으면 `--server-external-url`에서 가져옵니다. 둘 다 지정하지 않으면 기본값인 `*`가 적용되어 모든 호스트를 허용합니다. 서버에 신뢰할 수 있는 프록시를 통해서만 접근하도록 제한한 경우에만 권장합니다. |
| `--saml-sp-attribute-prefix` 값 | (비어 있음) | SAML 서비스 공급자 속성의 접두사입니다. --external-auth-\*에 지정된 속성을 가져올 때 사용합니다. |
| `--gateway-concurrency` 값 | `16` | 내장 게이트웨이의 동시 연결 수입니다. |
| `--disable-builtin-observability` | `False` | 내장 Grafana 및 Prometheus 서비스를 비활성화합니다. |
| `--trace-query-url` 값 | (비어 있음) | 배포 상세 화면에서 Tempo를 조회할 HTTP(S) 기본 URL입니다. |
| `--log-query-url` 값 | (비어 있음) | `/v2/system/logs` 및 플랫폼 진단 도구에서 내보낸 시스템 로그를 조회할 Loki HTTP(S) 기본 URL입니다. HTTPS 인증은 `TOKENFLASH_LOG_QUERY_AUTHORIZATION`으로 설정합니다. |
| `--log-query-ca-file` 값 | (비어 있음) | Loki HTTPS 쿼리용 사용자 지정 CA 번들 경로입니다. `--log-query-url`에는 `https://`로 시작하는 주소를 지정해야 합니다. |
| `--builtin-prometheus-port` 값 | `19090` | 내장 Prometheus 서비스 포트입니다. |
| `--builtin-grafana-port` 값 | `13000` | 내장 Grafana 서비스 포트입니다. |
| `--prometheus-url` 값 | (비어 있음) | 메트릭 조회에 사용할 외부 Prometheus의 기본 URL입니다. 비워 두면 활성화된 내장 Prometheus를 사용합니다. 별도의 모니터링 시스템을 운영할 때 모델 및 PD 대시보드, 대역폭 자체 점검 등 메트릭 기반 기능을 유지하려면 이 값을 설정합니다. |
| `--grafana-url` 값 | (비어 있음) | 대시보드 리디렉션 및 프록시에 사용하는 Grafana 기본 URL입니다. 컨테이너 내부에서만 해석되는 호스트 이름은 사용할 수 없으며 브라우저에서 접근 가능해야 합니다. 지정하면 내장 Grafana와 Prometheus가 비활성화됩니다. 외부 Grafana를 사용할 때만 필요합니다. |
| `--grafana-worker-dashboard-uid` 값 | (비어 있음) | 워커 대시보드로 이동할 때 사용할 Grafana 대시보드 UID입니다. |
| `--grafana-model-dashboard-uid` 값 | (비어 있음) | 모델 대시보드로 이동할 때 사용할 Grafana 대시보드 UID입니다. |
| `--benchmark-archive-max-total-bytes` 값 | `0` | 서버에서 공유 정책을 처음 초기화할 때 적용할 벤치마크 아카이브의 총용량(바이트)입니다. 0은 제한 없음을 뜻합니다. 현재 적용 중인 한도는 벤치마크 페이지의 아카이브 저장소에서 변경합니다. |
| `--benchmark-archive-retention-days` 값 | (비어 있음) | 벤치마크 아카이브 보존 기간(일)입니다. 지정하지 않으면 벤치마크 기록과 함께 보존합니다. |
| `--benchmark-archive-sample-step-seconds` 값 | `5` | 벤치마크 모니터링 데이터의 저장 간격으로 요청할 값(초)입니다. |
| `--benchmark-archive-source-interval-seconds` 값 | (비어 있음) | 벤치마크 차트에 사용하는 외부 Prometheus 데이터 원본의 실제 갱신 간격(초)입니다. |
| `--benchmark-archive-flush-interval-seconds` 값 | `60` | 벤치마크 아카이브 체크포인트 저장 간격(초)입니다. 벤치마크가 끝나면 최종 수집이 별도로 예약됩니다. |
| `--benchmark-archive-settle-seconds` 값 | `30` | 벤치마크가 끝난 후 원본 메트릭이 모두 도착할 때까지 기다리는 시간(초)입니다. |
| `--benchmark-archive-max-concurrency` 값 | `2` | 서버별로 동시에 실행할 수 있는 벤치마크 아카이브 작업의 최대 개수입니다. |
| `--benchmark-archive-max-run-bytes` 값 | `268435456` | 벤치마크 아카이브의 압축 전후에 각각 적용되는 최대 크기(바이트)입니다. |

### 워커 옵션 { #worker-options }

| <div style="width:180px">옵션</div> | <div style="width:100px">기본값</div> | 설명 |
|------------------------------------------|----------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `-t` 값, `--token` 값 | (비어 있음) | 워커에서는 이 옵션에 대상 클러스터의 등록 토큰을 지정합니다. `Add Worker` → `Run command`에서 확인할 수 있습니다. 기본 제공 `Default Cluster`의 토큰은 서버의 `<data-dir>/token`에서도 확인할 수 있습니다. 재시작 시 다시 등록할 수 있도록 토큰을 안전하게 보관합니다. |
| `-s` 값, `--server-url` 값 | (비어 있음) | 연결할 서버입니다. |
| `--worker-name` 값 | (비어 있음) | 워커 노드 이름입니다. 기본값은 호스트 이름입니다. |
| `--worker-ip` 값 | (비어 있음) | 워커 노드의 IP 주소입니다. 기본적으로 자동 감지합니다. |
| `--disable-worker-metrics` | `False` | 메트릭을 비활성화합니다. |
| `--worker-metrics-port` 값 | `10151` | 메트릭을 제공할 포트입니다. |
| `--worker-port` 값 | `10150` | 워커가 수신 대기할 포트입니다. 모든 워커에서 같은 포트를 사용합니다. |
| `--worker-trace-proxy-port` 값 | (자동) | 워커의 OTLP 추적 프록시가 사용하는 루프백 포트입니다. 기본적으로 워커가 자동 할당한 포트를 저장해 재사용합니다. (`TOKENFLASH_WORKER_TRACE_PROXY_PORT`) |
| `--service-port-range` 값 | `40000-40063` | 추론 서비스의 포트 범위입니다. 'N1-N2' 형식의 문자열로 지정하며 양 끝 포트도 포함합니다. |
| `--ray-port-range` 값 | `41000-41999` | vLLM 분산 배포에서 사용하는 Ray 서비스의 포트 범위입니다. 'N1-N2' 형식의 문자열로 지정하며 양 끝 포트도 포함합니다. |
| `--log-dir` 값 | (비어 있음) | 로그 저장 디렉터리입니다. |
| `--system-reserved` 값 | (비어 있음) | 스케줄링 시 워커에 예약할 리소스를 GiB 단위로 지정합니다. 기본값은 예약 없음입니다. 예: '{\"ram\": 2, \"vram\": 1}'. |
| `--enable-hf-transfer` | `False` | [지원 중단] huggingface_hub v1.0부터 hf_transfer 지원이 제거되어 이 옵션은 작동하지 않습니다. 현재 기본 다운로더는 hf_xet입니다. |
| `--enable-hf-xet` | `False` | [지원 중단 예정] Hugging Face Xet으로 모델 파일을 내려받도록 설정합니다. |
| `--worker-ifname` 값 | (비어 있음) | 워커 노드의 네트워크 인터페이스 이름입니다. 기본적으로 자동 감지합니다. |
| `--kv-transfer-ifname` 값 | (비어 있음) | 내장 vLLM NIXL 및 SGLang NIXL 배포에서 KV를 전송할 인터페이스입니다. Linux 인터페이스(`ens5f0`), RDMA HCA 포트(`mlx5_2:1`) 또는 쉼표로 구분한 장치 목록(예: `ens5f0,ens6f0`)을 지정합니다. [KV 전송 인터페이스 선택](../user-guide/pd-disaggregation.md#the-kv-transfer-interface)을 참고하세요. |
| `--proxy-mode` 값 | (비어 있음) | 모델 인스턴스에 접근할 프록시 모드입니다. `direct`, `worker` 또는 `tunnel`을 선택합니다. 터널 모드에서는 워커가 서버로 연결하므로 방화벽이나 NAT 뒤에 있는 워커에 적합합니다. 내장 워커의 기본값은 `direct`이며 독립 실행형 워커의 기본값은 `worker`입니다. |
| `--benchmark-image-repo` 값 | `tokenflash/benchmark-runner` | TokenFlash 벤치마크 컨테이너의 이미지 저장소를 재지정합니다. `--image-repo`와 달리 입력한 값을 그대로 사용하므로 태그를 포함합니다.<br/>이미지 `tokenflash/benchmark-runner:<tag>`가 `tokenflash` 네임스페이스 외부(예: `awesome.com/amazing-group/amazing-subgroup/tokenflash-ai/benchmark-runner:<tag>`)에 있다면 먼저 `--system-default-container-registry=awesome.com/amazing-group/amazing-subgroup`에 상위 네임스페이스를 포함한 레지스트리를 지정합니다. 그런 다음 이 옵션이나 워커의 `benchmark_image_repo` 설정 또는 `TOKENFLASH_BENCHMARK_IMAGE_REPO` 환경 변수에 `tokenflash-ai/benchmark-runner:<tag>`를 지정합니다. |
| `--benchmark-dir` 값 | `<data-dir>/benchmarks` | 벤치마크 결과를 저장할 디렉터리입니다. |
| `--benchmark-max-duration-seconds` 값 | (비어 있음) | 벤치마크의 최대 실행 시간입니다. 비워 두면 제한 시간이 적용되지 않습니다. |

### 사용 가능한 환경 변수 { #available-environment-variables }

대부분의 명령줄 매개변수는 이름을 대문자로 바꾸고 `TOKENFLASH_` 접두사를 붙인 환경 변수로도 설정합니다. 예를 들어 `--data-dir`는 `TOKENFLASH_DATA_DIR`로 설정할 수 있습니다.

그 밖의 환경 변수는 [환경 변수 문서](../environment-variables.md)를 참고하세요.

## 설정 파일 { #config-file }

!!! warning "게이트웨이 사용량 보고"

    서버와 패키지에 포함된 `tokenflash-token-usage` 모듈(`1.8.0`), 생성된 설정을 함께 업그레이드하세요. 별도 모듈 URL을 지정할 때도 같은 빌드를 사용하세요. 보고용 인증 정보는 `report_header_add`에만 설정하고 `header_add`나 외부 권한 확인용 헤더에는 넣지 마세요. 버전이 다르면 재시도 한도에 도달한 뒤 사용량 기록이 누락될 수 있습니다. 롤백할 때는 추론 요청 접수를 잠시 중단하고 신뢰할 수 있는 서비스만 내부 메트릭 엔드포인트에 접근할 수 있도록 제한한 뒤 세 항목을 함께 복원하세요.

**서버만 실행하는 경우** 아래 YAML을 서버에 `server.yaml`로 저장하고 `tokenflash start --config-file server.yaml`을 실행하세요. 데이터를 영구 보관할 수 있고 쓰기 권한이 있는 디렉터리를 지정하세요. 이 예시에서는 권한 확인 서비스에 연결할 수 없으면 게이트웨이가 권한 확인이 필요한 요청을 거부합니다. 원격 워커를 연결하기 전에 TLS 또는 신뢰할 수 있는 HTTPS 리버스 프록시를 설정하세요.

```yaml
data_dir: /var/lib/tokenflash
enable_worker: false
api_port: 30080
usage_ingest_port: 30081
gateway_watch_isolation: auto
gateway_plugin:
  tokenflash-ext-auth:
    config:
      failure_mode_allow_authenticated: false
```

**독립 워커를 실행하는 경우** 다른 호스트에 아래 YAML을 `worker.yaml`로 저장하세요. `server_url`을 워커에서 접속할 수 있는 HTTPS 주소로 바꾸고 각 워커에 고유한 `worker_name`을 지정하세요. 시크릿 관리 도구로 대상 클러스터의 등록 토큰을 환경 변수 `TOKENFLASH_TOKEN`에 주입한 다음 `tokenflash start --config-file worker.yaml`을 실행하세요. 워커 설정을 `server.yaml`에 추가하지 마세요.

```yaml
data_dir: /var/lib/tokenflash
server_url: https://tokenflash.example.com
worker_name: inference-worker-01
worker_port: 10150
worker_metrics_port: 10151
service_port_range: 40000-40063
proxy_mode: worker
```
