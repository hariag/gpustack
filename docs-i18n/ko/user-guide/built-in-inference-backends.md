# 내장 추론 백엔드 { #built-in-inference-backends }

TokenFlash는 다음 추론 백엔드를 지원합니다.

- [vLLM](#vllm)
- [SGLang](#sglang)
- [MindIE](#mindie)
- [VoxBox](#voxbox)

모델 배포를 시작하면 UI가 다음 기준에 따라 기본 백엔드를 자동으로 선택합니다.

- `Text-to-Speech` 또는 `Speech-to-Text` 모델로 인식되면 `VoxBox`를 사용합니다.
- `Image` 모델로 인식되면 `SGLang`을 사용합니다.
- 그 외에는 `vLLM`을 사용합니다.

자동 선택은 배포 양식의 기본값만 지정합니다. 실제로는 배포 요청을 제출할 때 선택한 백엔드가 사용됩니다. 위의 지원 목록에서 원하는 백엔드를 선택할 수 있습니다.

!!! Note

    배포 전에 워커에서 선택한 추론 백엔드 이미지에 접근할 수 있는지 확인하세요. 클러스터에서 사용할 수 있는 레지스트리를 지정하거나 이미지를 미리 가져오세요. 오프라인 환경에서는 [컨테이너 이미지 준비](../installation/air-gapped.md#container-images)를 참고하세요.

## vLLM { #vllm }

[vLLM](https://github.com/vllm-project/vllm)은 처리량이 높고 메모리 효율이 뛰어난 LLM 추론 백엔드로, 프로덕션 환경에서 널리 사용됩니다.

vLLM은 다음과 같은 다양한 오픈 소스 모델을 지원합니다.

- Transformer 기반 LLM(예시 `Qwen3`)
- 전문가 혼합(MoE) LLM(예시 `DeepSeek V3/R1`)
- 멀티모달 LLM(예시 `Qwen3-VL`)
- 임베딩 모델(예시 `Qwen3-Embedding`)
- 재순위화 모델(예시 `Qwen3-Reranker`)

기본적으로 TokenFlash는 모델 메타데이터를 바탕으로 모델 인스턴스에 필요한 VRAM 용량을 추정합니다.

용도에 맞춰 매개변수를 조정할 수 있습니다. 주요 vLLM 매개변수는 다음과 같습니다.

- `--gpu-memory-utilization`는 모델 인스턴스가 사용할 GPU 메모리의 비율입니다. 기본값은 0.9입니다.
- `--max-model-len`은 모델의 컨텍스트 길이입니다. UI에서 배포를 평가할 때 TokenFlash가 리소스를 고려해 최대 `131072`까지 기본값을 추천합니다. 모델 고유의 상한이 `<= 131072` 조건을 충족하고 메모리가 충분하면 해당 상한을 사용합니다. 그렇지 않으면 모델 아키텍처와 가용 GPU 메모리에 따라 `131072`, `65536`, `32768`, `16384`, `8192` 순으로 길이를 줄여 적합한 값을 찾습니다. 추천값은 양식에 미리 입력되며 확인 후 변경할 수 있습니다. CLI 또는 API로 배포할 때 `--max-model-len`을 생략하면 vLLM은 모델 고유의 최대 컨텍스트 길이를 사용합니다.
- `--tensor-parallel-size`는 텐서 병렬 처리에 사용할 분할 수입니다. 기본적으로 TokenFlash가 가용 GPU 리소스와 추정 메모리 요구량에 따라 설정합니다. 필요하면 직접 조정할 수 있습니다.

자세한 내용은 [vLLM CLI 참조 문서](https://docs.vllm.ai/en/stable/cli/serve/)를 참고하세요.

### 지원 모델 { #supported-models }

지원 모델은 vLLM [공식 문서](https://docs.vllm.ai/en/stable/models/supported_models.html)를 참고하세요.

### 지원 기능 { #supported-features }

#### 옴니모달 지원 { #omni-modal-support }

[vLLM-Omni](https://github.com/vllm-project/vllm-omni)는 옴니모달 추론을 위해 설계된 vLLM 확장 기능으로 다음을 지원합니다.

- **옴니 모델**은 텍스트, 오디오, 이미지, 동영상을 동시에 처리합니다(예시 `Qwen3-Omni`).
- **이미지 작업**에는 이미지 생성과 편집이 포함됩니다(예시 `Z-Image-Turbo`).
- **동영상 작업**에는 동영상 생성과 편집이 포함됩니다(예시 `Wan2.2`).
- **오디오 작업**에는 음성 합성과 음성 복제 등이 포함됩니다(예시 `Qwen3-TTS`).

TokenFlash는 vLLM-Omni와 연동해 옴니모달 모델의 배포와 관리를 지원합니다. vLLM 백엔드에 모델을 배포하면 TokenFlash가 메타데이터에서 옴니모달 모델인지 자동으로 감지하고 vLLM-Omni에 필요한 매개변수를 설정합니다. `video` 카테고리의 배포에는 `--omni` 옵션이 자동으로 추가됩니다. 선택한 Runner 이미지에는 호환되는 버전의 vLLM-Omni가 설치되어 있어야 합니다.

#### 워커 간 분산 추론(실험적 기능) { #distributed-inference-across-workers-experimental }

워커 한 대의 VRAM이나 연산 능력이 부족할 때 vLLM은 모델 인스턴스 하나를 여러 워커에 분산해 추론할 수 있습니다. TokenFlash는 여러 노드의 프로세스를 단일 모델 인스턴스로 관리하고 외부에 OpenAI 호환 엔드포인트 하나만 제공합니다.

모델 배포 시 **노드 간 분산 추론 허용** 옵션을 선택해 활성화합니다.

vLLM 분산 추론의 두 실행 방식은 `--distributed-executor-backend` 매개변수로 구분합니다. 일반적으로 TokenFlash가 컨테이너 이미지와 vLLM 버전을 바탕으로 자동 선택하므로 직접 설정할 필요가 없습니다.

##### Ray 백엔드 { #ray-backend }

- **사용 조건**. Ray가 포함된 TokenFlash 기본 Runner 이미지에서 사용되는 기본 방식입니다. 백엔드 매개변수에서 `--distributed-executor-backend` 값을 `ray`로 지정하거나 `mp` 이외의 값(예시 `external_launcher`)으로 지정한 경우에도 사용합니다.
- **동작 방식**. TokenFlash가 참여 노드마다 [Ray](https://ray.io) 사이드카 프로세스를 시작해 클러스터를 구성합니다. 리더 노드는 주 vLLM 프로세스와 API 서버를 실행하고, Ray가 노드 간 작업 스케줄링을 조정합니다.

##### 멀티프로세싱 백엔드 { #multiprocessing-backend }

- **사용 조건**. 백엔드 매개변수에 `--distributed-executor-backend=mp`를 명시하거나 사용자 지정 이미지(백엔드 버전의 접미사가 `-custom`)를 vLLM `0.18.0` 이상에서 사용하는 경우입니다. vLLM `0.18.0`부터 기본 의존성에서 Ray가 제외되어 사용자 지정 이미지에는 Ray가 없을 수 있습니다. 이 경우 TokenFlash는 시작 오류를 방지하기 위해 `mp`를 사용합니다.
- **동작 방식**. Ray 사이드카 없이 vLLM의 멀티프로세싱 기반 다중 노드 실행 기능을 직접 사용합니다. TokenFlash는 클러스터 구성에 따라 `--nnodes`, `--node-rank`, `--master-addr`, `--master-port` 등의 토폴로지 인수를 자동으로 추가합니다.
- **헤드리스 팔로워**. 팔로워로 배치된 인스턴스에는 `--headless` 옵션이 자동으로 지정됩니다. 따라서 **분산 연산에만 참여하며 OpenAI API 서버를 시작하지 않습니다**. 리더만 HTTP 엔드포인트를 제공하고 외부 요청을 받아 팔로워에게 분배합니다. 팔로워 로그에 `--headless`가 표시되는 것은 정상이며 팔로워는 API 포트를 점유하지 않습니다.
- **토폴로지 구성**. TokenFlash는 병렬 처리 설정(TP, PP, DP)에 따라 `dp_only`, `mp_only`, `nested` 중 하나를 자동 선택합니다.


!!! warning "알려진 제약 사항"

    1. 모든 참여 워커가 같은 경로로 모델 파일에 접근할 수 있어야 합니다. 공유 파일 시스템을 사용하거나 각 워커의 동일한 경로에 모델 파일을 다운로드하세요.
    2. Ray 모드에서 워커 한 대는 한 번에 하나의 분산 vLLM 모델 인스턴스에만 할당할 수 있습니다.

다음 조건을 충족하면 자동 스케줄링을 사용할 수 있습니다.

- 모든 참여 워커의 GPU 수가 같습니다.
- 각 워커의 모든 GPU가 gpu_memory_utilization(기본값 0.9) 요구 사항을 충족합니다.
- 텐서 병렬 처리 시 어텐션 헤드 수를 기준으로 GPU를 분할할 수 있습니다.
- 할당할 수 있는 전체 VRAM 용량이 추정 소요량보다 큽니다.

위 조건을 충족하지 않으면 모델 인스턴스가 자동으로 배치되지 않습니다. 이 경우 모델 설정에서 원하는 워커와 GPU를 직접 선택해 수동으로 배치할 수 있습니다.

### 매개변수 참조 { #parameters-reference }

vLLM에서 지원하는 전체 매개변수는 [공식 참조 문서](https://docs.vllm.ai/en/stable/cli/serve/)에서 확인하세요.

## SGLang { #sglang }

[SGLang](https://github.com/sgl-project/sglang)은 대규모 언어 모델과 비전 언어 모델을 위한 고성능 서빙 프레임워크입니다.

단일 GPU부터 대규모 분산 클러스터까지 다양한 환경에서 짧은 지연 시간과 높은 처리량으로 추론하도록 설계되었습니다.

기본적으로 TokenFlash는 모델 메타데이터를 바탕으로 모델 인스턴스에 필요한 VRAM 용량을 추정합니다.

컨텍스트 길이가 긴 모델의 경우 TokenFlash가 필요에 따라 일부 매개변수를 자동 설정합니다. 주요 SGLang 매개변수는 다음과 같습니다.

- `--mem-fraction-static`는 GPU별로 할당할 수 있는 VRAM 비율이며 기본값은 `0.9`입니다. 스케줄러는 이 값을 기준으로 리소스를 비교하고 배치 후보를 선택합니다. 모델의 `backend_parameters`에서 값을 변경할 수 있습니다.
- `--context-length`는 모델의 컨텍스트 길이입니다. UI에서 배포를 평가할 때 TokenFlash가 리소스를 고려해 최대 `131072`까지 기본값을 추천합니다. 모델 고유의 상한이 `<= 131072` 조건을 충족하고 메모리가 충분하면 해당 상한을 사용합니다. 그렇지 않으면 모델 아키텍처와 가용 GPU 메모리에 따라 `131072`, `65536`, `32768`, `16384`, `8192` 순으로 길이를 줄여 적합한 값을 찾습니다. 추천값은 양식에 미리 입력되며 확인 후 변경할 수 있습니다. CLI 또는 API로 배포할 때 `--context-length`를 생략하면 SGLang은 모델 고유의 최대 컨텍스트 길이를 사용합니다.
- `--tp-size`는 텐서 병렬 크기입니다. 값을 생략하면 TokenFlash가 선택한 GPU를 기준으로 자동으로 결정합니다.
- `--pp-size`는 파이프라인 병렬 크기입니다. 다중 노드 배포에서는 TokenFlash가 모델과 클러스터 구성에 맞춰 `--tp-size` 및 `--pp-size`의 조합을 결정합니다.
- 다중 노드 인수에는 `--nnodes`, `--node-rank`, `--dist-init-addr`가 있습니다. 분산 추론을 활성화하면 TokenFlash가 노드 간 통신을 초기화하기 위해 이 인수를 추가합니다.
- GPU 메모리 균형도 확인해야 합니다. 텐서 병렬 처리에서 한 GPU의 여유 VRAM이 다른 GPU의 90% 미만이면 SGLang이 시작되지 않습니다. 서로 다른 워커의 GPU에도 적용됩니다. 자동 스케줄링에서 이러한 워커를 함께 사용하려면 모델 환경 변수 `SGLANG_ENABLE_TP_MEMORY_INBALANCE_CHECK=false`로 해당 검사를 비활성화해야 합니다.

자세한 내용은 [SGLang 공식 문서](https://docs.sglang.ai/index.html)를 참고하세요.

### 지원 모델 { #supported-models_1 }

지원되는 모델은 SGLang [공식 문서](https://docs.sglang.ai/supported_models/generative_models.html)를 참고하세요.

SGLang Diffusion은 이미지와 동영상 생성도 지원합니다. 검증된 이미지 모델에는 Qwen-Image와 Flux 1 Dev가 있습니다. 동영상 생성 모델은 `video` 카테고리에 배포하고 동영상 이해 모델은 기존 `llm` 카테고리를 유지합니다. 비동기 작업 절차는 [동영상 생성](../integrations/inference-apis.md#video-generation)을 참고하세요. 참조 이미지와 참조 동영상 지원 여부는 선택한 모델과 엔진 버전에 따라 달라집니다.

### 지원 기능 { #supported-features_1 }

!!! note "SGLang 1.0.0의 API 및 추적 제약 사항"

    기본 `sgl-router`는 `/v1/responses` 및 `/v1/conversations`에 HTTP 501을 반환합니다. 일반 DP 라우팅과 KV 이벤트 라우팅을 사용하지 않는 PD 라우팅에서 TokenFlash가 기본으로 `--no-tokenizer`를 지정하므로 `/v1/tokenize` 및 `/v1/detokenize`를 사용할 수 없습니다. `/v1/embeddings` 및 `/v1/rerank`에는 PD 분리 방식을 사용하지 않는 배포를 선택하세요. PD 라우터는 두 요청 모두에 HTTP 400을 반환합니다.

    `SGLANG_RUST_SERVER=1`로 엔진 내장 Rust 프런트엔드를 활성화하면 이 프런트엔드가 `--enable-trace` 옵션을 허용하지 않으므로 TokenFlash는 엔진 추적 자동 설정을 건너뜁니다. 요청 로그는 계속 사용할 수 있습니다.

#### 데이터 병렬 라우팅 { #data-parallel-routing }

PD 분리를 사용하지 않는 언어 모델에 여러 DP 랭크가 있으면 게이트웨이가 먼저 복제본을 선택합니다. TokenFlash는 각 복제본의 기본 워커에 CPU 라우터를 실행합니다. 모든 랭크가 하나의 엔진 API를 공유합니다. 기본 `sgl-router`는 라우터 API 포트에서 `/metrics`를 제공합니다.

SGLang 1.0 이상을 사용하는 Runner에서는 단일 워커에 `--dp-size=2`를 지정합니다. 한두 대의 워커에서 어텐션 DP를 사용하려면 `--tp-size=2 --attn-dp-size=2`를 지정합니다. 두 DP 옵션은 동시에 사용할 수 없습니다. 이전 형식의 `--dp-size=N --enable-dp-attention`는 `--attn-dp-size=N`으로 바꾸세요.

TokenFlash는 버전의 진입점, 실행 명령, 백엔드 매개변수 순서로 DP 크기를 읽습니다. 각 옵션은 마지막으로 지정한 값이 우선합니다. 모델의 `run_command` 값이 버전의 `run_command` 값을 대체합니다. `--policy` 및 `--dp-rank-policy` 같은 라우터 옵션은 백엔드 매개변수에서 지정하세요.

사용자 지정 버전을 사용하는 경우 TokenFlash는 해당 이미지를 Runner 카탈로그와 대조합니다. 모델에서 명시적으로 지정한 이미지가 우선합니다. 이미지를 식별할 수 없고 실행 명령에서만 여러 랭크가 지정된 경우 TokenFlash는 경고를 표시하고 라우팅을 엔진에 맡깁니다. 이 경우 관리형 라우터의 옵션과 지표를 사용할 수 없습니다.

호환되는 TokenFlash Runner에서는 `--policy`로 엔진 선택 정책을 지정합니다. 우선순위가 같은 랭크가 여러 개이거나 일치하는 랭크가 없을 때는 `--dp-rank-policy`로 랭크를 선택합니다.

- `--policy=session_aware`는 비어 있지 않은 `x-session-id` 값이 같은 요청을 복제본 내의 동일한 랭크에 할당합니다. `--session-id-header=session-id`와 같은 사용자 지정 헤더 설정은 이 정책에서만 사용할 수 있습니다.
- `--policy=cache_aware`는 `x-session-id`를 우선합니다. 이 헤더가 없으면 라우터는 캐시된 접두사가 요청과 가장 길게 일치하는 랭크를 우선합니다. TokenFlash는 토크나이저 사본을 읽기 전용으로 마운트합니다. 모델 디렉터리에 `tokenizer.json` 및 `tokenizer_config.json`을 일반 파일로 준비하세요.
- 기본 랭크 정책은 `least_in_flight`입니다. 랭크를 순서대로 선택하려면 `--dp-rank-policy=round_robin`을, 토큰 부하에 따라 분산하려면 `--dp-rank-policy=least_tokens`를 사용하세요. 부하 보고가 없거나 오래된 경우 `least_in_flight`를 사용합니다. 기존 별칭 `--policy=round_robin` 및 `--policy=least_in_flight`도 지원됩니다.

기본 제공 `cache_aware` 및 `least_tokens` 정책에서는 복제본 하나를 워커 한 대에서 실행해야 합니다. TokenFlash는 랭크마다 루프백 주소에 KV 이벤트 포트 하나를 예약합니다. `least_tokens`를 사용하면 캐시 라우팅 여부와 관계없이 랭크마다 부하 정보용 포트도 하나 예약합니다. 부하 정보용 포트는 모든 인터페이스에서 수신 대기합니다. 해당 포트에 대한 접근을 제한하고 두 게시자의 설정은 TokenFlash에 맡기세요.

게이트웨이와 라우터에 같은 키를 사용하려면 `--dp-size=2 --policy=cache_aware`를 설정하고 다음 값으로 [정책 기반 라우팅](../tutorials/routing-with-lb-policies.md)을 구성한 뒤 각 요청에 `x-session-id: conversation-42`를 포함하세요. 게이트웨이 정책에 따라 대화가 별도 캐시를 사용하는 다른 복제본으로 이동할 수 있습니다.

```json
{
  "plugins": {
    "session-affinity": {
      "enabled": true,
      "sessionKeys": [{"header": "x-session-id"}]
    }
  }
}
```

SGLang `0.5.23`에 `sglang-router` `0.3.2`를 함께 사용하는 경우 기본값은 기존 `cache_aware` 정책입니다. `random`, `power_of_two`, `round_robin` 및 `manual`도 지원됩니다. 호환되지 않는 정책을 명시적으로 지정하면 TokenFlash가 설정을 거부합니다.

먼저 서버와 참여하는 모든 워커를 업그레이드하세요. 기존 복제본은 워크로드와 포트를 유지합니다. **모델 다시 시작**으로 복제본을 다시 생성하면 관리형 라우팅이 적용됩니다. 관리형 라우터를 사용하는 다중 랭크 복제본을 새로 만들거나 다시 생성할 때마다 기본 워커에 워크로드 하나와 RAM 2GiB가 추가로 필요합니다.

#### 워커 간 분산 추론(실험적 기능) { #distributed-inference-across-workers-experimental_1 }

TokenFlash에서 여러 워커에 걸쳐 SGLang 분산 추론을 활성화할 수 있습니다.

!!! warning "알려진 제약 사항"

    1. 모든 참여 노드가 Linux를 실행해야 합니다. 이미지와 실행 환경 간에 Python 버전과 NCCL 등의 통신 라이브러리도 호환되어야 합니다.
    2. 모든 노드에서 동일한 경로로 모델 파일에 접근할 수 있어야 합니다. 공유 파일 시스템을 사용하거나 각 노드의 같은 경로에 모델을 다운로드하세요.

자동 스케줄링 후보를 선택할 때는 다음 조건을 고려합니다.

- 참여하는 GPU가 `--mem-fraction-static` 요구 사항(기본값 0.9)을 충족해야 합니다.
- 한 노드 또는 여러 노드에서 GPU를 여러 개 사용하는 경우 실제로 할당할 수 있는 VRAM의 합계가 모델의 요구량을 충족해야 합니다.
- 모델 병렬 처리 요구 사항을 충족해야 합니다. 예를 들어 전체 어텐션 헤드 수가 텐서 병렬 크기로 나누어떨어져야 합니다. 조건을 만족하지 못하는 후보는 제외됩니다.

위 조건을 충족하지 않더라도 설정에서 워커와 GPU를 직접 선택해 모델 인스턴스를 배치할 수 있습니다. 이 경우 리소스 초과 할당 위험에 대한 경고가 표시될 수 있습니다.

#### 확산 모델(실험적 기능) { #diffusion-models-experimental }

SGLang Diffusion은 이미지와 동영상 생성을 가속하기 위해 확산 모델에 특화된 고성능 추론 엔진입니다. SGLang의 병렬 처리와 최적화된 커널을 활용합니다. 아래 자료의 비교 환경에서는 Hugging Face Diffusers 등 주요 기준 구현 대비 최대 1.2배의 생성 속도를 기록했습니다.

자세한 내용은 [SGLang Diffusion](https://lmsys.org/blog/2025-11-07-sglang-diffusion/)을 참고하세요.

#### 기타 고급 기능 { #other-advanced-features }

다음과 같은 고급 기능도 사용할 수 있습니다.

- [추측 디코딩](https://docs.sglang.ai/advanced_features/speculative_decoding.html)
- [계층형 KV 캐시](https://docs.sglang.ai/advanced_features/hicache.html)

사용 방법은 공식 문서를 참고하세요.

### 매개변수 참조 { #parameters-reference_1 }

SGLang이 지원하는 전체 매개변수는 [공식 참조 문서](https://docs.sglang.ai/advanced_features/server_arguments.html)에서 확인하세요.

## MindIE { #mindie }

[MindIE](https://www.hiascend.com/en/software/mindie)는 [Ascend 하드웨어](https://www.hiascend.com/en/hardware/product)에서 실행되는 고성능 추론 서비스입니다.

### 지원 모델 { #supported-models_2 }

MindIE의 지원 모델은 [모델 목록](https://www.hiascend.com/software/mindie/modellist)에서 확인할 수 있습니다.

TokenFlash에서는 [대규모 언어 모델(LLM)](https://www.hiascend.com/software/mindie/modellist)과 [멀티모달 언어 모델(VLM)](https://www.hiascend.com/software/mindie/modellist)을 지원합니다.

_임베딩 모델_ 및 _멀티모달 생성 모델_은 아직 지원하지 않습니다.

### 지원 기능 { #supported-features_2 }

MindIE의 전체 기능은 [기능 개요](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0001.html)에서 확인할 수 있습니다.

현재 TokenFlash는 [양자화](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0279.html), [컨텍스트 크기 확장](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0295.html), [분산 추론](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0296.html), [전문가 혼합(MoE)](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0297.html), [Split Fuse](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0300.html), [추측 디코딩](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0301.html), [다중 토큰 예측](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0500.html), [접두사 캐시](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0302.html), [함수 호출](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0303.html), [멀티모달 이해](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0304.html), [다중 헤드 잠재 어텐션(MLA)](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0305.html), [텐서 병렬 처리](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0511.html), [컨텍스트 병렬 처리](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0508.html), [시퀀스 병렬 처리](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0517.html), [전문가 병렬 처리](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0509.html), [데이터 병렬 처리](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0424.html), [응답 버퍼링(Ascend MindIE 2.0.RC1 이상)](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0425.html) 및 [KV 풀(Ascend MindIE 2.2.RC1 이상)](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0538.html)을 지원합니다.

!!! note

    1. 양자화에는 전용 가중치가 필요하며 모델의 `config.json`도 수정해야 합니다. [공식 가이드](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0279.html)를 따라 적절한 가중치를 준비하세요.

    2. 일부 기능은 함께 사용할 수 없습니다. 예를 들어 접두사 캐시를 활성화하면 컨텍스트 크기 확장을 사용할 수 없습니다.

### 매개변수 참조 { #parameters-reference_2 }

MindIE는 [매개변수](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_service0285.html)와 [환경 변수](https://www.hiascend.com/document/detail/zh/mindie/22RC1/mindiellm/llmdev/mindie_llm0416.html)로 구성할 수 있습니다.

JSON을 직접 편집하지 않고도 설정할 수 있도록 TokenFlash에서 다음 명령줄 매개변수를 제공합니다.

| 매개변수 | 기본값 | 범위 | 적용 범위 | 설명 |
|------------------------------------------------------|---------|--------------------------|----------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--log-level` | 설명 |  | 로그 설정 | MindIE 로그 수준입니다. `Verbose`, `Info`, `Warning`, `Warn`, `Error`, `Debug` 중에서 선택합니다. |
| `--max-link-num` | 1000 | [1, 1000] | 서버 설정 | 동시에 처리할 수 있는 최대 요청 수입니다. |
| `--token-timeout` | 60 | [1, 3600] | 서버 설정 | 토큰 하나를 생성할 때 적용되는 제한 시간(초)입니다. |
| `--e2e-timeout` | 60 | [1, 3600] | 서버 설정 | 요청 수락부터 추론 종료까지의 전체 제한 시간(초)입니다. |
| `--openai-support` | vllm |  | 서버 설정 | OpenAI API 호환 모드입니다. |
| `--kv-pool-config` |  |  | 백엔드 설정 | JSON 형식의 KV 풀 설정입니다. 예를 들어 `{"backend":"<KV pool backend name>", "configPath":"/path/to/your/config/file"}`와 같이 지정합니다. |
| `--max-seq-len` | 8192 | (0, \*) | 모델 배포 설정 | 모델의 컨텍스트 길이입니다. 생략하면 모델 설정에서 가져옵니다. |
| `--max-input-token-len` |  | (0, `--max-seq-len`] | 모델 배포 설정 | 최대 입력 토큰 수입니다. 생략하면 `min(--max-seq-len, --max-prefill-tokens)`에서 가져옵니다. |
| `--truncation` |  |  | 모델 배포 설정 | 입력 토큰 수가 `--max-input-token-len`과 `--max-seq-len` - 1 중 작은 값을 초과하면 해당 길이까지 잘라냅니다. |
| `--cpu-mem-size` | 0 | [0, \*) | 모델 설정 | CPU 스왑 공간 크기(GiB)입니다. `--max-preempt-count`를 지정한 경우에 적용됩니다. |
| `--npu-memory-fraction`(환경 변수 `NPU_MEMORY_FRACTION`) | 0.9 | (0, 1] | 모델 설정 | 모델 실행에 사용할 NPU 메모리의 비율(0~1)입니다. 예를 들어 `0.5`는 메모리 사용률 50%를 의미합니다. |
| `--trust-remote-code` |  |  | 모델 설정 | 모델 로드 시 원격 코드를 신뢰할지 지정합니다. |
| `--models` |  |  | 모델 설정 | JSON 형식의 모델 설정입니다. 전문가 병렬 처리 구현 방식이나 텐서 병렬 처리의 LM 헤드 및 출력 어텐션 분할과 같은 세부 항목을 지정합니다. |
| `--async-scheduler-wait-time` | 120 | [1, 3600] | 모델 설정 | 비동기 스케줄러가 시작될 때까지 대기할 시간(초)입니다. |
| `--cache-block-size` | 128 |  | 스케줄링 설정 | KV 캐시 블록 크기입니다. 2의 거듭제곱이어야 합니다. |
| `--max-prefill-batch-size` | 50 | [1, `--max-batch-size`] | 스케줄링 설정 | 프리필 단계에서 한 배치로 처리할 수 있는 최대 요청 수입니다. `--max-batch-size`보다 작아야 합니다. |
| `--max-prefill-tokens  ` |  | [1, `--max-seq-len`] | 스케줄링 설정 | 각 프리필 단계에서 현재 배치의 전체 입력 토큰 수는 `--max-prefill-tokens`을 초과할 수 없습니다. 기본값은 `--max-seq-len`과 같습니다. |
| `--prefill-time-ms-per-req` | 150 | [0, 1000] | 스케줄링 설정 | 요청당 예상 프리필 시간(ms)입니다. 프리필과 디코드 중 어느 단계를 실행할지 결정하는 데 사용합니다. |
| `--prefill-policy-type` | 0 |  | 스케줄링 설정 | 프리필 단계의 스케줄링 전략입니다.<br> `0` — FCFS(선입선출)<br> `1` — STATE(FCFS와 동일)<br> `2` — PRIORITY(우선순위 큐)<br> `3` — MLFQ(다단계 피드백 큐) |
| `--max-batch-size` | 200 | [1, 5000] | 스케줄링 설정 | 디코드 단계에서 한 배치로 처리할 수 있는 최대 요청 수입니다. |
| `--max-iter-times` |  | [1, `--max-seq-len`] | 스케줄링 설정 | 디코드 단계의 최대 반복 횟수입니다. 기본값은 `--max-seq-len`과 같습니다. |
| `--decode-time-ms-per-req` | 50 | [0, 1000] | 스케줄링 설정 | 요청당 예상 디코드 시간(ms)입니다. 배치를 선택할 때 `--prefill-time-ms-per-req`과 함께 사용합니다. |
| `--decode-policy-type` | 0 |  | 스케줄링 설정 | 디코드 단계의 스케줄링 전략입니다.<br> `0` — FCFS<br> `1` — STATE(선점되었거나 스왑된 요청 우선)<br> `2` — PRIORITY<br> `3` — MLFQ |
| `--max-preempt-count` | 0 | [0, `--max-batch-size`] | 스케줄링 설정 | 디코드 중 허용되는 최대 선점 요청 수입니다. `--max-batch-size`보다 작아야 합니다. |
| `--support-select-batch` |  |  | 스케줄링 설정 | 배치 선택을 활성화합니다. `--prefill-time-ms-per-req` 및 `--decode-time-ms-per-req`에 따라 실행 우선순위를 결정합니다. 명시적으로 비활성화하려면 `--no-support-select-batch`를 사용하세요. |
| `--max-queue-delay-microseconds` | 5000 | [500, 1000000] | 스케줄링 설정 | 큐에서 대기할 수 있는 최대 시간(마이크로초)입니다. |
| `--max-first-token-wait-time` | 2500 | [0, 3600000] | 스케줄링 설정 | 첫 토큰이 생성될 때까지 대기할 최대 시간(밀리초)입니다. |
| `--override-generation-config` |  |  |  | JSON 형식으로 생성 설정을 지정하거나 덮어씁니다. 예를 들어 `{"temperature": 0.5}`와 같이 지정합니다. 이 값은 모델 구조의 `generation_config.json`에 병합됩니다. |
| `--enforce-eager` |  |  |  | 즉시 실행(Eager) 모드로 연산자를 실행합니다. |
| `--no-metrics` |  |  |  | `/metrics` 엔드포인트에서 지표 제공을 비활성화합니다. |
| `--dtype` | auto |  |  | 모델 가중치와 활성화 값의 데이터 유형입니다.<br> `auto` — 모델 설정의 기본 데이터 유형 사용<br> `half`/`float16` — FP16<br> `bfloat16` — BF16<br> `float`/`float32` — FP32 |
| `--rope-scaling` |  |  | 컨텍스트 크기 확장 | JSON 형식의 RoPE 스케일링 설정입니다. 예를 들어 `{"type":"yarn","factor":4.0,"original_max_position_embeddings":32768}`와 같이 지정합니다. 이 값은 모델 구조의 `config.json`에 병합됩니다. |
| `--rope-theta` |  |  | 컨텍스트 크기 확장 | RoPE의 세타 값 설정입니다. 모델 구조의 `config.json`에 병합됩니다. |
| `--enable-split` |  |  | Split Fuse | 청크 단위 프리필과 유사한 Split Fuse를 활성화합니다. 명시적으로 비활성화하려면 `--no-enable-split`를 사용하세요. |
| `--policy-type` | 0 |  | Split Fuse | Split Fuse 전략입니다.<br> `0` — FCFS(먼저 도착한 작업 우선)<br> `4` — SJF(짧은 작업 우선)<br> `5` — LJF(긴 작업 우선)<br> `6` — Skip-Join MLFQ(Skip-Join 방식의 다단계 피드백 큐)<br> `7` — SJF-MLFQ(짧은 작업 우선과 다단계 피드백 큐의 조합) |
| `--split-chunk-tokens` | 512 | [1, 8192] | Split Fuse | Split Fuse에서 한 배치로 처리하는 토큰 수입니다. 16의 배수여야 합니다. |
| `--split-start-batch-size` | 16 | [0, `--max-batch-size`] | Split Fuse | Split Fuse에서 분할을 시작할 배치 크기입니다. |
| `--enable-memory-decoding` |  |  | 추측 디코딩 및 메모리 디코딩 | 메모리 디코딩 기반 추측 기능을 활성화합니다. 명시적으로 비활성화하려면 `--no-enable-memory-decoding`를 사용하세요. |
| `--memory-decoding-length` | 16 | [1, 16] | 추측 디코딩 및 메모리 디코딩 | 메모리 디코딩 기반 추측의 길이입니다. |
| `--memory-decoding-dynamic-algo` |  |  | 추측 디코딩 및 메모리 디코딩 | 메모리 디코딩 기반 추측에 동적 알고리즘을 적용합니다. |
| `--enable-lookahead` |  |  | 추측 디코딩 및 선행 예측 | 선행 예측(Lookahead)을 활성화합니다. 명시적으로 비활성화하려면 `--no-enable-lookahead`를 사용하세요. |
| `--lookahead-level` | 4 | [3, 16] | 추측 디코딩 및 선행 예측 | 선행 예측의 단계 수입니다. |
| `--lookahead-window` | 5 | [1, 16] | 추측 디코딩 및 선행 예측 | 선행 예측의 윈도 크기입니다. |
| `--lookahead-guess-set-size` | 5 | [1, 16] | 추측 디코딩 및 선행 예측 | 선행 예측에 사용할 후보 집합의 크기입니다. |
| `--enable-multi-token-prediction` |  |  | 다중 토큰 예측 | 다중 토큰 예측을 활성화합니다. 명시적으로 비활성화하려면 `--no-enable-multi-token-prediction`을 사용하세요. |
| `--multi-token-prediction-tokens` | 1 | (0, \*) | 다중 토큰 예측 | 한 번에 예측할 토큰 수입니다. `--enable-multi-token-prediction`을 활성화한 경우에만 적용됩니다. |
| `--enable-prefix-caching` |  |  | 접두사 캐시 | 접두사 캐시를 활성화합니다. 명시적으로 비활성화하려면 `--no-enable-prefix-caching`을 사용하세요. |
| `--pipeline-parallel-size`, `-pp` | 1 | (0, \*) | 병렬 처리 | 파이프라인 병렬 그룹 수입니다. |
| `--data-parallel-size`, `-dp` | -1 |  | 병렬 처리 | 어텐션 계층의 데이터 병렬 그룹 수입니다. `-1`은 데이터 병렬 처리를 비활성화합니다. 다른 값은 2의 거듭제곱이어야 합니다. |
| `--context-parallel-size`, `-cp` | -1 |  | 병렬 처리 | 어텐션 계층의 컨텍스트 병렬 그룹 수입니다. `-1`은 컨텍스트 병렬 처리를 비활성화합니다. 다른 값은 2의 거듭제곱이어야 합니다. |
| `--tensor-parallel-size`, `-tp` | -1 |  | 병렬 처리 | 어텐션 계층의 텐서 병렬 그룹 수입니다. `-1`을 지정하면 전체 프로세스 수(world size)를 텐서 병렬 크기로 사용합니다. 다른 값은 2의 거듭제곱이어야 합니다. |
| `--sequence-parallel-size`, `-sp` | -1 | `--tensor-parallel-size` | 병렬 처리 | MLP 계층의 시퀀스 병렬 그룹 수입니다. `-1`은 시퀀스 병렬 처리를 비활성화합니다. 다른 값은 2의 거듭제곱이어야 합니다. |
| `--moe-expert-parallel-size`, `-moe-ep` | -1 |  | 병렬 처리 | 전문가 병렬 그룹 수입니다. `-1`은 MoE 전문가 병렬 처리를 비활성화합니다. 다른 값은 2의 거듭제곱이어야 합니다. |
| `--moe-tensor-parallel-size`, `-moe-tp` | -1 |  | 병렬 처리 | MoE MLP 계층의 텐서 병렬 그룹 수입니다. `-1`을 지정하면 전체 프로세스 수(world size)를 MoE 텐서 병렬 크기로 사용합니다. 다른 값은 2의 거듭제곱이어야 합니다. |
| `--enable-buffer-response` |  |  | 응답 버퍼링 | 응답 버퍼링을 활성화합니다. 명시적으로 비활성화하려면 `--no-enable-buffer-response`를 사용하세요. |
| `--prefill-expected-time-ms` |  |  | 응답 버퍼링 | 첫 토큰을 받기까지의 시간(TTFT)에 대한 서비스 수준 목표(SLO)입니다. 단위는 밀리초입니다. |
| `--decode-expected-time-ms` |  |  | 응답 버퍼링 | 출력 토큰당 소요 시간(TPOT)에 대한 서비스 수준 목표(SLO)입니다. 단위는 밀리초입니다. |

!!! note

    모델을 배포할 때 사용자 지정 환경 변수를 추가할 수 있습니다. 일부 변수는 TokenFlash가 관리하는 설정과 충돌할 수 있습니다.

    충돌이 발생하면 TokenFlash가 해당 변수를 덮어쓰거나 적용을 차단합니다. 모델 인스턴스 로그에서 실제로 적용된 값이 예상과 일치하는지 확인하세요.

## VoxBox { #voxbox }

VoxBox는 음성 합성과 음성 인식 모델 배포를 위한 추론 엔진입니다. OpenAI 오디오 API와 호환되는 API를 제공합니다.

### 지원 모델 { #supported-models_3 }

| 모델 | 유형 | 링크 | 지원 플랫폼 |
| ------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------- |
| Faster-whisper-large-v3 | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-large-v3) | AMD64,ARM64 |
| Faster-whisper-large-v2 | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-large-v2) | AMD64,ARM64 |
| Faster-whisper-large-v1 | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-large-v1) | AMD64,ARM64 |
| Faster-whisper-medium | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-medium) | AMD64,ARM64 |
| Faster-whisper-medium.en | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-medium.en) | AMD64,ARM64 |
| Faster-whisper-small | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-small) | AMD64,ARM64 |
| Faster-whisper-small.en | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-small.en) | AMD64,ARM64 |
| Faster-distil-whisper-large-v3 | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-distil-whisper-large-v3) | AMD64,ARM64 |
| Faster-distil-whisper-large-v2 | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-distil-whisper-large-v2) | AMD64,ARM64 |
| Faster-distil-whisper-medium.en | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-distil-whisper-medium.en) | AMD64,ARM64 |
| Faster-whisper-tiny | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-tiny) | AMD64,ARM64 |
| Faster-whisper-tiny.en | 음성 인식 | [Hugging Face](https://huggingface.co/Systran/faster-whisper-tiny.en) | AMD64,ARM64 |
| CosyVoice-300M-Instruct | 음성 합성 | [Hugging Face](https://huggingface.co/FunAudioLLM/CosyVoice-300M-Instruct) | AMD64 |
| CosyVoice-300M-SFT | 음성 합성 | [Hugging Face](https://huggingface.co/FunAudioLLM/CosyVoice-300M-SFT), [ModelScope](https://modelscope.cn/models/iic/CosyVoice-300M-SFT) | AMD64 |
| CosyVoice-300M | 음성 합성 | [Hugging Face](https://huggingface.co/FunAudioLLM/CosyVoice-300M) | AMD64 |
| CosyVoice-300M-25Hz | 음성 합성 | [ModelScope](https://modelscope.cn/models/iic/CosyVoice-300M-25Hz) | AMD64 |
| CosyVoice2-0.5B | 음성 합성 | [Hugging Face](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B), [ModelScope](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | AMD64 |
| Dia-1.6B | 음성 합성 | [Hugging Face](https://huggingface.co/nari-labs/Dia-1.6B), [ModelScope](https://modelscope.cn/models/nari-labs/Dia-1.6B) | AMD64 |

### 지원 기능 { #supported-features_3 }

#### GPU/CPU 오프로드 허용 { #allow-gpucpu-offloading }

VoxBox는 NVIDIA GPU에 모델을 배포할 수 있습니다. GPU 리소스가 부족하면 자동으로 CPU에 배포합니다.

!!! note "스트리밍 미지원"

    VoxBox는 음성 합성(`/v1/audio/speech`)과 음성 인식(`/v1/audio/transcriptions`)의 스트리밍을 지원하지 않습니다. 스트리밍 오디오 API를 사용하려면 vLLM 호환 오디오 모델을 `vLLM` 백엔드에 배포하세요.
