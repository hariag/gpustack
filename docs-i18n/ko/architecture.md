# 아키텍처 { #architecture }

다음 그림은 TokenFlash 아키텍처의 전체 구조를 보여 줍니다.

![TokenFlash v2 아키텍처](assets/platform-overview.svg)

다음 그림은 내부 구성 요소와 상호 작용을 자세히 보여 줍니다.

![TokenFlash v2 구성 요소](assets/service-components.svg)

### 서버 { #server }

TokenFlash 서버는 다음 구성 요소로 이루어집니다.

- **API 서버**는 클라이언트가 시스템과 통신할 수 있도록 RESTful 인터페이스를 제공하며 인증과 권한 확인을 처리합니다.
- **스케줄러**는 모델 인스턴스를 워커에 할당합니다.
- **컨트롤러**는 시스템 리소스의 상태를 관리합니다. 예를 들어 모델 인스턴스를 순차적으로 배포하고 규모를 조정해 지정한 복제본 수를 유지합니다.

### 워커 { #worker }

TokenFlash 워커는 다음 구성 요소로 이루어집니다.

- **TokenFlash Runtime**은 GPU 장치를 감지하고 컨테이너 런타임과 연동하여 모델 인스턴스를 배포합니다.
- **Serving Manager**는 워커에서 실행되는 모델 인스턴스의 수명 주기를 관리합니다.
- **Metric Exporter**는 모델 인스턴스와 성능에 관한 메트릭을 내보냅니다.

### 지능형 게이트웨이 { #ai-gateway }

지능형 게이트웨이는 클라이언트의 API 요청을 받아 요청한 모델에 맞는 인스턴스로 전달합니다. TokenFlash는 API 라우팅과 부하 분산에 [Higress](https://github.com/alibaba/higress)를 사용합니다.

게이트웨이는 추론 트래픽을 처리합니다. 워커 등록, 하트비트, 모델 및 인스턴스 변경 감시, `tunnel` 모드의 WebSocket 연결 같은 제어 트래픽은 워커에서 서버로 전송됩니다. 기본 접속 주소는 서버의 *외부* URL이며, Helm으로 배포한 환경에서는 대개 게이트웨이를 가리킵니다. 이 경우 게이트웨이에 장애가 발생하면 모든 워커의 연결이 끊어질 수 있습니다. 제어 트래픽이 서버로 직접 전달되도록 [워커를 서버에 직접 연결](installation/helm.md#connecting-workers-directly-to-the-server)의 절차에 따라 설정하세요. 게이트웨이 리소스를 산정하는 방법은 [Higress 게이트웨이 용량 산정](installation/helm.md#sizing-the-higress-gateway)을 참고하세요.

### SQL 데이터베이스 { #sql-database }

TokenFlash 서버는 SQL 데이터베이스에 데이터를 저장합니다. 기본값은 내장 PostgreSQL이며 외부 데이터베이스도 사용할 수 있습니다. 호환되는 데이터베이스와 검증된 버전은 [데이터베이스 요구 사항](installation/requirements.md#database-requirements)에서 확인하세요.

### 추론 서버 { #inference-server }

추론 서버는 실제 추론 작업을 수행하는 백엔드입니다. TokenFlash는 [vLLM](https://github.com/vllm-project/vllm), [SGLang](https://github.com/sgl-project/sglang), [Ascend MindIE](https://www.hiascend.com/en/software/mindie), VoxBox를 기본으로 지원합니다. 사용자 지정 추론 백엔드도 추가할 수 있습니다.

### Ray { #ray }

[Ray](https://ray.io)는 분산 컴퓨팅 프레임워크입니다. TokenFlash는 여러 워커에서 vLLM을 분산 실행해야 할 때 Ray 클러스터를 시작합니다.
