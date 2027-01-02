# 관측 가능성 { #observability }

Prometheus와 Grafana로 TokenFlash 메트릭을 모니터링하고 추론 로그와 트레이스로 개별 요청을 분석하는 방법을 설명합니다.

## 개요 { #overview }

TokenFlash는 모델 서빙과 GPU 자원 관리를 위한 다양한 메트릭을 제공합니다. Prometheus와 Grafana를 연동하면 메트릭을 실시간으로 수집, 저장, 시각화해 시스템 상태를 모니터링하고 문제의 원인을 파악할 수 있습니다.

## 플랫폼 내 모델 모니터링 { #native-model-monitoring }

**모델 서비스 → 모델 배포**에서 배포 이름을 클릭하면 성능 요약, 모니터링, 인스턴스, GPU 리소스, 설정을 확인할 수 있습니다. 요청 추적 탭은 플랫폼 관리자에게만 표시됩니다. 모니터링 그룹은 개별적으로 펼칠 수 있으며 선택한 시간 범위, 인스턴스 및 PD 역할 필터가 공통으로 적용됩니다.

- 런타임 차트는 추론 엔진의 메트릭을 사용합니다. 엔진 측정값이 누락되어도 게이트웨이의 측정값으로 대체하지 않습니다. PD 지연 시간에는 측정한 역할이 표시됩니다. 해당 역할 내부의 요청을 측정한 값이므로 클라이언트 요청 전체의 지연 시간과 다를 수 있습니다.
- 지원되는 지연 시간 통계는 평균, P50, P95, P99입니다. 통계 행에는 선택한 기간 전체의 값이 표시되고 추세 그래프의 각 점에는 화면에 표시된 더 짧은 계산 구간이 적용됩니다. 측정값이 없는 구간은 0으로 채우지 않고 비워 둡니다. 지원되지 않는 항목, 해당 없는 항목, 측정 실패, 오래된 데이터도 구분합니다.
- GPU 및 호스트 추세에는 소유자 정보가 포함된 고정 식별자를 사용합니다. 새 식별자를 기준으로 이력을 수집하려면 워커를 업그레이드하세요. 이전 버전의 워커도 마지막으로 보고한 디바이스 값을 제공할 수 있습니다. 디바이스의 과거 소유 관계를 확인할 수 없으면 GPU 인덱스만으로 이력을 재구성하지 않습니다. 물리적 측정값에는 같은 디바이스나 호스트를 공유하는 다른 워크로드의 사용량도 포함됩니다.
- 런타임 이력은 현재 인스턴스와 관측된 데이터 소스의 실행 구간을 대상으로 합니다. 하드웨어 이력은 현재 연결된 디바이스와 기록된 소유자를 기준으로 합니다. 두 이력 모두 과거의 모든 배치 변경 사항을 기록한 감사 로그로 사용할 수는 없습니다.

모델 모니터링, 모델 대시보드로의 이동, 벤치마크 모니터링에는 조직 소유자 또는 플랫폼 관리자 권한이 필요합니다. TokenFlash는 요청한 배포나 벤치마크 및 관련 자원에 대한 조회 권한도 확인합니다.

워커 및 GPU 모니터링과 해당 대시보드로의 이동 권한은 자원 조회 권한을 따릅니다. 조직 구성원은 자신이 조회할 수 있는 자원에 대해 이 API를 사용할 수 있습니다. Grafana와 Prometheus 프록시 API는 각각 별도의 권한을 확인합니다.

모델 메트릭 조회 API는 `GET /v2/models/{id}/metrics`와 `GET /v2/models/{id}/resource-metrics`입니다. 클라이언트는 허용된 필터만 지정할 수 있으며 PromQL을 직접 보내지 않습니다. 차트, 표, CSV 내보내기는 모두 같은 권한 검사를 거친 결과를 사용합니다.

## 내장 모니터링(기본값) { #built-in-observability-default }

기본적으로 TokenFlash는 내장 Prometheus와 Grafana를 함께 시작합니다. 다음 주소에서 접속할 수 있습니다.

- **Prometheus** — `http://your_tokenflash_server_host_ip/prometheus`
- **Grafana** — `http://your_tokenflash_server_host_ip/grafana`

내장 Grafana는 익명 사용자에게 뷰어 권한을 허용하며 로그인 양식은 비활성화되어 있습니다. 관리자 계정의 기본 사용자 이름과 비밀번호는 각각 `admin` 및 `grafana`입니다.

## 외부 모니터링 연동(선택 사항) { #external-observability-optional }

외부 Prometheus와 Grafana를 사용하려면 제공된 Docker Compose 파일을 사용하는 것이 좋습니다.

`TOKENFLASH_REPOSITORY`에 저장소 URL을, `TOKENFLASH_REF`에 현재 버전에서 검증한 릴리스 태그나 브랜치를 지정하세요.

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/docker-compose
```

시작하기 전에 `TOKENFLASH_GRAFANA_URL`에 브라우저에서 접근할 수 있는 Grafana URL을 지정하세요. `grafana`처럼 컨테이너 내부에서만 사용할 수 있는 호스트 이름은 피하세요.

외부 Prometheus와 Grafana를 시작합니다. 이 설정에서는 내장 모니터링이 비활성화됩니다.

```bash
sudo docker compose -f docker-compose.external-observability.yaml up -d
```

이미 외부 Prometheus와 Grafana를 운영 중이라면 직접 설정할 수 있습니다.

1. **Prometheus에서 TokenFlash 메트릭 수집**. 다음 예시처럼 TokenFlash 메트릭 엔드포인트(기본값 `:10161`)와 워커 검색 엔드포인트를 수집 대상에 추가하세요.

   ```yaml
   scrape_configs:
     - job_name: tokenflash-worker-discovery
       scrape_interval: 5s
       http_sd_configs:
         - url: "http://<tokenflash_server_host>:10161/metrics/targets"
           refresh_interval: 1m
     - job_name: tokenflash-server
       scrape_interval: 10s
       static_configs:
         - targets: ["<tokenflash_server_host>:10161"]
   ```

   `tunnel` 프록시 모드의 워커에는 서버의 포워드 프록시(기본 포트 `30079`)를 통해서만 접근할 수 있습니다. 프록시는 중계하는 요청마다 인증을 확인합니다. 이 워커의 메트릭을 수집하려면 프록시 인증에 TokenFlash API 키를 사용하는 수집 작업을 추가하세요. 화면에서 키를 만든 뒤 변경하지 않고 그대로 복사하세요. 생성되는 키의 형식은 `tokenflash_<access_key>_<secret_key>`입니다.

   ```yaml
     - job_name: tokenflash-proxy-worker-discovery
       scrape_interval: 5s
       proxy_url: "http://<tokenflash_server_host>:30079"
       authorization:
         credentials: "<tokenflash_api_key>"
       http_sd_configs:
         - url: "http://<tokenflash_server_host>:10161/metrics/proxy-targets"
           refresh_interval: 1m
   ```
2. **Grafana에 TokenFlash 대시보드 가져오기**. `docker-compose/grafana/grafana_dashboards/` 디렉터리에서 제공하는 대시보드를 기본으로 사용하세요.
3. **TokenFlash에 외부 Grafana 연결**. 대시보드로 정상적으로 이동할 수 있도록 `TOKENFLASH_GRAFANA_URL`에 브라우저에서 접근할 수 있는 외부 Grafana URL을 지정하세요.

## 메트릭 조회 { #accessing-metrics }

- **TokenFlash 메트릭 엔드포인트**는 `http://<tokenflash_server_host>:10161/metrics`에서 조회할 수 있습니다.
- **TokenFlash 워커 메트릭 수집 대상**은 `http://<tokenflash_server_host>:10161/metrics/targets`에서 확인할 수 있습니다.
- **Prometheus 화면**
  기본 주소는 `http://<host>:19090`입니다. `--builtin-prometheus-port` 또는 `TOKENFLASH_BUILTIN_PROMETHEUS_PORT`로 지정한 포트로도 접속할 수 있습니다.
- **Grafana 화면**
  기본 주소는 `http://<host>:13000`입니다. `--builtin-grafana-port` 또는 `TOKENFLASH_BUILTIN_GRAFANA_PORT`로 지정한 포트로도 접속할 수 있습니다. 내장 Grafana는 익명 사용자에게 뷰어 권한을 허용하며 로그인 양식은 비활성화되어 있습니다. 관리자 계정의 기본 사용자 이름과 비밀번호는 각각 `admin` 및 `grafana`입니다.

## 추론 로그와 트레이스 { #inference-logs-and-traces }

`X-TokenFlash-Request-Id` 응답 헤더로 추론 로그, 트레이스 및 사용량 기록을 조회하세요. 내장 게이트웨이는 항상 이 헤더를 추가합니다. Docker로 배포한 서버는 기본적으로 내장 Tempo에 트레이스를 전송합니다. Helm으로 서버를 설치하면 기본적으로 전용 Tempo 워크로드가 배포됩니다. 로그 내보내기는 별도로 구성하며 로그 엔드포인트가 필요합니다.

게이트웨이를 비활성화한 기본 프록시 모드에서는 TokenFlash가 모든 추론 요청에 플랫폼 UUID를 생성하고 `X-TokenFlash-Request-Id` 응답 헤더에 담아 반환하며 사용량 기록에 저장합니다. 트레이스 또는 로그 내보내기가 활성화되어 있다면 하위 서비스에 전달할 때 클라이언트가 보낸 `X-Request-Id`도 이 UUID로 교체합니다. 따라서 워커와 엔진의 로그, 트레이스, 사용량 기록에서 같은 ID를 사용합니다. 클라이언트에서는 반환된 플랫폼 ID와 업무용 요청 ID를 연결해 두세요. 두 내보내기가 모두 꺼져 있으면 하위 서비스에 전달되는 클라이언트의 `X-Request-Id`는 유지되며 응답에는 여전히 `X-TokenFlash-Request-Id`가 포함됩니다.

| 트레이스 전송 대상 또는 설정 | Docker | Helm |
| --- | --- | --- |
| 내장 Tempo | 서버의 기본 설정 | 서버 릴리스의 기본 설정 |
| 외부 OTLP/gRPC 수신기 | `TOKENFLASH_TRACE_OTLP_ENDPOINT` 설정 | `tracing.endpoint` 설정 |
| 내장 Tempo 블록 보관 기간(기본값 `168h`) | `TOKENFLASH_BUILTIN_TEMPO_RETENTION` 설정 | `tracing.tempo.retention` 설정 |
| 비활성화 | `TOKENFLASH_DISABLE_TRACING=true` 설정 | `tracing.enabled=false` 설정 |

Tempo는 주기적으로 보관 기간이 지난 블록을 정리합니다. 보관 기간은 블록이 만들어진 시점을 기준으로 합니다. 전체 디스크 사용량은 수집한 트레이스의 양과 쓰기 전 로그(WAL), 압축 병합, 삭제 대기 중인 블록에 필요한 공간에 따라 달라집니다.

보관할 블록의 용량은 초당 수집하는 트레이스 수에 트레이스당 디스크의 평균 블록 크기(바이트)와 보관 기간(초)을 곱해 추정합니다. 예를 들어 초당 요청 10건, 샘플링 비율 100%, 수집한 요청당 트레이스 한 건, 트레이스당 디스크 블록 크기 1,000바이트로 가정합니다. 하루에는 약 864MB, 일주일에는 약 6.05GB의 블록이 쌓입니다. 여유 공간을 50% 확보하면 약 9.1GB가 필요합니다. 실제 운영 환경과 유사한 부하에서 트레이스당 블록 크기와 WAL, 압축 병합, 삭제 대기 블록의 최대 공간 사용량을 측정해 볼륨 크기와 여유 공간을 결정하세요.

배포 세부 정보의 **요청 추적**에는 처음에 최근 24시간 동안 조건에 일치하는 플랫폼 요청이 최대 20건 표시됩니다. 조직 소유자와 플랫폼 관리자는 접근 권한이 있는 모델의 트레이스를 조회할 수 있습니다. 시간 범위를 지정하고 인스턴스, HTTP 상태 또는 최소 요청 소요 시간으로 필터링하세요. 특정 요청을 찾으려면 정확한 `X-TokenFlash-Request-Id` 값을 붙여 넣으세요. 외부 Tempo를 사용한다면 `TOKENFLASH_TRACE_QUERY_URL` 또는 `tracing.queryURL`을 설정하세요.

**더 불러오기**를 선택하면 같은 필터로 검색한 결과가 추가됩니다. 클릭할 때마다 검색을 한 번 수행합니다. 결과는 표본이므로 요청이 몰릴 때 일부 요청이 누락될 수 있습니다. 폴백이 발생하면 두 모델에 모두 기록이 표시될 수 있습니다. HTTP 200을 받은 뒤 끊어진 스트림은 **2xx**와 **연결 끊김** 조건에 모두 일치할 수 있습니다. 요청을 열면 최종 결과와 재시도 내역, 기록된 라우터·프리필·디코딩 스팬을 확인할 수 있습니다. 인스턴스를 직접 호출한 요청은 목록에 표시되지 않습니다.

`GET /v2/models/{id}/request-traces` API는 `q`(플랫폼 요청 ID와 정확히 일치), `window` 또는 `start`와 `end`(Unix 시간, 초 단위), `instance_id`(플랫폼 진입 인스턴스), `http_status`, `min_duration_ms`, `page_size`(1~200)를 받습니다. `next_query`가 반환되면 필터를 유지한 채 `window` 대신 그 안의 필드를 전달하세요. 배치 간 결과가 겹칠 수 있으므로 `trace_id`와 `entry_span_id`의 조합으로 중복을 제거하세요. `truncated`가 참이면 요청이 몰린 구간을 건너뛰었거나 Tempo가 일부 검색 작업을 마치지 못해 결과가 부분적으로 반환된 상태입니다. Tempo에서 검색이 완료되지 않았고 일치하는 결과도 없다고 보고하면 API는 재시도할 수 있도록 HTTP 503을 반환합니다.

외부 Tempo를 사용할 때는 TokenFlash 설치 환경마다 별도의 Tempo 인스턴스나 테넌트를 할당하세요. 여러 설치 환경에서 하나의 Tempo 클러스터를 사용하면 각 환경의 수집 및 조회 엔드포인트가 그 환경에 할당된 테넌트를 선택하도록 구성하세요. 모델 ID는 각 TokenFlash 환경 안에서만 고유합니다. 테넌트를 공유하면 다른 환경에서 모델 ID가 같은 요청이 노출될 수 있습니다.

로그 내보내기를 활성화하면 서버와 워커는 컨테이너 콘솔에 단일 JSON 스트림으로 로그를 출력합니다. Alloy는 이 스트림과 지원되는 형식의 엔진 로그를 함께 읽습니다. 버린 레코드를 확인하려면 Alloy의 `otelcol_processor_filter_logs_filtered_total` 메트릭을 `engine_format` 또는 `higress_format` 구성 요소에서 확인하세요. 엔진 필터는 인식할 수 있는 로그 접두사가 없는 독립적인 일반 텍스트 줄을 제외합니다.

표준 방식으로 vLLM 또는 SGLang을 시작할 때 로그 내보내기가 활성화되어 있으면 TokenFlash가 자동으로 설정합니다(`vLLM >= 0.10.1`, `SGLang >= 0.5.9`). 관리형 러너 이미지의 트레이스 내보내기도 자동으로 구성합니다(`vLLM >= 0.17.0`, `SGLang >= 0.5.12`). 관리형 PD 라우터 레시피에는 지원되는 관측 기능의 기본 설정이 적용됩니다. 이전 버전이나 사용자 지정 이미지는 기존 방식으로 시작하고 명시적으로 지정한 텔레메트리 설정이 항상 우선합니다.

특정 배포의 엔진과 관리형 PD 라우터에서 자동 추적을 끄려면 배포의 **고급 옵션 → 환경 변수**에 `TOKENFLASH_DISABLE_ENGINE_TRACING=1`를 설정하고 인스턴스를 다시 시작하세요. 게이트웨이와 워커의 추적은 계속 전역 설정을 따릅니다. 변수를 제거하면 다음 시작 시 엔진 자동 추적이 복원됩니다.

관리형 엔진은 인스턴스 전용 자격 증명으로 워커의 로컬 트레이스 프록시에 인증합니다. 내장 Tempo를 사용할 때는 내장 게이트웨이와 Helm Ingress가 `POST /v2/traces/otlp` 요청을 전용 `trace-ingest` 프로세스로 전달합니다. 이 프로세스는 데이터베이스에서 워커 자격 증명과 인스턴스 할당을 확인한 뒤 허용된 스팬을 Tempo로 전달합니다. Higress는 자체 스팬을 Tempo에 직접 전송합니다. Tempo 수집에는 상호 TLS가 필요하며 클라이언트 자격 증명은 플랫폼 구성 요소만 사용합니다. 외부 추론 요청을 받는 진입점은 호출자가 제공한 트레이스 컨텍스트를 상속하지 않고 새 트레이스 ID를 생성합니다.

수신기는 동시에 최대 16건의 업로드를 처리하고 데이터베이스 연결을 최대 네 개 사용합니다. 모든 업로드 슬롯이 사용 중이거나 업로드 제한 시간인 4초가 지나면 수신기와 기본 API는 모두 HTTP 503을 반환합니다. 수신기에서 공유하는 워커 자격 증명 조회에도 2초의 제한 시간이 적용됩니다. 서버 API와 별도로 수신기 내부 포트의 `GET /healthz`(기본 포트 `30082`)를 모니터링하세요. 이 경로는 수신기 프로세스의 상태를 점검합니다. Tempo까지 전달되었는지는 별도로 확인해야 합니다.

등록할 때 워커가 새 API 키를 받으면 해당 워커의 로컬 프록시를 통해 트레이스를 전송하는 모델 인스턴스를 다시 시작해 새 트레이스 자격 증명을 받으세요. 동일한 API 키로 워커만 재시작하면 기존 트레이스 자격 증명이 계속 유효합니다.

외부 수신기의 인증과 네트워크 격리는 운영자가 관리해야 합니다. 인증 없이 접근 가능한 수신기로는 테넌트를 분리할 수 없으므로 워크로드 컨테이너가 공유 수신기에 직접 쓰지 못하도록 하세요. 플랫폼 자격 증명과 워커 데이터 디렉터리도 워크로드 컨테이너에서 접근할 수 없도록 설정하세요. 호스트 특권을 사용하는 컨테이너에는 신뢰할 수 있는 별도의 워커가 필요합니다. 배포 시 트레이스의 직접 전송 대상을 외부 수신기로 지정하거나 추적을 끄면 내장 Tempo가 중지됩니다.

플랫폼 관리자는 **설정 > 관측 가능성**에서 **실험적 기능**인 트레이스 내보내기와 로그 내보내기를 각각 활성화할 수 있습니다. 먼저 필요한 신호의 수집을 활성화하세요. Docker에서는 `TOKENFLASH_MANAGED_TRACE_EXPORT=true` 또는 `TOKENFLASH_MANAGED_LOG_EXPORT=true`를 설정한 뒤 서버 컨테이너를 다시 만드세요. Helm에서는 `tracing.managedExport` 또는 `logging.managedExport`를 활성화하고 서버 릴리스를 업그레이드하세요. 관리형 추적은 내장 Tempo를 유지하면서 외부 수신기에 사본을 전송합니다. 해당 신호의 직접 전송 대상은 비워 두세요. 로그를 수집하려면 로그 소스에 대한 접근 권한이 있어야 합니다.

별도의 Docker 워커에서 로그를 수집하려면 해당 워커에도 `TOKENFLASH_MANAGED_LOG_EXPORT=true`를 설정하세요. 워커가 연결하는 서버 URL은 검증 가능한 인증서를 사용하는 HTTPS 주소여야 합니다. 외부 수집기의 자격 증명은 서버에만 두세요. 워커 전용 Helm 릴리스는 자체 로그 전송 대상을 유지합니다.

OTLP/gRPC 트레이스 주소(`host:port`)와 OTLP/HTTP 로그의 전체 URL은 각각 설정합니다. `Authorization`을 저장하려면 트레이스에 TLS, 로그에 HTTPS를 사용하고 [설정 암호화 키(자동 생성 또는 `TOKENFLASH_SYSTEM_SETTINGS_KEY`로 지정)](../environment-variables.md#authentication-security)를 준비해야 합니다. 선택 사항인 테스트를 실행하면 설정을 저장하지 않고 서버에서 샘플 한 건을 보냅니다. 성공은 수집기가 샘플을 수락했다는 의미입니다. 저장한 설정은 몇 초 안에 서버에 반영됩니다. 내보내기 대상은 전체 조직입니다. 과부하나 수신기 장애로 데이터가 누락될 수 있으므로 수신기에서 실제 전달 결과를 확인하세요.

### Docker 설정 { #configure-docker }

1. 로그를 내보내려면 서버와 로그를 내보낼 각 독립 워커에 `TOKENFLASH_LOG_OTLP_ENDPOINT=http://<collector-host>:4318/v1/logs`를 지정하세요. `/var/run/docker.sock:/var/run/docker.sock`을 마운트하고 `docker logs`를 지원하는 로깅 드라이버를 사용하세요.
2. 외부 수신기로 트레이스를 보내려면 서버와 각 독립 워커에 `TOKENFLASH_TRACE_OTLP_ENDPOINT=<collector-host>:4317`를 지정하세요. 원격 워커에서 내장 Tempo를 사용하려면 [기존 Docker 워커에서 추적 활성화](../upgrade/cluster.md#enable-tracing-on-existing-docker-workers)를 참고하세요.
3. `<collector-host>`를 해당 컨테이너에서 접근할 수 있는 이름이나 주소로 바꾸세요. `docker run -e` 또는 Compose 파일의 `environment` 항목으로 환경 변수를 전달하고 컨테이너를 다시 만드세요.

Docker에서는 TokenFlash 컨테이너 안에서 Tempo와 Alloy가 실행됩니다. Tempo는 WAL과 블록을 `<data_dir>/tempo` 아래에 저장하며 기본적으로 쿼리와 OTLP 수집 모두 루프백 주소(`127.0.0.1`)에서 수신합니다. 별도의 Docker 워커는 `4317` 포트를 노출하지 않고 워커 및 엔진의 스팬을 인증이 적용된 서버의 트레이스 수집 API로 자동 전달합니다. 트레이스 파일의 수명은 서버 데이터 볼륨의 수명을 따릅니다. 블록 보관 기간을 변경하려면 서버에 `TOKENFLASH_BUILTIN_TEMPO_RETENTION`을 설정하고 컨테이너를 다시 만드세요.

하나의 TokenFlash 환경에서 여러 Docker 서버 복제본에 부하를 분산한다면 모든 복제본의 `TOKENFLASH_TRACE_OTLP_ENDPOINT`와 `TOKENFLASH_TRACE_QUERY_URL`이 동일한 외부 Tempo 인스턴스 또는 테넌트를 사용하도록 구성하세요. 복제본마다 로컬 Tempo를 따로 사용하면 조회한 트레이스 목록이 서로 다르거나 목록에 표시된 트레이스의 상세 내용을 가져오지 못할 수 있습니다.

`TOKENFLASH_BUILTIN_TEMPO_OTLP_LISTEN_ADDRESS`를 변경해도 상호 TLS는 비활성화되지 않습니다. 워커는 Tempo 클라이언트 인증서를 받지 않고 서버 API를 사용합니다. Tempo 설정을 준비할 수 없으면 오류가 발생해 컨테이너가 시작되지 않습니다.

### Helm 설정 { #configure-helm }

1. 각 TokenFlash 릴리스의 Helm 설정값에 엔드포인트를 지정하세요. `logging.endpoint`는 로그 내보내기를 활성화하고 `tracing.endpoint`는 외부 트레이스 수신기를 지정합니다. 워커 전용 릴리스에서는 `tracing.endpoint`에 서버 수신기를 지정할 수 있습니다.

   ```yaml
   logging:
     endpoint: "http://<collector-host>:4318/v1/logs"
   tracing:
     endpoint: "<collector-host>:4317"
   ```

2. `<collector-host>`를 수신기 주소로 바꾸고 Helm 릴리스를 업그레이드하세요. 다른 네임스페이스에 있는 수집기는 네임스페이스를 포함한 Service DNS 이름을 사용하세요.

내장 Higress 게이트웨이는 기본적으로 JSON 형식의 접근 로그를 기록합니다. 형식을 변경하려면 Helm 설정값에서 `higress-core.meshConfig.accessLogEncoding` 및 `higress-core.meshConfig.accessLogFormat`을 지정하세요.

Tempo와 Alloy 이미지는 `global.hub` 설정을 사용합니다. 기본값은 `docker.io`입니다. 사설 미러를 사용하는 경우 `tokenflash/mirrored-tempo` 및 `tokenflash/mirrored-alloy` 리포지토리 경로를 유지하세요.

이 차트는 서버 Pod와 별도로 Tempo를 실행하며 기본적으로 `emptyDir` 볼륨을 `/var/tempo`에 마운트합니다. Tempo Pod를 교체하면 볼륨에 저장된 트레이스가 사라집니다. 교체 후에도 트레이스를 보관하려면 `tracing.tempo.existingClaim`에 릴리스와 같은 네임스페이스의 기존 PVC를 지정하세요. UID 또는 그룹 ID가 `10001`인 프로세스가 볼륨에 쓸 수 있어야 합니다. 블록 보존 기간을 변경하려면 `tracing.tempo.retention`을 설정하고 릴리스를 업그레이드하세요. 값이 비어 있거나 유효하지 않으면 `168h`이 적용됩니다.

같은 릴리스의 워커는 기본적으로 내부 서버 서비스의 전용 포트를 사용합니다. Ingress URL을 사용하는 원격 워커는 해당 호스트의 `POST /v2/traces/otlp`로 데이터를 전송합니다. Ingress는 이 경로를 같은 수신 프로세스에 연결합니다. 이 프로세스는 워커의 인증 정보와 인증 정책을 확인한 후 업로드 처리 슬롯을 할당합니다. 수신 포트(기본값 `30082`)는 내부망에서만 접근할 수 있도록 설정하세요. API 포트에 직접 연결하는 클라이언트의 요청은 계속 메인 프로세스가 처리합니다. 서버와 내장 Higress는 상호 TLS 인증을 거쳐 Tempo에 데이터를 씁니다. 추론 컨테이너에는 Tempo 클라이언트 인증 정보를 전달하지 않습니다.

GitOps로 배포하는 경우 서버 릴리스의 네임스페이스에 Secret을 만들고 그 이름을 `tracing.tempo.queryTLSSecretName`에 지정하세요. Secret에 `ca.crt`, `server.crt`, `server.key`, `client.crt`, `client.key`를 포함하세요. 서버 인증서의 유효한 호스트 이름에 `<release>-tempo.<namespace>.svc.<cluster-domain>`이 포함되어야 합니다. 서버 및 클라이언트 인증서를 갱신할 때는 동일한 CA를 사용하세요. 새 Secret을 만들고 Helm 설정에서 이름을 변경하면 Tempo와 서버 Pod가 순차적으로 교체되어 갱신된 인증서가 적용됩니다. `tls.crt`와 `tls.key`에도 각각 `client.crt`와 `client.key`에 사용한 클라이언트 인증서와 키를 넣으세요. Higress는 SDS를 통해 이를 가져옵니다. 업그레이드한 후에는 기존 모델 인스턴스를 다시 시작해 트레이스 전송에 필요한 인증 정보를 적용하세요.

트레이스 전송 엔드포인트를 변경한 후 실행 중인 모델 인스턴스를 다시 시작하거나 재배포하세요.

### 내보내는 로그의 민감 정보 마스킹 { #redact-exported-logs }

Alloy는 로그를 내보내기 전에 로그 본문, 예외 스택 트레이스, `path`에서 패턴과 일치하는 부분을 `***`로 바꿀 수 있습니다. 빈 문자열이 아닌 RE2 정규 표현식을 목록으로 지정하세요. 빈 목록을 지정하면 마스킹을 사용하지 않습니다. 요청 ID, 트레이스 ID, 스팬 ID는 그대로 유지되어 관련 기록을 연결할 수 있습니다.

Docker에서는 로그를 내보내는 각 컨테이너에 `TOKENFLASH_LOG_REDACT_PATTERNS`를 JSON 문자열 배열로 전달하세요. 다음 예에서는 이메일 주소와 중국 본토의 휴대전화 번호를 마스킹합니다.

```bash
TOKENFLASH_LOG_REDACT_PATTERNS='["(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+[.][A-Z]{2,}","\\b1[3-9][0-9]{9}\\b"]'
```

Helm에서는 로그를 내보내는 각 릴리스에 동일한 규칙을 YAML 목록으로 설정하세요.

```yaml
logging:
  redactPatterns:
    - '(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+[.][A-Z]{2,}'
    - '\b1[3-9][0-9]{9}\b'
```

규칙을 적용하려면 Docker 컨테이너를 다시 만들거나 Helm 릴리스를 업그레이드하세요. 로그 백엔드에서 `request_id`로 내보낸 레코드를 확인하세요. 이 규칙은 TokenFlash가 관리하는 Alloy가 이후에 내보내는 로그에 적용됩니다. 원본은 `docker logs`, `kubectl logs` 또는 런타임 로그 파일에서 확인할 수 있습니다. 이미 내보낸 레코드와 트레이스에는 적용되지 않습니다.

Docker에서 로그를 내보낼 때 `TOKENFLASH_LOG_REDACT_PATTERNS`의 형식이 잘못되면 TokenFlash 서비스가 실행되기 전에 사전 점검이 중단되어 컨테이너가 시작되지 않습니다. 빈 문자열이 없는 유효한 JSON 문자열 배열을 지정하세요. 컨테이너 로그에 `Failed to pre-check the configuration: TOKENFLASH_LOG_REDACT_PATTERNS must be a JSON array of strings` 메시지가 표시되거나 `TOKENFLASH_LOG_REDACT_PATTERNS[<index>] must be a non-empty RE2 expression` 형식으로 문제가 있는 항목이 표시됩니다. JSON이나 해당 항목을 수정한 후 컨테이너를 다시 만드세요. 사전 점검에서는 RE2 표현식의 컴파일 여부까지 확인하지 않습니다. Alloy에서 컴파일할 수 없는 표현식을 사용하면 TokenFlash가 요청을 계속 처리하더라도 로그 내보내기가 중단될 수 있습니다.

### 요청 조회 { #look-up-a-request }

1. 실행 중인 대화 모델에 요청을 보내고 응답 헤더를 저장하세요. `<tokenflash-host>`, `<api-key>`, `<model-name>`을 실제 배포에 맞게 바꾸세요. 추론 권한에 대해서는 [API 키 관리](api-key-management.md)를 참고하세요.

   ```bash
   curl --silent --show-error --no-buffer \
     --dump-header response-headers.txt \
     'http://<tokenflash-host>/v1/chat/completions' \
     --header 'Authorization: Bearer <api-key>' \
     --header 'Content-Type: application/json' \
     --data '{"model":"<model-name>","messages":[{"role":"user","content":"Reply with one word."}],"max_tokens":8,"stream":true}'

   grep -i '^X-TokenFlash-Request-Id:' response-headers.txt
   ```

2. 로그 백엔드에서 요청 전후로 시간 범위를 지정하고 `request_id` 로그 속성으로 필터링하세요. OTLP 리소스 속성 `service.name`으로 `higress`, `tokenflash.server`, `tokenflash.engine` 등의 출처를 선택합니다. 레코드에 `worker_id`, `model_instance_id`, `role`이 있으면 검색 범위를 더 좁힐 수 있습니다.
3. 로그 레코드에 OTLP 트레이스 ID가 있으면 해당 ID로 트레이스 백엔드에서 트레이스를 조회하세요. 트레이싱이 활성화되어 있으면 로그를 내보내지 않는 경우에도 스팬 속성 `tokenflash.request_id`에서 플랫폼 요청 ID를 검색할 수 있습니다.

### Loki와 Grafana 사용 예 { #example-with-loki-and-grafana }

1. Loki에서 [OTLP 수집과 구조화된 메타데이터를 사용하도록 설정](https://grafana.com/docs/loki/latest/send-data/otel/)한 경우 `TOKENFLASH_LOG_OTLP_ENDPOINT` 또는 `logging.endpoint`에 `http://<loki-host>:3100/otlp/v1/logs`와 같은 전체 수집 URL을 지정하세요. 트레이스의 경우 `TOKENFLASH_TRACE_OTLP_ENDPOINT` 또는 `tracing.endpoint`에 스팬을 생성하는 구성 요소가 접근할 수 있는 Tempo OTLP/gRPC 주소를 지정합니다. Grafana 데이터 소스에는 Loki와 Tempo의 HTTP 쿼리 URL을 설정하세요.
2. Grafana의 `Explore`에서 Loki를 선택하고 요청이 발생한 시간 범위를 지정합니다. `<request-id>`를 `X-TokenFlash-Request-Id` 응답 헤더의 값으로 바꾸세요. Loki의 기본 OTLP 매핑에서는 `service.name`이 `service_name` 스트림 레이블로 변환되고 `request_id`는 구조화된 메타데이터로 저장됩니다.

   ```logql
   {service_name=~"higress|tokenflash[.](server|worker|engine)"} | request_id="<request-id>"
   ```

   레코드에 해당 필드가 있으면 `| worker_id="<worker-id>"` 또는 `| model_instance_id="<instance-id>"`를 추가해 결과를 좁힐 수 있습니다.
3. 결과에 `trace_id`가 있으면 해당 값을 Tempo 데이터 소스의 `TraceQL` 쿼리 필드에 붙여 넣으세요. 로그에서 바로 트레이스를 열려면 Loki [파생 필드](https://grafana.com/docs/grafana/latest/datasources/loki/configure/#derived-fields)의 유형을 `Label`로 설정하고 일치 조건을 `^trace_id$`로 지정하세요. Tempo 데이터 소스의 내부 링크를 선택하고 쿼리에 `${__value.raw}`를 입력합니다.

보존 기간과 접근 권한은 외부 플랫폼에서 관리하세요. 테넌트 사용자가 데이터를 조회할 수 있다면 해당 플랫폼에서 테넌트 간 데이터가 격리되도록 설정해야 합니다.

!!! tip "PD 분리 환경의 엔진 로그 찾기"

    SGLang Mooncake에서는 `request_id`로 두 엔진의 로그를 찾고 `pd_attempt_id`로 각 배정 시도를 구분하세요. vLLM NIXL에서는 `request_id`로 요청을 처음 받은 로그를 찾고 그 로그의 `pd_coordinator_id`로 두 엔진의 로그를 검색하세요. 첫 로그에 해당 필드가 없으면 요청 시각과 인스턴스로 프리필 로그를 좁힌 후 일치하는 레코드를 확인해 `pd_coordinator_id`를 복사하세요.

### 시스템 상태 확인 및 내보낸 로그 조회 { #system-health-and-exported-log-queries }

플랫폼 관리자는 TokenFlash REST API, 내장 [어시스턴트](assistant.md) 또는 [MCP 서버](../integrations/mcp-server.md)로 제어 영역의 상태를 확인하고 Loki로 내보낸 로그를 직접 조회할 수 있습니다.

- **제어 영역 상태**(`GET /v2/system/health`, `inspect_system_health` 도구)에서 데이터베이스 상태 확인 응답 시간, 이벤트 버스 구독자 큐의 포화도, 비정상 워커와 모델 인스턴스, 로그 내보내기 및 조회와 트레이싱 및 트레이스 조회 설정 여부를 확인할 수 있습니다. 로그 조회 백엔드가 없어도 사용할 수 있습니다.
- **내보낸 시스템 로그**(`GET /v2/system/logs`, `query_system_logs` 도구)에서 조건을 지정해 Loki 로그를 검색합니다. `service` 값은 `all`, `tokenflash.server`, `tokenflash.worker`, `higress`, `tokenflash.engine` 중 하나로 지정하며 최소 심각도 `severity`는 `ERROR`, `WARNING`, `INFO` 중에서 선택합니다. `request_id`, `trace_id`, `worker_id`, `model_id`, `model_instance_id`, `keyword` 조건도 사용할 수 있습니다. 조회 범위는 최대 24시간이며 기본값은 `15m`입니다. `limit`의 최댓값은 100입니다. 진단 결과에 포함된 인증 정보는 마스킹됩니다.

`/v2/system/logs` 또는 `query_system_logs`로 기존 로그를 검색하려면 로그 내보내기와 별도로 **설정 > 관측 가능성 > Loki 쿼리**에서 Loki 기본 URL을 입력하세요. 선택 사항인 `Authorization` 헤더는 HTTPS에서만 사용할 수 있으며 내보내기 인증 정보와 별개입니다. URL을 변경하면 조회 인증 정보를 새로 입력하거나 삭제하세요. 연결 테스트는 설정을 저장하지 않으며 검색 결과가 없어도 성공할 수 있습니다. 설정 화면에서는 사설 네트워크 주소를 허용하지만 루프백 및 메타데이터 서비스 주소는 차단합니다.

배포 시에도 쿼리를 설정할 수 있습니다. 다음 옵션 중 하나라도 지정하면 설정 화면에서 Loki 쿼리 항목 전체가 읽기 전용으로 바뀝니다.

- `--log-query-url` / `TOKENFLASH_LOG_QUERY_URL`에 Loki HTTP(S) 기본 URL(예: `https://loki.example.com:3100`)을 지정합니다.
- `TOKENFLASH_LOG_QUERY_AUTHORIZATION`에 인증이 필요한 HTTPS Loki 엔드포인트의 `Authorization` 헤더 값을 선택적으로 지정합니다.
- `--log-query-ca-file` / `TOKENFLASH_LOG_QUERY_CA_FILE`에 HTTPS Loki 엔드포인트에 사용할 사용자 지정 CA 번들 경로를 선택적으로 지정합니다.

`TOKENFLASH_LOG_QUERY_AUTHORIZATION` 또는 `--log-query-ca-file` / `TOKENFLASH_LOG_QUERY_CA_FILE`를 사용하려면 `https://`로 시작하는 URL을 `TOKENFLASH_LOG_QUERY_URL`에 설정해야 합니다.

설정은 CLI 플래그, 환경 변수, YAML 순으로 우선 적용됩니다. 상위 설정으로 Loki의 스킴, 호스트 또는 포트를 변경할 때는 하위 설정에서 상속된 인증 헤더와 CA 파일을 같은 설정 위치에서 다시 지정하거나 명시적으로 비워야 합니다. 그렇지 않으면 서버가 시작되지 않습니다. 인증이 필요한 대상으로 변경할 때는 URL과 인증 정보를 환경 변수에 함께 설정하세요.

## 이전 Compose 구성에서 마이그레이션 { #migration-from-older-compose-setups }

이전에 Docker Compose로 TokenFlash와 함께 Prometheus와 Grafana를 실행했다면 다음 방법 중 하나를 선택하세요.

- **외부 관측 시스템 유지(연속성이 중요할 때 권장)**
  기존 Prometheus와 Grafana 컨테이너를 계속 실행하세요. Prometheus 수집 대상을 새 TokenFlash 메트릭 엔드포인트로 변경하고 `TOKENFLASH_GRAFANA_URL`에 기존 Grafana 주소를 지정합니다.

- **내장 관측 시스템으로 전환**
  기존 Prometheus와 Grafana 컨테이너를 중지한 후 최신 `docker-compose.server.yaml`(TokenFlash만 포함)을 사용하세요. 이후 내장 Grafana와 Prometheus가 동작합니다. 기존 Prometheus의 과거 메트릭은 자동으로 이전되지 않습니다. 과거 데이터를 조회하려면 기존 시스템을 읽기 전용으로 보관하세요.

## 메트릭 매핑 사용자 지정 { #customizing-metrics-mapping }

TokenFlash 설정 API로 서비스 재시작 없이 런타임 엔진의 메트릭을 TokenFlash 메트릭에 매핑하는 방식을 변경할 수 있습니다. 서버가 설정을 중앙에서 관리하며 HTTP API로 조회하거나 수정할 수 있습니다.

### API 엔드포인트 { #api-endpoints }

- **현재 메트릭 설정 조회**

  - GET `http://<tokenflash_server_host>:<tokenflash_server_port>/v2/metrics/config`
  - 현재 메트릭 매핑 설정을 JSON 형식으로 반환합니다.

- **메트릭 설정 변경**

  - POST `http://<tokenflash_server_host>:<tokenflash_server_port>/v2/metrics/config`
  - 요청 본문에 JSON 형식으로 새 메트릭 매핑 설정을 전달합니다. 변경 사항은 모든 워커에 즉시 적용됩니다.

- **기본 메트릭 설정 조회**
  - GET `http://<tokenflash_server_host>:<tokenflash_server_port>/v2/metrics/default-config`
  - 참조하거나 설정을 초기화할 때 사용할 수 있도록 기본 메트릭 매핑 설정을 JSON 형식으로 반환합니다.

### 사용 예 { #example-usage }

**현재 설정 조회**

```bash
curl http://<tokenflash_server_host>:<tokenflash_server_port>/v2/metrics/config
```

**설정 변경**

```bash
curl -X POST http://<tokenflash_server_host>:<tokenflash_server_port>/v2/metrics/config \
     -H "Content-Type: application/json" \
     -d @custom_metrics_config.json
```

_(`custom_metrics_config.json`은 새 설정 파일입니다.)_

**기본 설정 조회**

```bash
curl http://<tokenflash_server_host>:<tokenflash_server_port>/v2/metrics/default-config
```

> **참고** 설정은 유효한 JSON 형식으로 전달하세요.

## TokenFlash에서 제공하는 메트릭 { #metrics-exposed-by-tokenflash }

Prometheus는 TokenFlash에서 제공하는 다음 메트릭을 수집할 수 있습니다. 각 메트릭에는 클러스터, 워커, 모델, 인스턴스를 식별하는 계층별 레이블이 포함됩니다.

### LLM 서빙 런타임 메트릭 { #llm-serving-runtime-metrics }

| 메트릭 이름 | 유형 | 설명 |
| -------------------------------------- | --------- | --------------------------------------------------------------------------- |
| tokenflash:num_requests_running | Gauge | 현재 처리 중인 요청 수 |
| tokenflash:num_requests_waiting | Gauge | 큐에서 대기 중인 요청 수 |
| tokenflash:num_requests_swapped | Gauge | CPU 메모리로 스왑 아웃된 요청 수 |
| tokenflash:prefix_cache_hit_rate | Gauge | 접두사 캐시 적중률 |
| tokenflash:kv_cache_usage_ratio | Gauge | KV 캐시 사용률. 1.0이면 전체 용량을 사용 중입니다. |
| tokenflash:prefix_cache_queries | Counter | 접두사 캐시를 조회한 누적 토큰 수 |
| tokenflash:prefix_cache_hits | Counter | 접두사 캐시에 적중한 누적 토큰 수 |
| tokenflash:prompt_tokens | Counter | 프리필 단계에서 처리한 누적 토큰 수 |
| tokenflash:generation_tokens | Counter | 생성한 누적 토큰 수 |
| tokenflash:request_prompt_tokens | Histogram | 요청당 프리필 단계에서 처리한 토큰 수 |
| tokenflash:request_generation_tokens | Histogram | 요청당 생성한 토큰 수 |
| tokenflash:time_to_first_token_seconds | Histogram | 첫 토큰을 생성하기까지 걸린 시간 |
| tokenflash:inter_token_latency_seconds | Histogram | 이전 토큰을 생성한 후 다음 토큰을 생성하기까지 걸린 시간 |
| tokenflash:time_per_output_token_seconds | Histogram | 출력 토큰 하나당 생성 시간 |
| tokenflash:e2e_request_latency_seconds | Histogram | 요청의 전체 처리 지연 시간 |
| tokenflash:request_success | Counter | 성공한 누적 요청 수 |
| tokenflash:request_preemptions | Counter | 엔진에서 발생한 누적 선점 횟수 |

이 메트릭은 metrics_config.yaml의 정의에 따라 vLLM, SGLang, MindIE 등 각 런타임 엔진의 메트릭에서 매핑됩니다.

### 워커 메트릭 { #worker-metrics }

| 메트릭 이름 | 유형 | 설명 |
| ------------------------------------------------ | ----- | ------------------------------------------------ |
| tokenflash:worker_status | Gauge | 워커 상태(state 레이블 포함) |
| tokenflash:worker_node_os | 설명 | 워커 노드 운영체제 정보 |
| tokenflash:worker_node_kernel | 설명 | 워커 노드 커널 정보 |
| tokenflash:worker_node_uptime_seconds | Gauge | 워커 노드 가동 시간(초) |
| tokenflash:worker_node_cpu_cores | Gauge | 워커 노드의 전체 CPU 코어 수 |
| tokenflash:worker_node_cpu_utilization_rate | Gauge | 워커 노드 CPU 사용률 |
| tokenflash:worker_node_memory_total_bytes | Gauge | 워커 노드의 전체 메모리 용량(바이트) |
| tokenflash:worker_node_memory_used_bytes | Gauge | 워커 노드의 메모리 사용량(바이트) |
| tokenflash:worker_node_memory_utilization_rate | Gauge | 워커 노드 메모리 사용률 |
| tokenflash:worker_node_gpu | 설명 | 워커 노드 GPU 정보 |
| tokenflash:worker_node_gpu_cores | Gauge | 워커 노드의 전체 GPU 코어 수 |
| tokenflash:worker_node_gpu_utilization_rate | Gauge | 워커 노드 GPU 사용률 |
| tokenflash:worker_node_gpu_temperature_celsius | Gauge | GPU 온도(°C) |
| tokenflash:worker_node_gpu_power_limit_watts | Gauge | GPU 전력 제한값(W) |
| tokenflash:worker_node_gpu_power_used_watts | Gauge | GPU 소비 전력(W) |
| tokenflash:worker_node_gram_total_bytes | Gauge | 전체 GPU 메모리 용량(바이트) |
| tokenflash:worker_node_gram_allocated_bytes | Gauge | 할당된 GPU 메모리 용량(바이트) |
| tokenflash:worker_node_gram_used_bytes | Gauge | 실제 GPU 메모리 사용량(바이트) |
| tokenflash:worker_node_gram_utilization_rate | Gauge | GPU 메모리 사용률 |
| tokenflash:worker_node_filesystem_total_bytes | Gauge | 파일 시스템 전체 용량(바이트) |
| tokenflash:worker_node_filesystem_used_bytes | Gauge | 파일 시스템 사용량(바이트) |
| tokenflash:worker_node_filesystem_utilization_rate | Gauge | 파일 시스템 사용률 |

### 서버 메트릭 { #server-metrics }

| 메트릭 이름 | 유형 | 설명 |
| ------------------------------------------- | ----- | ------------------------------------------------------------- |
| tokenflash:cluster | 설명 | 클러스터 정보(ID, 이름, 공급자) |
| tokenflash:cluster_status | Gauge | 클러스터 상태(state 레이블 포함) |
| tokenflash:model | 설명 | 모델 정보(ID, 이름, 런타임, 소스, 카테고리) |
| tokenflash:model_desired_instances | Gauge | 모든 역할의 목표 인스턴스 수 합계. 중지 시 0입니다. |
| tokenflash:model_running_instances | Gauge | 라우터와 기존 요청을 마무리하는 드레이닝 상태의 인스턴스를 포함한 실행 중인 인스턴스 수 |
| tokenflash:model_unready_instances | Gauge | 역할별로 준비 완료 인스턴스 수가 목표에 미달하는 경우 각 부족분을 합한 값 |
| tokenflash:model_instance_status | Gauge | 각 모델 인스턴스의 상태(state 레이블 포함) |
| tokenflash:model_instance_restart_count | Gauge | 모델 인스턴스 재시작 횟수 |
| tokenflash:model_instance_latest_restart_time | Gauge | 모델 인스턴스의 최근 재시작 시각(Unix 타임스탬프, 초) |
| tokenflash:server_gc_full_duration_seconds | Histogram | 전체 가비지 컬렉션(2세대 GC)에 걸린 시간(초) |

대규모 클러스터에서는 전체 GC가 자주 발생하면 API 요청이 지연될 수 있습니다. 서버 메트릭을 활성화한 뒤 `100 * rate(tokenflash:server_gc_full_duration_seconds_sum[15m])`로 서버별 전체 GC 소요 시간의 비율(%)을 추정하세요. 이 값을 요청 지연 시간 및 프로세스의 상주 메모리 사용량(RSS)과 비교합니다.

서버는 기본적으로 Python의 GC 임곗값을 사용합니다. 전체 GC 빈도를 낮췄을 때의 영향을 확인하려면 서버에서 [`TOKENFLASH_SERVER_GC_THRESHOLD2=500`](../environment-variables.md#server-garbage-collection)을 설정한 후 다시 시작하세요. `threshold2`의 마지막 숫자 `2`는 Python에서 가장 오래된 세대를 가리킵니다. Python은 마지막 전체 GC 이후 1세대 GC가 몇 번 실행되었는지와 [기타 GC 조건](https://docs.python.org/3.11/library/gc.html#gc.set_threshold)을 함께 확인합니다. 워커의 임곗값은 유지됩니다. 임곗값이 높으면 도달할 수 없는 객체가 더 오래 남아 메모리 사용량이 늘 수 있습니다. 개별 GC의 소요 시간에는 상한이 적용되지 않습니다. 원래 설정으로 되돌리려면 환경 변수를 삭제한 후 서버를 다시 시작하세요.

### 이벤트 버스 메트릭 { #event-bus-metrics }

| 메트릭 이름 | 유형 | 설명 |
| ----------------------------------- | ------- | ---------------------------------------------------------------------------------------------------------------- |
| tokenflash:bus_subscribers | Gauge | `topic` 및 `source` 조합별 활성 구독자 수. 열려 있는 감시 스트림마다 구독자가 하나씩 생성되며 여러 구독자가 `source=streaming` 값을 공유할 수 있습니다. |
| tokenflash:bus_queue_depth | Gauge | `topic` 및 `source` 값이 같은 구독자들의 큐 중 대기 항목 수의 최댓값 |
| tokenflash:bus_queue_capacity | Gauge | 구독자별 큐의 최대 용량(아래 환경 변수 참조) |
| tokenflash:bus_queue_full | Gauge | `topic` 및 `source` 값이 같은 구독자 중 하나라도 큐가 가득 차면 1 |
| tokenflash:bus_queue_saturation_ratio | Gauge | `[0, 1]` 범위에 있는 `qsize / maxsize`의 최댓값. 이 값이 지속적으로 0.8을 초과하면 소비자의 처리 속도가 느리다는 의미입니다. |
| tokenflash:bus_subscriber_latest_keys | Gauge | 병합된 UPDATED 이벤트의 전달을 기다리는 ID 수의 최댓값(`latest_by_key` 크기) |
| tokenflash:bus_events_total | Counter | `topic` 및 `source` 값이 같은 구독자들의 누적 이벤트 수 합계. 추가 레이블은 `kind`, `event_type`입니다. |

> **참고** 메트릭별로 클러스터, 워커, 모델, 인스턴스, 사용자 등 관련 식별자가 레이블로 포함되어 세부 모니터링과 필터링에 사용할 수 있습니다.

## 고속 네트워크(InfiniBand / RoCE) 링크 상태 { #high-speed-network-infiniband-roce-link-health }

Linux의 TokenFlash 워커는 내장 `MetricExporter`의 `10151` 포트를 통해 어댑터 및 포트별로 InfiniBand와 RoCE 링크 상태를 수집합니다. 내장 Prometheus와 외부 Prometheus 수집기는 `tunnel` 프록시 모드의 워커에서도 외부 `node_exporter` 없이 이 메트릭을 자동으로 수집합니다.

### RDMA 링크 상태 메트릭 { #rdma-link-health-metrics }

#### 포트 메타데이터 및 동작 상태 { #port-metadata-and-operational-state }

| 메트릭 이름 | 유형 | 설명 |
| --- | --- | --- |
| `tokenflash:worker_rdma_port_info` | Gauge (`1.0`) | 물리 RDMA 포트별 메타데이터 시계열입니다. 고정 레이블(`worker_id`, `worker_uuid`, `owner_principal_id`, `adapter`, `port`, `link_layer`)과 변경 가능한 메타데이터 레이블(`netdev`, `pci_bdf`, `rate_gbps`, `worker_name`)이 포함됩니다. |
| `tokenflash:worker_rdma_port_state` | Gauge | 각 물리 RDMA 포트의 동작 상태 코드는 `0=UNKNOWN`, `1=DOWN`, `2=INIT`, `3=ARMED`, `4=ACTIVE`, `5=ACTIVE_DEFER`입니다. 고정 레이블(`worker_id`, `worker_uuid`, `owner_principal_id`, `adapter`, `port`, `link_layer`)만 식별 키로 사용합니다. |

RDMA 누적 카운터와 `tokenflash:worker_rdma_port_state`에는 포트를 식별하는 여섯 가지 고정 레이블(`worker_id`, `worker_uuid`, `owner_principal_id`, `adapter`, `port`, `link_layer`)만 포함됩니다. 변경 가능한 필드(`netdev`, `pci_bdf`, `rate_gbps`, `worker_name`)는 `tokenflash:worker_rdma_port_info`에만 있습니다. 카운터 시계열에서 가변 속성을 분리하면 네트워크 인터페이스나 워커의 이름이 바뀌거나 링크 속도를 재협상하더라도 누적 `_total` 시계열이 분리되지 않습니다.

#### 링크 상태 및 처리량 누적 카운터 { #cumulative-link-health-and-throughput-counters }

아래 카운터는 모두 `(worker_id, worker_uuid, owner_principal_id, adapter, port, link_layer)`만 식별 키로 사용합니다.

| 메트릭 이름 | 유형 | 단위 | 설명 |
| --- | --- | --- | --- |
| `tokenflash:worker_rdma_link_down_total` | Counter | `events` | RDMA 포트에서 링크가 다운 상태로 전환된 누적 횟수 |
| `tokenflash:worker_rdma_pcs_symbol_errors_total` | Counter | `errors` | RDMA 포트에서 누적된 PCS 심벌 오류 수 |
| `tokenflash:worker_rdma_fec_corrected_bits_total` | Counter | `bits` | RDMA 포트에서 FEC로 교정한 누적 비트 수 |
| `tokenflash:worker_rdma_fec_corrected_blocks_total` | Counter | `blocks` | RDMA 포트에서 FEC로 교정한 누적 블록 수 |
| `tokenflash:worker_rdma_fec_uncorrectable_blocks_total` | Counter | `blocks` | RDMA 포트에서 FEC로 교정할 수 없었던 누적 블록 수 |
| `tokenflash:worker_rdma_port_rcv_errors_total` | Counter | `errors` | RDMA 포트의 누적 수신 오류 수 |
| `tokenflash:worker_rdma_port_xmit_discards_total` | Counter | `packets` | RDMA 포트에서 폐기한 누적 송신 패킷 수 |
| `tokenflash:worker_rdma_excessive_buffer_overrun_errors_total` | Counter | `errors` | RDMA 포트에서 허용 한도를 초과한 버퍼 오버런 오류의 누적 횟수 |
| `tokenflash:worker_rdma_np_cnp_sent_total` | Counter | `packets` | RoCE 알림 지점에서 전송한 누적 CNP 수 |
| `tokenflash:worker_rdma_rp_cnp_handled_total` | Counter | `packets` | RoCE 반응 지점에서 처리한 누적 CNP 수 |
| `tokenflash:worker_rdma_out_of_buffer_total` | Counter | `packets` | RDMA 포트에서 버퍼가 부족했던 누적 횟수 |
| `tokenflash:worker_rdma_rx_bytes_total` | Counter | `bytes`(전송률 쿼리에서는 `bytes_per_second`) | RDMA 포트에서 수신한 누적 바이트 수 |
| `tokenflash:worker_rdma_tx_bytes_total` | Counter | `bytes`(전송률 쿼리에서는 `bytes_per_second`) | RDMA 포트에서 전송한 누적 바이트 수 |

카운터를 수집할 때는 다음 규칙을 적용합니다.

- **64비트 카운터 우선 사용** TokenFlash는 제조사에서 제공하는 64비트 `hw_counters/`, 확장 카운터(`counters_ext/`), netdev 카운터, Linux Generic Netlink의 `ethtool` 통계를 우선 사용합니다. 비트 폭이 좁은 InfiniBand PMA `counters/`에는 8비트 `link_downed` 및 16비트 `symbol_error` 등이 있으며 각각 `255`와 `65535`에서 포화됩니다.
- **FEC 시계열 분리** `tokenflash:worker_rdma_fec_corrected_bits_total`, `tokenflash:worker_rdma_fec_corrected_blocks_total`, `tokenflash:worker_rdma_fec_uncorrectable_blocks_total`를 각각 별도의 메트릭으로 관리합니다. 교정한 비트 수를 교정한 블록 수에 더하지 않습니다.
- **바이트 단위 변환** InfiniBand 및 RoCE의 `port_rcv_data`와 `port_xmit_data` 카운터는 4바이트 워드 단위로 값을 보고하므로 4를 곱해 바이트로 변환합니다. 대신 Ethernet `netdev`의 카운터(`statistics/rx_bytes`, `statistics/tx_bytes`)를 사용하면 이미 바이트 단위이므로 그대로 내보냅니다.
- **`Unavailable`과 `0`의 차이** 드라이버, NIC 또는 커널에서 카운터를 제공하지 않거나 특수 값 `UINT64_MAX`를 반환하면 TokenFlash는 `/metrics`에서 해당 메트릭 샘플을 제외합니다. 이때 `0`을 기록하지 않으며 화면에는 `Unavailable`로 표시합니다.

### 수집 요구 사항, 컨테이너 유의 사항 및 적용 범위 { #collection-requirements-container-notes-and-scope-boundaries }

- **워커의 메트릭 자동 제공** 워커의 `MetricExporter`(`:10151`)는 모든 RDMA 포트 메트릭을 내장 및 외부 Prometheus에 직접 제공합니다. `tunnel` 정방향 프록시를 통해 수집하는 경우도 포함됩니다. `node_exporter`를 별도로 배포하거나 호스트 레이블을 워커 레이블로 바꾸는 규칙을 추가할 필요가 없습니다.
- **물리 PCIe 어댑터만 지원** TokenFlash는 `/sys/class/infiniband`를 확인하여 호스트의 물리 PCIe InfiniBand 및 RoCE 포트를 동작 상태(`DOWN`, `INIT`, `ARMED`, `ACTIVE`, `ACTIVE_DEFER`, `UNKNOWN`)와 관계없이 모두 표시합니다. 따라서 장애가 생기거나 연결과 해제가 반복되는 포트도 확인할 수 있습니다. SR-IOV 가상 기능(`device/physfn`)과 소프트웨어 기반 가상 RDMA 장치(`rxe`, `siw` 등 PCI `device` 심볼릭 링크가 없는 장치)는 제외됩니다.
- **컨테이너 환경의 워커** 호스트 네트워크(Docker의 `--network=host` 또는 Kubernetes의 `hostNetwork: true`)에서 실행되는 Linux 워커는 현재 네트워크 네임스페이스에서 `ifindex`가 일치하는지 확인합니다. 그런 다음 sysfs 카운터를 읽고 프로세스 내에서 Linux `>= 5.13`의 Generic Netlink `ethtool`(`ETHTOOL_MSG_FEC_GET`, `ETHTOOL_MSG_STATS_GET`)를 직접 조회합니다. `ethtool` CLI 실행 파일과 `CAP_NET_ADMIN` 권한은 필요하지 않습니다. 격리된 네트워크 네임스페이스나 Generic Netlink 통계에 접근할 수 없는 구형 커널에서는 지원하지 않는 카운터를 제외합니다. 화면에는 `0` 대신 `Unavailable`로 표시합니다.

!!! note "적용 범위"

    Linux 호스트 HCA 링크 상태 수집 대상에는 Linux `/sys/class/infiniband` 외부에서 관리되는 Ascend NPU 내장 펌웨어의 RoCE 포트 및 Windows와 macOS 호스트가 포함되지 않습니다.

### Prometheus 알림 규칙 { #prometheus-alerting-rules }

RDMA 링크가 반복해서 끊기거나 FEC로 교정할 수 없는 블록이 새로 발견될 때 알림을 받으려면 다음 `groups:` 규칙 파일을 Prometheus 설정에 추가하세요.

두 표현식은 모두 `tokenflash:worker_rdma_port_info`와 조인할 때 포트를 식별하는 여섯 가지 고정 레이블(`worker_id`, `worker_uuid`, `owner_principal_id`, `adapter`, `port`, `link_layer`) 전체와 `group_left(worker_name, netdev)`를 사용합니다. 레이블 6개로 구성된 전체 키를 이용하면 물리 포트마다 정확히 1대1로 대응되므로 포트나 어댑터가 여러 개인 워커에서도 Prometheus 다대다 조인 오류를 방지할 수 있습니다.

```yaml
groups:
  - name: tokenflash-rdma-link-health
    rules:
      - alert: TokenFlashWorkerRDMALinkFlapping
        expr: |
          (increase(tokenflash:worker_rdma_link_down_total[15m]) >= 2)
            * on (worker_id, worker_uuid, owner_principal_id, adapter, port, link_layer)
            group_left(worker_name, netdev)
            tokenflash:worker_rdma_port_info
        for: 0m
        labels:
          severity: warning
        annotations:
          summary: "Repeated RDMA link drops on worker {{ $labels.worker_name }} ({{ $labels.adapter }} port {{ $labels.port }})"
          description: >-
            Worker {{ $labels.worker_name }} (worker_id={{ $labels.worker_id }})
            recorded {{ $value }} link-down transitions in the last 15 minutes on
            {{ $labels.link_layer }} adapter {{ $labels.adapter }} port {{ $labels.port }}
            (netdev={{ $labels.netdev }}).

      - alert: TokenFlashWorkerRDMAUncorrectableFEC
        expr: |
          (increase(tokenflash:worker_rdma_fec_uncorrectable_blocks_total[5m]) > 0)
            * on (worker_id, worker_uuid, owner_principal_id, adapter, port, link_layer)
            group_left(worker_name, netdev)
            tokenflash:worker_rdma_port_info
        for: 2m
        labels:
          severity: critical
        annotations:
          summary: "Uncorrectable FEC blocks on worker {{ $labels.worker_name }} ({{ $labels.adapter }} port {{ $labels.port }})"
          description: >-
            Worker {{ $labels.worker_name }} (worker_id={{ $labels.worker_id }})
            observed {{ $value }} uncorrectable FEC blocks in the last 5 minutes on
            {{ $labels.link_layer }} adapter {{ $labels.adapter }} port {{ $labels.port }}
            (netdev={{ $labels.netdev }}).
```
