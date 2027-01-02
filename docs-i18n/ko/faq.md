# 자주 묻는 질문 { #faq }

## 지원 범위 { #support-matrix }

### 이기종 클러스터 지원 { #hybrid-cluster-support }

TokenFlash는 NVIDIA, AMD, Ascend NPU, Hygon DCU, T-Head PPU, MetaX, Moore Threads, Iluvatar, Cambricon, Intel GPU, Denglin GPU가 혼재하는 이기종 클러스터를 지원하며 AMD64 및 ARM64 아키텍처에서 동작합니다.

### 분산 추론 지원 { #distributed-inference-support }

**단일 노드 다중 GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

**다중 노드 다중 GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

!!! tip

    관련 문서

    **vLLM** [분산 추론 및 서빙](https://docs.vllm.ai/en/latest/serving/parallelism_scaling/)

    **SGLang** [다중 노드 배포](https://docs.sglang.io/references/multi_node_deployment/multi_node_index.html)

    **MindIE** [다중 노드 추론](https://www.hiascend.com/document/detail/zh/mindie/20RC2/envdeployment/instg/mindie_instg_0027.html)

## 설치 { #installation }

### 등록된 워커의 이름을 변경하려면 어떻게 해야 하나요? { #how-can-i-change-the-registered-worker-name }

워커 시작 인수 `--worker-name` 또는 [설정 파일](cli-reference/start.md#config-file)의 `worker_name`에 고유한 이름을 지정합니다. 기존 데이터 볼륨과 등록 설정을 유지하고 워커가 다시 연결되면 표시 이름을 확인하세요.

```yaml
worker_name: inference-worker-01
```

### 등록된 워커의 IP 주소를 변경하려면 어떻게 해야 하나요? { #how-can-i-change-the-registered-worker-ip }

기본적으로 IP 주소를 자동으로 감지합니다. 주소를 지정하려면 `--worker-ip` 또는 다음 워커 설정 필드를 사용하세요. 예시를 이 호스트에 할당된 주소로 바꾸고 변경 후 연결을 확인하세요.

```yaml
worker_ip: 192.0.2.15
```

### TokenFlash 데이터는 어디에 저장되나요? { #where-are-tokenflashs-data-stored }

컨테이너의 기본 데이터 디렉터리는 `/var/lib/tokenflash`입니다. 호스트의 저장 위치는 마운트 설정에 따라 달라집니다. Docker에서는 다음 명령으로 실제 마운트를 확인합니다. `tokenflash-server`를 실행 중인 컨테이너 이름으로 바꾸세요.

```bash
docker inspect --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}' tokenflash-server
```

[Kubernetes 클러스터를 등록](user-guide/cluster-management.md)하면 예약 볼륨 `tokenflash-data-dir`이 컨테이너 내부의 `/var/lib/tokenflash`에 마운트됩니다. 기본 호스트 경로도 `/var/lib/tokenflash`입니다. 호스트 경로를 변경하거나 기존 노드를 마이그레이션하기 전에 노드별로 데이터를 백업하고 복사한 뒤 검증하세요. 빈 디렉터리를 지정해도 데이터가 자동으로 이전되지 않습니다.

### 모델 파일은 어디에 저장되나요? { #where-are-model-files-stored }

다운로드한 모델은 워커 캐시에 저장됩니다. 기본 데이터 디렉터리를 사용하면 컨테이너 내부 경로는 `/var/lib/tokenflash/cache`입니다. 워커 마운트와 `--cache-dir` 설정을 확인하세요. 로컬 경로에서 배포한 모델은 지정한 파일을 직접 사용합니다. 마운트를 변경하기 전에 기존 캐시를 백업하고 검증하세요.

### 같은 호스트에서 여러 TokenFlash 워커를 실행할 수 있나요? { #can-i-run-multiple-tokenflash-workers-on-the-same-host }

아니요. TokenFlash는 호스트당 워커 하나만 지원합니다. Docker 데몬 또는 Kubernetes 노드 하나당 워커 하나를 실행하세요. `--enable-worker` 옵션으로 시작한 서버와 독립 워커를 같은 호스트에서 함께 실행하는 경우에도 다음 충돌이 발생할 수 있습니다.

- **관리 대상에서 벗어난 워크로드 정리** 과정에서 각 워커는 자신에게 할당되지 않은 호스트의 워크로드를 제거합니다. 이때 다른 워커가 실행 중인 모델 컨테이너가 삭제될 수 있습니다.
- **리소스 중복 집계**가 발생합니다. 각 워커가 호스트의 GPU, CPU, 메모리 및 디스크를 각각 보고해 스케줄러가 실제 보유량보다 많은 리소스를 할당할 수 있습니다.
- **포트 충돌**이 발생할 수 있습니다. 포트 예약은 워커 프로세스 단위로 추적하므로 호스트 네트워크를 공유하는 워커 간에 서비스, Ray, 엔진 포트가 겹칠 수 있습니다.

같은 호스트에 서버와 독립 워커를 함께 배치하려면 `--enable-worker` 옵션 없이 서버를 시작하고 독립 워커 하나만 실행하세요. 특정 GPU를 사용하려면 워커 하나를 실행한 뒤 모델 배포 시 GPU를 수동으로 선택하세요.

!!! note

    테스트 환경에 한해 워커마다 `TOKENFLASH_WORKER_ORPHAN_WORKLOAD_CLEANUP_GRACE_PERIOD`에 `99999`처럼 큰 값을 지정해 자동 정리를 늦추고 데이터 디렉터리, 포트, `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME`를 구분할 수 있습니다. 유예 시간이 지나면 여전히 해당 워크로드가 삭제됩니다. 이 구성은 운영 환경에서 지원되지 않습니다.

---

## 모델 관리 { #managing-models }

### Hugging Face에서 모델을 배포하려면 어떻게 해야 하나요? { #how-can-i-deploy-the-model-from-hugging-face }

서버와 대상 워커 모두 모델 소스에 접속할 수 있어야 합니다. 신뢰할 수 있는 미러를 사용할 때는 양쪽에 `HF_ENDPOINT`를 설정하세요. 격리된 네트워크에 모델 파일이 이미 있으면 로컬 경로에서 배포할 수 있습니다.

```bash
export HF_ENDPOINT=https://models.example.org
```

---

### 로컬 경로에서 모델을 배포하려면 어떻게 해야 하나요? { #how-can-i-deploy-the-model-from-local-path }

모델을 배포할 워커에서 로컬 모델 경로에 접근할 수 있는지 확인합니다.

특정 워커에 모델이 저장되어 있다면 워커 선택기로 해당 워커를 지정합니다.

여러 노드에 공유 스토리지를 마운트할 수도 있습니다.

모델 파일을 컨테이너에도 마운트해야 하며 호스트의 디렉터리 경로와 컨테이너 내부의 마운트 경로가 같아야 합니다.

Safetensors 모델은 **`*.safetensors`, `config.json` 등 모델 파일이 있는 디렉터리의 절대 경로**를 지정해야 합니다.

GGUF 모델은 **`.gguf` 파일의 절대 경로**를 지정해야 합니다. 여러 조각으로 나뉜 모델은 첫 번째 `.gguf` 파일(00001)의 절대 경로를 사용하세요.

---

### 모델이 `Pending` 상태에 머무르면 어떻게 해야 하나요? { #what-should-i-do-if-the-model-is-stuck-in-pending-state }

1. `Pending` 상태에 표시되는 사유를 확인합니다. 워커가 Ready 상태이고 선택 조건을 충족하는지, 필요한 수만큼 호환 GPU가 있는지 확인하세요. 모델을 다운로드 중인 인스턴스를 포함해 다른 배포에서 예약한 리소스도 살펴보세요.
2. **선택한 GPU마다** 여유 메모리가 예약 비율을 충족하는지 확인합니다. 예를 들어 별도로 지정하지 않으면 TokenFlash의 vLLM 스케줄러는 `--gpu-memory-utilization`을 90%로 계산합니다. 메모리가 충분해도 다른 조건 때문에 배치되지 않을 수 있습니다.
3. 오프로딩이나 어댑터를 사용하지 않는 일반적인 대규모 언어 모델의 경우 가중치 크기(GiB)에 1.2를 곱하고 2GiB를 더해 대략적인 메모리 요구량을 구할 수 있습니다. 실제 구성은 배포 미리 보기와 엔진 로그에서 확인하세요.

예약 메모리를 줄여도 모델을 실행할 수 있는 경우에만 **고급 > 백엔드 매개변수**에서 `--gpu-memory-utilization`을 조정하세요. 로그에 `CUDA: out of memory`가 표시되면 가용 메모리를 늘리거나 더 작은 모델을 선택하거나 컨텍스트 길이를 줄여 보세요. 컨텍스트 길이는 vLLM에서 `--max-model-len`, SGLang에서 `--context-length`로 지정합니다. 입력과 출력은 모두 컨텍스트 길이에 포함됩니다. vLLM의 `--enforce-eager`를 사용하면 계산 그래프의 메모리 사용량을 줄일 수 있지만 성능이 낮아질 수 있습니다. [내장 추론 백엔드](user-guide/built-in-inference-backends.md)를 참고하세요.

---

### 모델이 `Scheduled` 상태에 머무르면 어떻게 해야 하나요? { #what-should-i-do-if-the-model-is-stuck-in-scheduled-state }

[워커 로그](troubleshooting.md#view-tokenflash-logs)에서 할당된 워커, 이미지 가져오기 및 모델 마운트 상태를 확인합니다. 워커 재시작을 검토하기 전에 실행 중인 다른 배포에 미치는 영향을 확인하세요.

### 모델이 `Error` 상태에 머무르면 어떻게 해야 하나요? { #what-should-i-do-if-the-model-is-stuck-in-error-state }

`Error` 상태에 마우스 포인터를 올려 사유를 확인하세요. **더 보기** 버튼이 보이면 클릭해 모델 로그에서 오류 메시지를 확인하세요.

### 공식 vLLM 이미지 기반의 사용자 지정 백엔드 버전에서 `PYPI_PACKAGES_INSTALL`을 사용할 때 모델이 시작되지 않는 이유는 무엇인가요? { #why-does-the-model-fail-to-start-when-using-a-custom-backend-version-based-on-the-official-vllm-image-with-pypi_packages_install }

공식 vLLM 이미지 기반의 사용자 지정 백엔드 버전에서 `PYPI_PACKAGES_INSTALL`로 Python 패키지를 추가 설치하면 모델이 시작되지 않을 수 있습니다.

다음과 같은 오류가 표시될 수 있습니다.

```bash
/tokenflash-command-xxxxxxxx: 40: /path/to/your_model: Permission denied
```

이미지의 기본 진입점과 사용자가 지정한 시작 명령이 맞지 않을 때 발생할 수 있습니다.

`Inference Backends` → `vLLM` → **편집** → **버전 설정**에서 해당 버전을 편집하고 이미지 진입점 재정의 값을 다음과 같이 설정합니다.

```bash
vllm serve
```

### 모델을 삭제했는데 디스크 여유 공간이 늘지 않는 이유는 무엇인가요? { #why-doesnt-deleting-a-model-free-up-disk-space }

다시 배포할 때 다운로드하지 않도록 모델 파일을 보관하기 때문입니다. 다른 배포에서 사용하지 않는 파일은 **모델 파일**에서 직접 정리할 수 있습니다.

---

## 모델 사용 { #using-models }

### “At most 1 image(s) may be provided in one request” 오류를 해결하려면 어떻게 해야 하나요? { #how-can-i-resolve-the-error-at-most-1-images-may-be-provided-in-one-request }

vLLM의 요청당 이미지 수 제한 때문입니다. `--limit-mm-per-prompt` 매개변수를 `Edit Model → Advanced → Backend Parameters`에서 조정할 수 있습니다. 예를 들어 `--limit-mm-per-prompt={"image": 4}`로 설정하면 요청 한 건에 이미지를 최대 4장까지 포함할 수 있습니다. 자세한 내용은 [vLLM 문서](https://docs.vllm.ai/en/latest/configuration/engine_args/#-limit-mm-per-prompt)를 참고하세요.

---

## TokenFlash 관리 { #managing-tokenflash }

### 프록시를 통해 TokenFlash를 사용하려면 어떻게 해야 하나요? { #how-do-i-use-tokenflash-behind-a-proxy }

프록시가 필요한 서버와 워커에 환경 변수를 설정하세요. 예시의 호스트 이름을 바꾸고 환경에 맞게 내부 서비스, 클러스터 도메인, 로컬 엔드포인트를 `NO_PROXY`에 추가합니다. 프록시에 인증이 필요하면 시크릿 관리 도구로 프록시 주소를 주입하세요.

```bash
export HTTPS_PROXY=http://proxy.example.org:3128
export HTTP_PROXY=http://proxy.example.org:3128
export NO_PROXY=localhost,127.0.0.1,::1,.svc,.cluster.local
```
