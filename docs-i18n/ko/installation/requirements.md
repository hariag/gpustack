# 설치 요구 사항 { #installation-requirements }

이 페이지에서는 TokenFlash를 실행하는 노드의 소프트웨어 및 네트워크 요구 사항을 설명합니다.

## 운영 체제 요구 사항 { #operating-system-requirements }

TokenFlash는 **AMD64**와 **ARM64** 아키텍처에서 대부분의 최신 Linux 배포판을 지원합니다.

!!! note

    - PyPI를 통한 직접 설치는 지원하지 않습니다. 호환성을 위해 제공된 Docker 이미지를 사용하세요.
    - 노드 간 시간 차이로 상태 동기화에 문제가 생기지 않도록 NTP(Network Time Protocol) 서비스를 구성합니다.

## 데이터베이스 요구 사항 { #database-requirements }

TokenFlash 서버는 상태 정보를 SQL 데이터베이스에 저장합니다. 서버 컨테이너 이미지에는 별도 설정 없이 사용할 수 있는 PostgreSQL 데이터베이스가 포함되어 있습니다.

외부 데이터베이스를 사용하려면 `--database-url` 인수 또는 `TOKENFLASH_DATABASE_URL` 환경 변수를 지정합니다. 다음 데이터베이스와 호환됩니다.

| 데이터베이스 | 검증한 버전 | 데이터베이스 URL 형식 |
| ---------- | --------------------- | ------------------------------------------------ |
| PostgreSQL | `13.0+` | `postgresql://username:password@host:port/dbname` |
| MySQL | `8.0.36+` | `mysql://username:password@host:port/dbname` |
| openGauss | `v6.0.5`, `v7.0.0-RC3` | `postgresql://username:password@host:port/dbname` |
| OceanBase | `CE-v4.3.5` | `mysql://username:password@host:port/dbname` |

!!! note

    - openGauss는 PostgreSQL과, OceanBase는 MySQL과 호환되므로 URL 스킴은 각각 `postgresql://`와 `mysql://`를 사용합니다.
    - openGauss를 사용한다면 설치한 데이터베이스 드라이버가 해당 환경의 인증 정책을 지원하는지 확인합니다. 이전하기 전에 애플리케이션 역할로 연결을 테스트합니다. 호환되지 않으면 호환 드라이버나 다른 지원 데이터베이스를 선택하세요.

설정 예는 [외부 데이터베이스 사용](installation.md#using-an-external-database)을 참고하세요.

## 가속기 런타임 요구 사항 { #accelerator-runtime-requirements }

TokenFlash는 추론 백엔드에서 다음과 같은 범용 가속기를 지원합니다.

- [x] NVIDIA GPU
- [x] AMD GPU
- [x] Ascend NPU
- [x] Hygon DCU
- [x] T-Head PPU
- [x] MetaX GPU
- [x] MThreads GPU(실험적 지원)
- [x] Iluvatar GPU(실험적 지원)
- [x] Cambricon MLU(실험적 지원)
- [x] Intel GPU(실험적 지원)
- [x] Denglin GPU(실험적 지원)

TokenFlash를 실행하기 전에 필요한 드라이버와 툴킷을 모두 설치했는지 확인합니다.

### NVIDIA GPU { #nvidia-gpu }

#### 요구 사항 { #requirements }

- NVIDIA CUDA 12.8 이상을 지원하는 [NVIDIA GPU 드라이버](https://www.nvidia.com/en-us/drivers/)
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit)

!!! note "Kubernetes GPU 노드"

    Kubernetes 노드의 GPU를 사용하려면 위 안내에 따라 노드마다 드라이버와 툴킷을 설치하거나 [NVIDIA GPU Operator](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/overview.html)로 관리합니다. NVIDIA GPU Operator가 이미 설치되어 있다면 TokenFlash의 장치 관리 기능과 충돌하는 장치 플러그인, GPU Feature Discovery, Node Feature Discovery, MIG Manager 및 CDI 구성 요소를 확인하고 충돌하는 구성 요소를 비활성화합니다. 자세한 내용은 공급자별 사전 요구 사항을 참고하세요.

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo nvidia-smi

# If using Docker
sudo docker info 2>/dev/null | grep -q "nvidia" \
    && echo "NVIDIA Container Toolkit OK" \
    || (echo "NVIDIA Container Toolkit not configured"; exit 1)
```

#### 지원하는 추론 백엔드 { #supported-inference-backends }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] [SGLang](https://github.com/sgl-project/sglang)
- [x] VoxBox
- [x] 사용자 지정

### AMD GPU { #amd-gpu }

#### 요구 사항 { #requirements_1 }

- AMD ROCm 7.0 이상을 지원하는 [AMD GPU 드라이버](https://rocm.docs.amd.com/projects/install-on-linux/en/latest/)
- [AMD 컨테이너 런타임](https://instinct.docs.amd.com/projects/container-toolkit/en/latest/container-runtime/overview.html)

!!! note "Kubernetes GPU 노드"

    Kubernetes 노드의 GPU를 사용하려면 위 안내에 따라 각 노드에 드라이버를 설치하거나 [AMD GPU Operator](https://instinct.docs.amd.com/projects/gpu-operator/en/latest/index.html)로 관리합니다. AMD GPU Operator가 이미 설치되어 있다면 TokenFlash 장치 관리 기능과 충돌하는 장치 플러그인, 노드 레이블러, 내장 Node Feature Discovery 및 Kernel Module Management 구성 요소를 비활성화합니다. 자세한 내용은 공급자별 사전 요구 사항을 참고하세요.

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo amd-smi static

# If using Docker
sudo docker info 2>/dev/null | grep -q "amd" \
    && echo "AMD Container Toolkit OK" \
    || (echo "AMD Container Toolkit not configured"; exit 1)
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_1 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] [SGLang](https://github.com/sgl-project/sglang) (gfx9 시리즈 GPU 필요)
- [x] 사용자 지정

### Ascend NPU { #ascend-npu }

#### 요구 사항 { #requirements_2 }

- [Ascend NPU 드라이버](https://www.hiascend.com/hardware/firmware-drivers/community)
- [Ascend Docker 런타임](https://www.hiascend.com/document/detail/zh/mindcluster/730/clustersched/dlug/dlug_installation_017.html)

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo npu-smi info

# If using Docker
sudo docker info 2>/dev/null | grep -q "ascend" \
    && echo "Ascend Container Toolkit OK" \
    || (echo "Ascend Container Toolkit not configured"; exit 1)
```

#### 지원하는 장치 { #supported-devices }

- [x] Ascend NPU 910C 시리즈
- [x] Ascend NPU 910B 시리즈(910B1~910B4)
- [x] Ascend NPU 310P3

#### 지원하는 추론 백엔드 { #supported-inference-backends_2 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] [SGLang](https://github.com/sgl-project/sglang)
- [x] [MindIE](https://www.hiascend.com/document/detail/zh/mindie/21RC2/index/index.html)
- [x] 사용자 지정

### Hygon DCU { #hygon-dcu }

#### 요구 사항 { #requirements_3 }

- [Hygon DCU 드라이버](https://developer.sourcefind.cn/tool/)
- [Hygon DTK 툴킷](https://developer.sourcefind.cn/tool/)

!!! note "Kubernetes GPU 노드"

    Kubernetes 노드의 DCU를 사용하려면 위 안내에 따라 각 노드에 드라이버와 툴킷을 설치하거나 [Hygon DCU Operator](https://developer.sourcefind.cn/document/7541efc4-54b1-11f1-8265-0242ac150003)로 관리합니다. Hygon DCU Operator가 이미 설치되어 있다면 TokenFlash 장치 관리 기능과 충돌하는 장치 플러그인과 노드 레이블러를 비활성화합니다. 자세한 내용은 공급자별 사전 요구 사항을 참고하세요.

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo hy-smi
```

#### 지원하는 장치 { #supported-devices_1 }

- [x] Hygon DCU

#### 지원하는 추론 백엔드 { #supported-inference-backends_3 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] 사용자 지정

### T-Head PPU { #t-head-ppu }

#### 요구 사항 { #requirements_8 }

- T-Head PPU 드라이버
- T-Head PPU SDK

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo ppu-smi
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_8 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] [SGLang](https://github.com/sgl-project/sglang)
- [x] 사용자 지정

### MetaX GPU { #metax-gpu }

#### 요구 사항 { #requirements_4 }

- [MetaX GPU 드라이버](https://developer.metax-tech.com/softnova/download?package_kind=Driver)
- [MetaX MACA SDK](https://developer.metax-tech.com/softnova/download?package_kind=SDK)

!!! note "Kubernetes GPU 노드"

    Kubernetes 노드의 GPU를 사용하려면 위 안내에 따라 노드별로 드라이버와 SDK를 설치하거나 [MetaX GPU Operator](https://developer.metax-tech.com/api/client/document/preview/1411/k8s/00_overview.html)로 설치합니다. MetaX GPU Operator의 장치 플러그인은 비활성화할 수 없습니다. 이미 설치한 경우 노드의 드라이버와 SDK를 유지한 채 오퍼레이터를 제거한 후 노드를 TokenFlash에 추가합니다. 자세한 내용은 공급자별 사전 요구 사항을 참고하세요.

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo mx-smi
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_4 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] [SGLang](https://github.com/sgl-project/sglang)
- [x] 사용자 지정

### MThreads GPU { #mthreads-gpu }

#### 요구 사항 { #requirements_5 }

- [MThreads GPU 드라이버](https://docs.mthreads.com/)
- [MThreads Container Toolkit](https://developer.mthreads.com/sdk/download/CloudNative)

!!! note "Kubernetes GPU 노드"

    Kubernetes 노드의 GPU를 사용하려면 위 안내에 따라 노드별로 드라이버와 툴킷을 설치하거나 [MT GPU Operator](https://docs.mthreads.com/cloud-native/cloud-native-doc-online/introduction/)로 관리합니다. MT GPU Operator의 기본 `full` 모드에서는 장치 플러그인을 비활성화할 수 없습니다. 이미 설치한 경우 장치 플러그인이 없는 `core` 모드로 전환하거나 노드에 드라이버와 툴킷을 유지한 채 오퍼레이터를 제거한 후 노드를 TokenFlash에 추가합니다. 자세한 내용은 공급자별 사전 요구 사항을 참고하세요.

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo mthreads-gmi

# If using Docker
sudo docker info 2>/dev/null | grep -q "mthreads" \
    && echo "MThreads Container Toolkit OK" \
    || (echo "MThreads Container Toolkit not configured"; exit 1)
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_5 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] [SGLang](https://github.com/sgl-project/sglang)
- [x] 사용자 지정

### Iluvatar GPU { #iluvatar-gpu }

#### 요구 사항 { #requirements_6 }

- [Iluvatar GPU 드라이버](https://support.iluvatar.com/#/login)
- [Iluvatar Container Toolkit](https://github.com/Deep-Spark/ix-container-toolkit)

!!! note "Kubernetes GPU 노드"

    Kubernetes 노드의 GPU를 사용하려면 위 안내에 따라 노드별로 드라이버와 툴킷을 설치하거나 [ix-GPU-Operator](https://developer.iluvatar.com/docs/generaldocs_ix_gpu_operator)로 관리합니다. ix-GPU-Operator가 이미 설치되어 있다면 TokenFlash 장치 관리 기능과 충돌하는 장치 플러그인과 기능 검색 구성 요소를 비활성화합니다. 자세한 내용은 공급자별 사전 요구 사항을 참고하세요.

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo ixsmi

# If using Docker
sudo docker info 2>/dev/null | grep -q "iluvatar" \
    && echo "Iluvatar Container Toolkit OK" \
    || (echo "Iluvatar Container Toolkit not configured"; exit 1)
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_6 }

- [x] [vLLM](https://github.com/vllm-project/vllm)
- [x] 사용자 지정

### Cambricon MLU { #cambricon-mlu }

#### 요구 사항 { #requirements_7 }

- Cambricon MLU 드라이버
- Cambricon NeuWare 툴킷

다음 명령으로 설치 상태를 확인합니다.

```bash
sudo cnmon
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_7 }

- [x] 사용자 지정

### Intel GPU { #intel-gpu }

Intel Arc Pro B60(Battlemage)에서 Docker와 Kubernetes 배포를 검증했습니다.

#### 요구 사항 { #requirements_9 }

- [Intel GPU 커널 드라이버](https://dgpu-docs.intel.com/driver/installation.html)(`i915` 또는 `xe`)가 `/dev/dri/card*` 및 `/dev/dri/renderD*` 장치 파일을 제공해야 합니다.
- **Docker** — [CDI](https://docs.docker.com/reference/cli/dockerd/#enable-cdi-devices)를 활성화해야 합니다. Docker 28 미만에서는 `/etc/docker/daemon.json`에 `"features": {"cdi": true}`를 설정합니다. Intel은 컨테이너 런타임을 제공하지 않으므로 CDI(`intel.com/gpu`)로 장치를 연결합니다. 워커에 `-e TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY=CDI`을 전달하고 CDI 사양 디렉터리를 워커 컨테이너에 바인드 마운트합니다(기본값 `/var/run/cdi:/var/run/cdi`). 워커는 Intel의 `intel-cdi-specs-generator`와 동일한 장치 명명 규칙(`0000-2b-00-0-0xe211`)과 파일 이름(`intel.com-gpu.yaml`)을 사용합니다. 한쪽에서 파일을 다시 쓰면 기존 파일이 교체됩니다.
- **Kubernetes** — 컨테이너 `RuntimeClass`가 필요하지 않습니다. NFD의 장치 클래스별 `NodeFeatureRule`(`feature.node.kubernetes.io/pci-03_8086.present=true`)에 따라 워커가 Intel GPU 노드에 배치됩니다. Intel 자체 NFD 레이블(예: `intel.feature.node.kubernetes.io/gpu=true`)을 이미 제공하는 클러스터에서는 `worker.intel.nodeSelector`로 워커를 배치할 노드를 지정할 수 있습니다.

!!! note "Kubernetes에서 장치 격리"

    `worker.intel.injectionPolicy`의 기본값은 비어 있으므로 런타임이 `Auto`를 사용합니다. 클러스터 오퍼레이터가 Intel 카드를 관리하면 장치 플러그인(`KDP`, 오퍼레이터 v0.13.0 이상)을 통해 카드를 할당하고, 그 외에는 `Env`를 사용합니다. `Env` 모드에서는 모델 Pod가 특권 모드로 실행되고 `ZE_AFFINITY_MASK`와 `ZE_ENABLE_PCI_ID_DEVICE_ORDER=1`로 카드를 선택합니다. Kubernetes 스케줄러는 Pod가 사용하는 카드를 알 수 없으므로 장치 플러그인이나 DRA로 카드를 요청하는 다른 워크로드와 해당 카드를 공유하지 마세요. 기본 동작을 변경하려면 `worker.intel.injectionPolicy`에 `Auto`, `KDP` 또는 `Env`를 지정합니다.

Level Zero 로더와 Intel GPU 사용자 모드 드라이버는 TokenFlash 워커 이미지에 포함되어 있습니다. 장치 감지를 위해 호스트에 사용자 공간 드라이버를 따로 설치할 필요가 없습니다. 각 추론 백엔드 이미지에도 해당 구성 요소가 포함되어 있습니다.

다음 명령으로 확인합니다.

```bash
ls /dev/dri/card* /dev/dri/renderD*
```

!!! note "`--privileged` 없이 워커 실행"

    카드 UUID를 지정해 CDI로 장치를 전달합니다. 워커에서 메모리 사용량과 장치 사용률을 읽을 수 있도록 `PERFMON` 기능을 추가합니다.

    ```bash
    docker run ... \
        --device intel.com/gpu=<uuid> \
        --cap-add PERFMON \
        ...
    ```

    `PERFMON` 또는 `CAP_SYS_ADMIN` 권한이 없으면 Xe 드라이버가 사용 중인 VRAM과 엔진 활동 정보를 제공하지 않습니다. 이 경우 모든 카드의 메모리가 비어 있는 것으로 표시되고 사용률은 확인할 수 없으며 워커 로그에 경고가 기록됩니다. 사용률과 전력 소비량을 측정하려면 플랫폼이 엔진 및 전력 카운터도 제공해야 합니다. 일부 가상 머신은 이를 지원하지 않습니다. 워커에는 전달받은 카드만 표시되므로 관리할 카드를 모두 지정하세요.

!!! note "호스트의 Level Zero 라이브러리 마운트"

    호스트 라이브러리를 마운트해 이미지에 포함된 라이브러리를 대체하는 경우 동적 링커가 `libze_loader.so.1`을 찾을 수 있도록 `ldconfig` 또는 `LD_LIBRARY_PATH`를 설정합니다. Ubuntu 24.04에서 제공하는 `libze-intel-gpu1` 23.43처럼 오래된 배포판 패키지는 Battlemage GPU를 초기화할 수 없습니다. Intel의 [compute-runtime](https://github.com/intel/compute-runtime/releases) 릴리스 패키지를 사용하세요.

#### 지원하는 추론 백엔드 { #supported-inference-backends_9 }

- [x] [vLLM](https://github.com/vllm-project/vllm) (사용자 지정 이미지 필요, 기본 제공 실행기 이미지 없음)
- [x] 사용자 지정

### Denglin GPU { #denglin-gpu }

#### 요구 사항 { #requirements_10 }

- DL-SMI(`dlsmi`)와 DLML(`libdlml.so`)을 포함하는 Denglin 호스트 드라이버 패키지입니다.
- Denglin 컨테이너 런타임(DLRT)을 Docker 또는 containerd에서 `dlrt`라는 이름의 OCI 런타임으로 등록합니다.
- **Docker** — `--runtime dlrt`로 워커를 시작합니다. TokenFlash 워커 이미지에는 `DENGLIN_DEVICES=all`이 선언되어 있어 DLRT가 장치 감지를 위해 DLML과 모든 장치를 연결할 수 있습니다. 모델 컨테이너에는 허용된 장치만 할당합니다.
- **Kubernetes** — 모든 Denglin 노드의 containerd에 `dlrt` 핸들러를 등록합니다. TokenFlash Operator가 `dlrt` RuntimeClass를 제공하며, `worker.gpuVendors`에 `denglin`이 포함되면 워커 DaemonSet이 이 클래스를 사용합니다. 설정 및 충돌 확인은 Denglin 사전 요구 사항을 참고하세요.

호스트 드라이버와 DLRT는 공급자가 제공하는 필수 구성 요소로, TokenFlash에 포함되어 있지 않습니다.

다음 명령으로 호스트 드라이버와 Docker 런타임을 확인합니다.

```bash
sudo dlsmi

sudo docker info 2>/dev/null | grep -q "dlrt" \
    && echo "Denglin Container Runtime OK" \
    || (echo "Denglin Container Runtime not configured"; exit 1)
```

Kubernetes에서는 RuntimeClass가 있는지 확인합니다.

```bash
kubectl get runtimeclass dlrt
```

#### 지원하는 추론 백엔드 { #supported-inference-backends_10 }

- [x] [vLLM](https://github.com/vllm-project/vllm) (Denglin용 사용자 지정 이미지 필요, 기본 제공 실행기 이미지 없음)
- [x] 사용자 지정

## 네트워크 요구 사항 { #networking-requirements }

### 연결 요구 사항 { #connectivity-requirements }

TokenFlash가 정상적으로 작동하려면 다음 통신 경로가 필요합니다.

**서버 → 워커** — 서버는 추론 요청을 중계할 수 있도록 워커에 연결할 수 있어야 합니다.

**워커 → 서버** — 워커는 등록과 상태 업데이트를 위해 서버에 연결할 수 있어야 합니다.

**워커 간 통신** — 여러 워커에서 분산 추론을 수행할 때 필요합니다.

### 포트 요구 사항 { #port-requirements }

TokenFlash는 통신에 다음 포트를 사용합니다.

#### 서버 포트 { #server-ports }

| 포트 | 설명 |
| --------- | ------------------------------------------------------------ |
| TCP 80 | TokenFlash 웹 콘솔 및 API 엔드포인트의 기본 포트 |
| TCP 443 | TokenFlash 웹 콘솔 및 API 엔드포인트의 기본 포트(TLS 활성화) |
| TCP 10161 | 서버 메트릭 엔드포인트의 기본 포트 |
| TCP 30080 | TokenFlash 서버 내부 API의 기본 포트 |
| TCP 30082 | 워커 추적 데이터 수신용 내부 포트입니다. 외부에 공개하지 마세요. |
| TCP 5432 | 내장 PostgreSQL 데이터베이스의 기본 포트 |

#### 워커 포트 { #worker-ports }

| 포트 | 설명 |
| --------------- | -------------------------------------------------------------- |
| TCP 10150 | TokenFlash 워커의 기본 포트 |
| TCP 10151 | 워커 메트릭 엔드포인트의 기본 포트 |
| TCP 40000-40063 | 추론 서비스 포트 범위 |
| TCP 41000-41999 | vLLM 분산 배포에 사용하는 Ray 서비스의 포트 범위 |

##### Ray 기반 vLLM 분산 배포 포트 { #distributed-vllm-with-ray-ports }

vLLM 분산 배포 시 TokenFlash는 위의 Ray 서비스 포트 범위를 해석해 다음 순서로 포트를 할당합니다.

1. GCS 서버 포트(범위의 첫 번째 포트)
2. 클라이언트 서버 포트(호환성을 위해 예약, 현재 미사용, #4171 참고)
3. 대시보드 포트
4. 대시보드 gRPC 포트(Ray 2.45.0부터 미사용, 하위 호환성을 위해 유지)
5. 대시보드 에이전트 gRPC 포트
6. 대시보드 에이전트 수신 대기 포트
7. 메트릭 내보내기 포트
8. 노드 관리자 포트
9. 객체 관리자 포트
10. Raylet 런타임 환경 에이전트 포트
11. 워커의 최소 포트 번호
12. 워커의 최대 포트 번호(범위의 마지막 포트)

Ray 포트 관련 자세한 내용은 [Ray 문서](https://docs.ray.io/en/latest/ray-core/configure.html#ports-configurations)를 참고하세요.

#### 내장 게이트웨이 포트 { #embedded-gateway-ports }

서버와 워커의 내장 게이트웨이는 내부 통신에 다음 포트를 사용합니다.

| 포트 | 호스트 | 설명 |
| --------- | --------- | ---------------------------------------------------- |
| TCP 18443 | 127.0.0.1 | 파일 기반 API 서버의 HTTPS 서비스 포트 |
| TCP 15000 | 127.0.0.1 | Envoy 게이트웨이 관리 포트 |
| TCP 15021 | 0.0.0.0 | Envoy 게이트웨이 상태 확인 포트 |
| TCP 15090 | 0.0.0.0 | Envoy 게이트웨이 메트릭 포트 |
| TCP 9876 | 127.0.0.1 | Pilot-discovery 내부 상태 조회 포트 |
| TCP 15010 | 127.0.0.1 | Pilot-discovery에서 HTTP/gRPC로 xDS를 제공하는 포트 |
| TCP 15012 | 127.0.0.1 | Pilot-discovery에서 보안 gRPC로 xDS를 제공하는 포트 |
| TCP 15020 | 0.0.0.0 | Pilot-agent 메트릭 포트 |
| TCP 8888 | 127.0.0.1 | 컨트롤러에서 HTTP로 xDS를 제공하는 포트 |
| TCP 15051 | 127.0.0.1 | 컨트롤러에서 gRPC로 xDS를 제공하는 포트 |
