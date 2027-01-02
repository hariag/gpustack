# LoRA 어댑터로 모델 서비스 제공 { #serving-models-with-lora-adapters }

LoRA(Low-Rank Adaptation)는 작은 어댑터 파일을 불러와 기본 모델을 특정 분야에 맞게 조정하는 매개변수 효율적 미세 조정 기법입니다. 전체 가중치를 다시 학습할 필요가 없습니다.

TokenFlash에서는 배포된 기본 언어 모델 하나에 여러 LoRA 어댑터를 연결할 수 있습니다. 어댑터마다 모델 라우트가 자동으로 생성되므로 호출자는 OpenAI 호환 요청의 `model` 필드에 해당 라우트 이름을 지정해 요청별로 어댑터를 전환할 수 있습니다. 미세 조정한 모델마다 별도의 GPU를 할당할 필요가 없습니다.

이 튜토리얼에서는 vLLM, SGLang 또는 Ascend MindIE 백엔드에서 기본 모델 하나에 여러 LoRA 어댑터를 연결하고 OpenAI 호환 API로 특정 어댑터를 호출하는 방법을 설명합니다.

!!! note

    현재 LoRA는 `vLLM`, `SGLang`, `Ascend MindIE` 백엔드에서만 지원됩니다. 다른 백엔드에서는 `lora_list` 설정이 무시됩니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 사항을 확인합니다.

- TokenFlash가 설치되어 실행 중이어야 합니다.
- GPU가 장착된 Linux 워커 노드가 필요합니다. 여기서 사용하는 기본 모델은 `Qwen3-8B`이므로 8B 모델을 서비스할 수 있는 GPU 메모리(예를 들어 24GB 이상)를 확보하세요. 두 어댑터가 같은 인스턴스를 공유하므로 추가로 필요한 메모리는 비교적 적습니다.
- 모델과 어댑터 파일을 다운로드할 수 있도록 Hugging Face에 접근할 수 있어야 합니다.

이 예시에서는 기본 모델 하나에 LoRA 어댑터 **두 개**를 연결한 다음 요청마다 다른 어댑터를 선택해 봅니다. 설정은 다음과 같습니다.

| 항목 | 예시 설정값 |
| --- | --- |
| 모델 소스 | `Hugging Face` |
| 백엔드 | `vLLM` |
| 기본 모델 | `Qwen/Qwen3-8B` |
| LoRA 어댑터 1 | `AMaslovskyi/qwen-devops-foundation-lora`(이름은 `devops`) |
| LoRA 어댑터 2 | `XinyuanWang/qwen3-8b-medical-lora`(이름은 `medical`) |

두 어댑터 모두 `Qwen/Qwen3-8B`을 기본 모델로 지정합니다. 하나의 배포에 연결하는 모든 어댑터는 반드시 같은 기본 모델을 사용해야 합니다.

!!! tip

    예시를 완료한 뒤 모델 소스를 `ModelScope` 또는 **로컬 경로**로, 백엔드를 `SGLang` 또는 `Ascend MindIE`로 변경하여 보유한 기본 모델과 어댑터를 사용해 보세요. 백엔드별 차이는 [백엔드 호환성 및 제한 사항](#backend-compatibility-limits)을 참조하세요.

## 1단계. LoRA 어댑터와 함께 기본 모델 배포 { #step-1-deploy-the-base-model-with-lora-adapters }

1. **모델 배포** 페이지에서 **모델 배포**를 클릭하고 모델 소스로 `Hugging Face`를 선택합니다.
2. 검색창에 `Qwen/Qwen3-8B`을 입력하고 검색 결과에서 해당 모델을 선택합니다.
3. 백엔드를 `vLLM`으로 설정합니다.
4. **고급** 섹션을 펼치고 **LoRA 어댑터** 항목을 찾아 **첫 번째** 어댑터를 추가합니다.

      - 어댑터 드롭다운에 `AMaslovskyi/qwen-devops-foundation-lora`을 입력하고 검색 결과에서 선택합니다.
      - **LoRA 이름** 필드에 `devops`를 입력합니다.

5. 추가 버튼을 클릭하고 **두 번째** 어댑터를 설정합니다.

      - 어댑터 드롭다운에 `XinyuanWang/qwen3-8b-medical-lora`을 입력하고 검색 결과에서 선택합니다.
      - **LoRA 이름** 필드에 `medical`를 입력합니다.

6. **저장**을 클릭해 배포를 완료합니다.

![배포 양식의 LoRA 어댑터 섹션에 어댑터 두 개를 추가한 화면](../assets/tutorials/serving-with-lora-adapters/1-deployment-lora-form.png)

!!! note

    기본 모델 이름을 앞에 붙이지 말고 어댑터 이름(`devops`, `medical`)만 입력하세요. TokenFlash가 전체 식별자(`qwen3-8b:devops`, `qwen3-8b:medical`)를 자동으로 생성합니다. 이 식별자는 각 어댑터를 호출할 때 사용하는 모델 라우트 이름이기도 합니다([2단계](#step-2-invoke-a-lora-adapter) 참조).

!!! tip

    각 어댑터의 **LoRA 이름**은 고유해야 합니다. 더 추가하려면 같은 절차를 반복하세요. 원하는 어댑터가 목록에 없다면 먼저 Hugging Face나 ModelScope에서 해당 저장소가 실제로 LoRA 어댑터를 제공하는지 확인하고 전체 저장소 ID를 검색창에 붙여 넣어 선택합니다.

## 2단계. LoRA 어댑터 호출 { #step-2-invoke-a-lora-adapter }

배포가 끝나면 TokenFlash가 어댑터별로 `<base-model-name>:<adapter-name>` 형식의 모델 라우트를 만듭니다. 이 예시에서는 기본 모델 `qwen3-8b`와 어댑터 `qwen3-8b:devops`, `qwen3-8b:medical`에 해당하는 라우트가 총 세 개 생성됩니다. **모델 라우트** 페이지에서 기본 모델 라우트와 함께 표시되며 어댑터 라우트에는 `LoRA` 배지가 붙습니다.

각 LoRA 라우트는 기본 모델과 같은 조직에 속합니다. `default` 이외의 조직에서는 다른 모델 라우트와 마찬가지로 이름 앞에 조직 접두사를 붙여 호출합니다(예시로 `team-a/qwen3-8b:devops`).

| 모델 라우트 | 대상 | 가중치 |
| --- | --- | ---: |
| `qwen3-8b` | `qwen3-8b` | 100 |
| `qwen3-8b:medical` | `qwen3-8b` + LoRA `medical` | 100 |
| `qwen3-8b:devops` | `qwen3-8b` + LoRA `devops` | 100 |

**체험 센터**의 모델 선택 목록에는 기본 모델과 각 LoRA 어댑터가 표시됩니다. 다른 어댑터를 선택하면 해당 어댑터로 요청이 전달됩니다. OpenAI 호환 API에서는 `model` 필드에 기본 모델 이름이나 어댑터 라우트 이름을 지정합니다. 모든 어댑터가 동일한 GPU 인스턴스를 공유하므로 모델 전체를 교체할 때보다 전환 비용이 적습니다.

![체험 센터의 모델 목록에 표시된 기본 모델과 LoRA 어댑터 두 개](../assets/tutorials/serving-with-lora-adapters/2-playground-model-list.png)

`model` 필드만 바꾸면 같은 프롬프트를 서로 다른 어댑터에 보낼 수 있습니다. 먼저 DevOps 어댑터에 Kubernetes 관련 질문을 보냅니다.

```bash
curl http://<your-tokenflash-server>/v1/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3-8b:devops",
    "messages": [{"role": "user", "content": "How do I debug a CrashLoopBackOff pod?"}]
  }'
```

다음은 `model` 값으로 의료용 어댑터를 선택해 임상 관련 질문을 보내는 예시입니다.

```bash
curl http://<your-tokenflash-server>/v1/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3-8b:medical",
    "messages": [{"role": "user", "content": "What are the first-line treatments for type 2 diabetes?"}]
  }'
```

`<your-tokenflash-server>`를 서버 주소로 바꾸고 `<your-api-key>`에는 **API 키** 페이지에서 생성한 API 키를 입력하세요. `"model": "qwen3-8b"`를 지정하면 어댑터를 적용하지 않은 기본 모델이 요청을 처리합니다.

!!! note "이전 버전에서 업그레이드하는 경우"

    `default` 이외의 조직에 속한 배포의 기존 LoRA 라우트는 업그레이드 후 해당 배포의 조직으로 이동합니다. 이동한 라우트는 `<organization-name>/<base-model-name>:<adapter-name>` 형식(예시로 `team-a/qwen3-8b:devops`)으로 호출해야 합니다. 접두사가 없는 `<base-model-name>:<adapter-name>`만으로는 접근할 수 없습니다.

    라우트에 해당 배포 이외의 대상이 있거나 배포가 속한 조직에 같은 이름의 라우트가 있으면 라우트가 이동하지 않으며 기존 이름을 그대로 사용합니다. 이름이 충돌하면 로그에 `LoRA model route <id> ('<route-name>') keeps its current owner` 경고가 기록됩니다.

    클라이언트 설정을 바꾸기 전에 업그레이드 로그에서 이 경고를 확인하고 배포가 속한 조직의 **모델 라우트** 페이지에서 라우트를 찾습니다. 이동한 라우트에 대해서만 클라이언트에 조직 접두사를 포함한 이름을 지정하세요. 업그레이드 시 API 키 설정은 변경되지 않습니다. **지정한 모델** 목록으로 접근을 제한한 키에 기존 이름이 남아 있으면 접두사를 포함한 이름으로 교체해야 계속 해당 어댑터를 호출할 수 있습니다.

## 3단계. LoRA 어댑터 관리 { #step-3-manage-lora-adapters }

배포를 만든 후에도 LoRA 설정을 변경할 수 있습니다.

- **어댑터 추가** 배포된 모델을 편집하고 저장합니다. 이미 `Running` 상태인 인스턴스는 다시 시작해야 새 어댑터가 연결되고 요청을 처리할 수 있습니다.
- **어댑터 제거** 배포된 모델에서 해당 항목을 삭제합니다. `Running` 상태인 인스턴스 중 해당 어댑터를 사용하는 인스턴스가 더 이상 없으면 TokenFlash가 연결된 모델 라우트를 자동으로 삭제합니다.
- **이름 충돌** 모델 라우트 이름은 조직 내에서 고유해야 합니다. 같은 조직에서 서로 다른 기본 모델에 추가한 어댑터가 동일한 라우트 이름을 생성하면 충돌 오류가 발생하고 설정이 저장되지 않습니다. 한쪽 어댑터의 이름을 변경하세요. 서로 다른 조직에서는 같은 기본 모델 이름과 어댑터 이름을 사용할 수 있습니다.


## 백엔드 호환성 및 제한 사항 { #backend-compatibility-limits }

추론 백엔드에 따라 LoRA 지원 범위가 다릅니다.

| 백엔드 | LoRA 시작 인수 및 설정 | 주요 제한 사항 |
| --- | --- | --- |
| `vLLM` | `--enable-lora`, `--max-loras`, `--lora-modules` | `--max-loras` 값은 `lora_list`에 포함된 항목 수에 맞춰 자동 설정됩니다. 기본 모델이 시작되면 어댑터 수가 고정되므로 수를 변경하려면 인스턴스를 다시 시작해야 합니다. |
| `SGLang` | `--enable-lora`, `--lora-paths name=path`, `--max-loras-per-batch` | 한 배치에서 동시에 활성화할 수 있는 LoRA 수는 `--max-loras-per-batch`로 제한됩니다. |
| `Ascend MindIE` | 설정 파일의 `maxLoras`, `maxLoraRank`, `LoraModules` | `maxLoraRank`의 기본값은 64입니다. 이보다 랭크가 높은 어댑터는 시작할 수 없습니다. `maxLoras=0`이면 연결한 어댑터 수에 맞춰 자동으로 설정됩니다. |

TokenFlash가 이 매개변수를 자동으로 설정하므로 일반적으로 **백엔드 매개변수**에 다시 입력할 필요가 없습니다. `maxLoraRank` 값을 높이는 등 기본값을 변경해야 할 때만 **고급** → **백엔드 매개변수**에 해당 옵션을 추가하세요.

자세한 설정과 제한 사항은 각 백엔드의 공식 문서를 참조하세요.

- vLLM의 [LoRA 어댑터](https://docs.vllm.ai/en/stable/features/lora/)
- SGLang의 [LoRA 서비스](https://docs.sglang.ai/backend/lora.html)
- Ascend MindIE의 [Multi-LoRA(중국어로만 제공)](https://www.hiascend.com/document/detail/zh/mindie/300/mindiellm/llmdev/user_guide/feature/multi_lora.md)
