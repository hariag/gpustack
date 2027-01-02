# 사용자 지정 추론 백엔드 사용 { #using-custom-inference-backends }

이 가이드에서는 TokenFlash에 사용자 지정 추론 백엔드를 추가하는 방법을 설명합니다. 검증된 커뮤니티 설정을 사용하거나 직접 설정을 만들 수 있습니다.

매개변수에 관한 설명은 [사용자 가이드](../user-guide/inference-backend-management.md)를 참조하세요.

## 백엔드 유형 { #backend-types }

TokenFlash는 세 종류의 추론 백엔드를 지원합니다.

- **내장 백엔드**는 TokenFlash가 관리하는 사전 구성 백엔드입니다. vLLM, MindIE, VoxBox, SGLang 등이 있으며 하드웨어에 따라 자동으로 최적화됩니다.
- **커뮤니티 백엔드**는 미리 검증된 사용자 지정 백엔드입니다. 수동 설정을 줄일 수 있도록 CustomBackend에 community 레이블을 붙여 제공합니다.
- **사용자 지정 백엔드**는 직접 선택한 Docker 이미지와 명령으로 구성하는 백엔드입니다.

## 커뮤니티 백엔드 사용 { #using-community-backends }

커뮤니티 백엔드를 사용하면 널리 쓰이는 추론 엔진을 빠르게 추가할 수 있습니다.

**설정 절차**

1. **모델 서비스 → 추론 백엔드**로 이동합니다.
2. **커뮤니티 마켓**을 클릭합니다.
3. 커뮤니티 백엔드 마켓에서 필요한 백엔드를 찾아 활성화합니다.

## 사용자 지정 백엔드 만들기 { #creating-custom-backends }

### 기본 절차 { #core-steps }
1. 사용할 추론 백엔드의 Docker 이미지를 준비합니다.
2. 이미지의 ENTRYPOINT 또는 CMD를 확인해 시작 명령을 결정합니다.
3. 추론 백엔드 페이지에서 설정을 추가합니다.
4. 모델을 배포할 때 새로 추가한 백엔드를 선택합니다.

### TensorRT-LLM 예시 { #example-tensorrt-llm }
TensorRT-LLM을 예로 들어 추론 백엔드를 추가하고 사용하는 방법을 설명합니다.
> 다음 예시는 기능을 확인하기 위한 기본 구성입니다. 성능을 조정할 때는 각 백엔드의 공식 문서를 참조하세요.

1. TensorRT-LLM 문서에 연결된 [릴리스 페이지](https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tensorrt-llm/containers/release)에서 필요한 이미지를 찾습니다.
2. 이 예시의 TensorRT-LLM 이미지에서 추론 서비스를 시작하려면 `trtllm-serve`를 실행해야 합니다. 실행하지 않으면 대화형 셸이 시작됩니다. `run_command`에는 `{{model_path}}` 및 `{{port}}` 같은 자리표시자를 사용할 수 있습니다. 필요에 따라 `{{model_name}}`, `{{worker_ip}}`, `{{gpu_count}}`, `{{gpu_ids}}`도 사용할 수 있습니다. 워커에 배포가 할당될 때 실제 값으로 대체됩니다. `{{gpu_count}}`와 `{{gpu_ids}}`는 해당 워커에 할당된 GPU의 개수와 ID를 나타냅니다.
3. 추론 백엔드 페이지에서 설정을 추가합니다. 다음 예시처럼 YAML 파일을 가져올 수도 있습니다.
```yaml
backend_name: TensorRT-LLM-custom
default_version: 1.2.0rc0
version_configs:
  1.2.0rc0:
    image_name: nvcr.io/nvidia/tensorrt-llm/release:1.2.0rc0
    run_command: 'trtllm-serve {{model_path}} --host 0.0.0.0 --port {{port}}'
    custom_framework: cuda
```

4. 모델 배포 페이지에서 새로 추가한 백엔드를 선택해 모델을 배포합니다.
![사용자 지정 백엔드 선택 화면](../assets/tutorials/using-custom-backend/deploy-by-custom-backend.png)

**실행 결과**

추론 백엔드 서비스가 시작되면 모델 인스턴스 상태가 RUNNING으로 바뀝니다.
![사용자 지정 백엔드 선택 화면](../assets/tutorials/using-custom-backend/custom-backend-running.png)
체험 센터에서 모델과 대화할 수 있습니다.

### 호환 엔진을 지정한 사용자 지정 백엔드 { #custom-backends-with-a-compatible-engine }

각 YAML 예시를 별도의 사용자 지정 백엔드로 가져옵니다. 예시 이미지는 참여하는 모든 워커에서 가져올 수 있는 호환 이미지로 바꾸세요. `version_configs`의 키는 이미지 구성을 식별합니다. `default_version`은 이 키 중 하나를 선택하는 값이며 원본 엔진의 버전을 지정하지 않습니다.

배포할 때 설정한 이름으로 백엔드를 선택합니다. 여러 워커를 사용하려면 **노드 간 분산 추론 허용**을 활성화한 다음 자동 스케줄링을 사용하거나 여러 워커의 GPU를 직접 선택합니다. TokenFlash가 선택한 엔진에 맞는 서비스 시작 인수와 토폴로지 인수를 추가합니다.

자세한 내용은 [호환 엔진 요구 사항](../user-guide/inference-backend-management.md#compatible-engine)을 참조하세요.

#### 독립형 vLLM 백엔드 예시 { #example-independent-vllm-backend }

```yaml
backend_name: vendor-vllm-custom
backend_family: vLLM
default_version: 0.19.0-custom
version_configs:
  0.19.0-custom:
    image_name: registry.example.com/team/vendor-vllm:0.19.0
    custom_framework: cuda
    entrypoint: vllm serve
    run_command: '"{{model_path}}"'
```

여러 워커에 vLLM을 배포할 때 이미지가 다중 노드 멀티프로세싱을 지원하면 **백엔드 매개변수**에 `--distributed-executor-backend=mp`를 지정합니다. `--distributed-executor-backend=ray`를 사용하려면 호환되는 버전의 Ray가 설치된 이미지를 선택합니다.

#### 독립형 SGLang 백엔드 예시 { #example-independent-sglang-backend }

```yaml
backend_name: vendor-sglang-custom
backend_family: SGLang
default_version: 0.5.10-custom
version_configs:
  0.5.10-custom:
    image_name: registry.example.com/team/vendor-sglang:0.5.10
    custom_framework: cuda
    entrypoint: sglang serve
    run_command: '--model-path "{{model_path}}"'
```

`--nnodes`, `--node-rank`, `--dist-init-addr` 등 SGLang의 기본 다중 노드 시작 인수를 지원하는 이미지를 사용하세요. 관리형 라우팅을 사용하려면 이미지에 `sglang-router` 0.3.2를 포함합니다. TokenFlash는 종속성 메타데이터가 있으면 `sglang-router` 버전을 검증하고, 메타데이터가 없으면 시작을 시도합니다.

## 고급 설정 { #advanced-configuration }

### 환경 변수 사용 { #using-environment-variables }

환경 변수를 사용하면 명령에 고정값을 입력하지 않고도 설정을 유연하게 바꿀 수 있습니다.

```yaml
backend_name: advanced-backend-custom
default_env:
  CACHE_DIR: /models/cache
  LOG_LEVEL: info
version_configs:
  v1:
    image_name: my-backend:v1
    custom_framework: cuda
    run_command: 'serve {{model_path}} --cache {{CACHE_DIR}} --log-level {{LOG_LEVEL}} --port {{port}}'
    env:
      LOG_LEVEL: debug  # Override for this version
```

위 예시에서 각 변수는 다음과 같이 처리됩니다.
- `CACHE_DIR` 및 `LOG_LEVEL`는 백엔드 수준에서 정의합니다.
- `v1` 버전에서는 `LOG_LEVEL` 값을 `debug`로 재정의합니다.
- 명령에서는 두 변수 모두 `{{VAR_NAME}}` 구문으로 참조합니다.

TokenFlash v2.4.0 이상에서는 환경 변수 값에도 배포 자리표시자를 사용할 수 있습니다. 예를 들어 배포 환경 변수 `TP_SIZE`를 `{{gpu_count}}`로 설정하고 `run_command`에 `--tp-size {{TP_SIZE}}`를 사용합니다. GPU 두 개가 할당된 워커에서는 명령에 `--tp-size 2`가 전달됩니다. 환경 변수 값은 다른 환경 변수를 참조할 수 없습니다. 배포 변수와 환경 변수의 이름이 같으면 배포 변수가 우선합니다.

### 사용자 지정 진입점 { #custom-entrypoint }

이미지에 별도의 초기화 절차가 필요한 경우 컨테이너의 기본 진입점을 재정의합니다. 진입점은 백엔드와 버전 수준에서 각각 설정할 수 있습니다.

```yaml
backend_name: custom-entry-backend-custom
default_entrypoint: /usr/local/bin/default-init
version_configs:
  v1:
    image_name: my-backend:v1
    custom_framework: cuda
    run_command: 'serve {{model_path}} --port {{port}}'
  v2:
    image_name: my-backend:v2
    custom_framework: cuda
    entrypoint: /usr/local/bin/v2-init  # Version-specific entrypoint overrides default
    run_command: 'serve {{model_path}} --port {{port}}'
```
