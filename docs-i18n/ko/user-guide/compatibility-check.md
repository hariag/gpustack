# 호환성 검사 { #compatibility-check }

TokenFlash는 모델 배포 전에 현재 환경과 모델의 호환성을 검사하고 항목별 결과를 제공합니다. 다음 사항을 확인합니다.

## 추론 백엔드 호환성 { #inference-backend-compatibility }

선택한 추론 백엔드가 운영체제, GPU, 아키텍처 등 현재 환경과 호환되는지 확인합니다.

## 모델 호환성 { #model-compatibility }

선택한 추론 백엔드가 모델의 형식과 아키텍처(예: `LlamaForCausalLM`, `Qwen3ForCausalLM`)를 지원하는지 확인합니다. 내장 추론 백엔드와 해당 백엔드가 지원하는 모델을 기준으로 검사합니다. 사용자 지정 백엔드나 사용자 지정 백엔드 버전을 사용하면 이 검사를 건너뜁니다.

## 스케줄링 가능 여부 검사 { #schedulability-check }

사용 가능한 RAM, VRAM 등의 자원과 설정된 스케줄링 규칙을 확인해 현재 환경에 모델을 배치할 수 있는지 평가합니다.

### 스케줄링 규칙 { #scheduling-rules }

워커 선택자, GPU 선택자, 스케줄링 정책을 비롯한 규칙을 바탕으로 현재 환경에 모델을 배치할 수 있는지 판단합니다.

### 자원 검사 { #resource-check }

TokenFlash는 모델 배포에 필요한 자원을 다음 방법으로 추정하고 사용 가능한 자원과 비교해 충분한지 확인합니다.

1. **GGUF 모델**의 경우 GGUF 파서로 필요한 자원을 추정합니다.
2. **그 밖의 모델**은 다음 공식으로 VRAM 사용량을 추정합니다.

$$
\text{VRAM} = \text{WEIGHT\_SIZE} \times 1.2 + \text{FRAMEWORK\_FOOTPRINT}
$$

- `WEIGHT_SIZE`는 모델 가중치의 크기(바이트)입니다.
- `FRAMEWORK_FOOTPRINT`는 프레임워크의 메모리 오버헤드를 나타내는 상수입니다. 예를 들어 vLLM은 CUDA 그래프에 수 GB의 VRAM을 사용할 수 있습니다.
- 1.2배는 경험적으로 추정한 계수입니다. 자세한 내용은 [산정 근거](https://blog.eleuther.ai/transformer-math/#total-inference-memory)를 참고하세요.

이 공식은 대략적인 추정치로, 일반적으로 필요한 VRAM의 하한에 가깝습니다. 모델에 따라 오차가 있을 수 있습니다. 추정치가 실제 요구량과 다르면 워커와 GPU를 직접 선택하거나 백엔드 고급 매개변수를 조정해 세밀하게 배치할 수 있습니다. 예를 들어 vLLM에서는 `--tensor-parallel-size`와 `--pipeline-parallel-size`로 모델의 GPU 할당을 제어할 수 있습니다.

#### 오프로드된 조회 테이블 { #offloaded-lookup-tables }

!!! note

    현재 조회 테이블 자동 추정은 vLLM과 SGLang에서 지원되는 아키텍처, 형식 및 오프로드 설정에만 적용됩니다. 기본 MindIE, 사용자 지정 백엔드, 아직 연동되지 않은 vLLM Ascend 실행 방식은 자동 추정 대상에서 제외됩니다. 자동 추정치가 배포 요건과 맞지 않으면 [사용자 지정 자원 요구 사항](#custom-resource-requirements)에서 조정할 수 있습니다.

Engram, PLE 등 조회 테이블을 CPU 메모리로 오프로드하는 지원 모델의 경우 TokenFlash는 모델 설정과 정밀도 메타데이터로 테이블 크기를 추정합니다. 위 VRAM 공식을 적용하기 전에 `WEIGHT_SIZE`에서 오프로드된 바이트 수를 빼고, 참여 워커마다 로컬 확장 KV 캐시에 쓸 RAM 외에 테이블용 RAM을 추가로 예약합니다.

RAM 추정 시 같은 워커의 데이터 병렬 복제본이 테이블 저장 공간을 공유한다고 가정하며, 병렬 구성에 필요한 별도 사본도 계산에 포함합니다. 여유분은 포함하지 않으므로 실제 메모리 사용량이 더 클 수 있습니다. 테이블 크기나 오프로드 방식을 확인할 수 없으면 전체 가중치를 기준으로 계산한 VRAM 추정치를 유지합니다.

#### 사용자 지정 자원 요구 사항 { #custom-resource-requirements }

자동 추정치가 실제 배포 요건과 다르면 모델의 [자원 요청 환경 변수](../environment-variables.md#model-deployment-configuration)를 사용해 필요한 RAM과 VRAM을 바이트 단위로 지정하세요. RAM을 지정하면 테이블과 로컬 캐시 메모리를 포함한 워커별 총 RAM 추정치를 대체합니다. 지정한 값은 스케줄링에 사용되며 백엔드의 실제 메모리 사용량을 설정하지 않습니다. RAM과 VRAM은 각각 지정할 수 있습니다. 지정하지 않은 자원에는 백엔드별 추정치가 적용됩니다.

예를 들어 워커당 RAM 64GiB와 모델 전체 VRAM 32GiB가 필요하다면 다음 모델 환경 변수를 추가하세요(`1 GiB = 1024^3 bytes`). VRAM 값은 모델이 사용하는 GPU 전체에 필요한 추정량으로, GPU 하나당 예약하는 양과 다릅니다.

```text
TOKENFLASH_MODEL_RAM_CLAIM=68719476736
TOKENFLASH_MODEL_VRAM_CLAIM=34359738368
```
