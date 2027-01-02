# 모델 카탈로그 { #model-catalog }

모델 카탈로그에는 TokenFlash에 맞게 조정된 모델이 정리되어 있습니다.

## 모델 찾아보기 { #browse-models }

**모델 카탈로그** 페이지에서 모델 카탈로그를 열고 이름과 범주로 모델을 필터링할 수 있습니다. 다음은 모델 카탈로그 화면입니다.

![모델 카탈로그](../assets/model-catalog.png)

## 카탈로그에서 모델 배포 { #deploy-a-model-from-the-catalog }

모델 카탈로그에서 모델 카드를 클릭하면 배포 설정 화면이 열립니다. 설정을 검토하고 필요에 맞게 조정한 뒤 **저장** 버튼을 클릭해 배포하세요.

## 모델 카탈로그 사용자 지정 { #customize-model-catalog }

TokenFlash 서버 설정의 `--model-catalog-file` 플래그로 YAML 파일을 지정하면 모델 카탈로그를 직접 구성할 수 있습니다. 로컬 파일 경로 또는 URL을 지정하세요. 스키마는 내장 모델 카탈로그 파일 `tokenflash/assets/model-catalog.yaml`을 참고하세요.

서버를 다시 시작하지 않고 카탈로그를 변경하려면 카탈로그 소스를 설정하세요. 직접 지정한 문서가 패키지에 포함된 카탈로그를 대체합니다. 설정 패널에서 기존 카탈로그를 받아 편집할 수도 있습니다. [OTA 콘텐츠 업데이트](ota-content-updates.md)를 참고하세요.

플랫폼 카탈로그에 항목을 추가하려면 문서에 `include_platform_entries: true`를 설정하세요. 문서의 모델 세트, 드래프트 모델 및 레시피가 이름을 기준으로 공식 카탈로그와 병합됩니다. 공식 카탈로그를 아직 받지 않았다면 패키지에 포함된 카탈로그를 사용합니다. 공식 항목은 계속 업데이트됩니다. 이름이 같은 모델 세트는 사양을 합치고, 이름이 같은 드래프트 모델이나 레시피는 사용자가 정의한 항목을 사용합니다.

다음은 사용자 지정 모델 카탈로그 YAML 파일의 예입니다.

```yaml
draft_models:
- name: Qwen3-8B-EAGLE3
  algorithm: eagle3
  source: huggingface
  huggingface_repo_id: Tengyunw/qwen3_8b_eagle3
model_sets:
- name: Deepseek R1 0528
  description: DeepSeek-R1-0528 is a minor version of the DeepSeek R1 model that features enhanced reasoning depth and inference capabilities. These improvements are achieved through increased computational resources and algorithmic optimizations applied during post-training. The model delivers strong performance across a range of benchmark evaluations, including mathematics, programming, and general logic, with overall capabilities approaching those of leading models such as O3 and Gemini 2.5 Pro.
  home: https://www.deepseek.com
  icon: /static/catalog_icons/deepseek.png
  categories:
    - llm
  capabilities:
    - context/128K
  size: 671
  licenses:
    - mit
  release_date: "2025-05-28"
  specs:
    - mode: throughput
      quantization: FP8
      gpu_filters:
        vendor: nvidia
        compute_capability: ">=9.0" # Hopper or later
      source: huggingface
      huggingface_repo_id: deepseek-ai/DeepSeek-R1-0528
      backend: SGLang
      backend_parameters:
        - --enable-dp-attention
        - --context-length=32768
    - mode: standard
      quantization: FP8
      source: huggingface
      huggingface_repo_id: deepseek-ai/DeepSeek-R1-0528
      backend: vLLM
      backend_parameters:
        - --max-model-len=32768
```

### 폐쇄망에서 모델 카탈로그 사용 { #using-model-catalog-in-air-gapped-environments }

내장 모델 카탈로그는 Hugging Face 또는 ModelScope에서 모델을 가져옵니다. 인터넷에 연결되지 않은 폐쇄망에서 TokenFlash를 사용한다면 다음 예시처럼 로컬 경로를 모델 소스로 설정할 수 있습니다.

```yaml
model_sets:
- name: Deepseek R1 0528
  description: DeepSeek-R1-0528 is a minor version of the DeepSeek R1 model that features enhanced reasoning depth and inference capabilities. These improvements are achieved through increased computational resources and algorithmic optimizations applied during post-training. The model delivers strong performance across a range of benchmark evaluations, including mathematics, programming, and general logic, with overall capabilities approaching those of leading models such as O3 and Gemini 2.5 Pro.
  home: https://www.deepseek.com
  icon: /static/catalog_icons/deepseek.png
  categories:
    - llm
  capabilities:
    - context/128K
  size: 671
  licenses:
    - mit
  release_date: "2025-05-28"
  specs:
    - mode: throughput
      quantization: FP8
      gpu_filters:
        vendor: nvidia
        compute_capability: ">=9.0" # Hopper or later
      source: local_path
      local_path: /path/to/DeepSeek-R1-0528
      backend: SGLang
      backend_parameters:
        - --enable-dp-attention
        - --context-length=32768
    - mode: standard
      quantization: FP8
      source: local_path
      # assuming you have /path/to/DeepSeek-R1-0528 directory
      local_path: /path/to/DeepSeek-R1-0528
      backend: vLLM
      backend_parameters:
        - --max-model-len=32768
```

### 배포 레시피 { #deployment-recipes }

배포 레시피는 카탈로그 자체의 사양과 함께 모델 배포 양식에서 선택할 수 있는 구성입니다. vLLM Recipes와 SGLang Cookbook에서 가져오며 대상 백엔드, 버전, 매개변수, 하드웨어를 담고 있습니다. 패키지에 포함된 카탈로그와 공식 카탈로그에는 각각 함께 배포되는 레시피 문서(`tokenflash/assets/model-recipes.yaml`)가 있습니다. 공식 레시피는 공식 카탈로그와 별도로 업데이트됩니다.

이미지, 동영상, 음성 합성 모델은 같은 사이트의 vLLM-Omni 레시피에서 가져옵니다. 텍스트로 동영상 생성 등 레시피에 정의된 작업별로 지원 하드웨어마다 구성이 하나씩 만들어지며 구성 제목 끝에는 작업 이름이 붙습니다. 같은 명령으로 처리하는 작업은 하나의 구성으로 묶입니다. 하드웨어가 지정되지 않은 레시피는 모든 하드웨어에서 선택할 수 있으며 클러스터에서 GPU 메모리가 가장 큰 워커가 원본 레시피의 메모리 요구 사항을 충족하면 사용할 수 있습니다.

이러한 구성에는 vLLM-Omni가 포함된 vLLM 버전이 필요합니다. 모델 전용으로 빌드한 이미지가 필요한 구성이나 `--num-gpus`에 지정된 GPU 수가 병렬 처리 플래그 값의 곱보다 큰 구성은 제외됩니다. TokenFlash는 병렬 처리 플래그 값의 곱만큼 GPU를 할당합니다.

직접 관리하는 카탈로그에서는 `recipes`에 이 문서의 스키마를 따르는 레시피를 나열할 수 있습니다.

```yaml
recipes:
- name: org/My-Model
  title: My-Model
  models:
  - repo_id: org/My-Model
  variants:
  - name: vllm:h200:tp
    backend: vLLM
    backend_version: ">=0.30.0"
    repo_id: org/My-Model
    quantization: bf16
    mode: latency
    strategy: single_node_tp
    strategy_label: Tensor Parallel
    hardware:
      id: h200
      label: H200
      vendor: nvidia
      gpu_names: ["H200*"]
      gpu_count: 8
    backend_parameters:
    - --tensor-parallel-size=8
    origin:
      source: my-team
model_sets:
- name: ...
```

레시피를 포함한 카탈로그 중 사용자 지정 카탈로그, 공식 카탈로그, 패키지에 포함된 카탈로그 순으로 우선합니다. `recipes`를 생략하면 공식 또는 패키지 레시피가 유지됩니다. `recipes: []`를 명시하면 `include_platform_entries`가 활성화된 경우를 제외하고 기존 레시피가 비활성화됩니다. 직접 레시피를 나열하면 기존 레시피를 대체합니다. `include_platform_entries: true`를 설정하면 기존 레시피에 추가됩니다.

레시피에 지정할 수 있는 필드는 [모델 카탈로그 스키마](#model-catalog-schema)를 참고하세요.

모델 배포 양식과 카탈로그 배포 패널의 **레시피** 필드에서 모델별 구성을 이름으로 선택할 수 있습니다. 이름에는 체크포인트, 대상 하드웨어, 백엔드, 최적화 목표가 포함되고 vLLM 구성에는 모델 배치 방식도 표시됩니다. 예를 들어 **DeepSeek-R1 · H200×8 · vLLM · 처리량 우선 · DEP** 또는 **DeepSeek-R1 · H200×8× 노드 2개 · vLLM · 운영 환경용 · PD**와 같이 표시됩니다.

클러스터에 맞는 구성이 먼저 나열되며 다른 하드웨어용 구성은 목록을 펼치면 볼 수 있습니다. 각 목록에서는 해당 모델 전용 구성이 모든 모델에 적용할 수 있는 구성보다 먼저 표시됩니다. 새 배포에서 일치하는 레시피가 하나뿐이면 자동으로 적용할 수 있습니다. 복제하거나 편집할 때는 기존 값이 유지됩니다. 여러 모델이 일치하면 레시피를 직접 선택하세요.

목록은 클러스터 적합도를 기준으로 정렬됩니다. 적합도가 같으면 사용자 지정 구성이 플랫폼 구성보다 우선하며, 워커 한 대에서 실행되는 구성이 여러 워커를 사용하거나 프리필과 디코딩을 분리하는 구성보다 우선합니다. 카탈로그 카드에서 배포하면 해당 카드의 체크포인트가 같은 레시피의 다른 체크포인트보다 우선합니다.

필드 옆의 **레시피 빌더**를 열면 백엔드, 하드웨어, 체크포인트, 전략을 차례로 선택하고 기능을 켜거나 끄고 세부 설정을 조정하며 매개변수를 미리 볼 수 있습니다. 여기서 수정한 구성은 *조정됨*으로 표시됩니다.

레시피의 추측 디코딩 설정은 양식의 **추측 디코딩** 영역에 반영됩니다. TokenFlash가 모델과 함께 드래프트 모델을 다운로드하며, ModelScope에서 배포하면 드래프트 모델도 ModelScope에서 가져옵니다. 이 설정도 다른 설정처럼 변경할 수 있습니다. 전용 필드가 없는 옵션(예: vLLM의 `draft_sample_method`)은 `--speculative-config.<key>=<value>` 형식의 매개변수로 유지합니다. TokenFlash는 두 설정을 하나로 병합해 vLLM에 전달하며 키가 중복될 때는 매개변수가 우선합니다. 로컬 경로에서 배포할 때 저장소 이름으로 지정한 드래프트 모델은 카탈로그의 모델 허브에서 가져옵니다. 서버가 Hugging Face에 접근할 수 있으면 Hugging Face를, 그렇지 않으면 ModelScope를 사용합니다.

관리자와 조직 소유자는 문서를 직접 작성하지 않고도 **모델 카탈로그** 페이지에서 레시피를 관리할 수 있습니다. **레시피**로 전환하면 각 행에 구성 하나와 해당 모델이 표시됩니다. 목록에서 바로 배포하거나, 특정 모델 전용 또는 모든 모델에 공통으로 적용할 구성을 추가하거나, 기존 구성을 복제해 새 구성을 만들 수 있습니다. 직접 추가한 구성은 편집하거나 삭제할 수 있습니다.

구성의 **표시 이름** 앞부분은 아래에서 선택한 모델, 하드웨어, 백엔드로 채워집니다. 뒷부분에는 원하는 이름을 입력하세요(예: `Qwen3-8B · H200×1 · vLLM · long-context`). 레시피 목록과 배포 양식의 **레시피** 필드에서 이 이름으로 표시됩니다. 복제 시에는 원래 이름에 `-copy`를 붙인 이름이 제안됩니다.

모든 모델에 공통으로 적용하는 구성에는 체크포인트를 지정하지 않습니다. 이름이 **모든 모델**로 시작하고 **레시피** 필드에서는 해당 모델 전용 구성 다음에 표시됩니다. **레시피 빌더**의 모델 목록에서도 해당 모델의 레시피와 함께 **모든 모델**로 표시됩니다. 이 구성을 선택하면 백엔드, 버전, 매개변수, 환경 변수가 설정되며 모델은 배포할 때 선택한 값이 유지됩니다.

배포 작업 메뉴에서 **레시피로 저장**을 선택하면 백엔드, 버전, 매개변수, 사용 중인 GPU가 자동으로 입력됩니다. 저장소가 없는 모델이거나 폐쇄망 등에서 클러스터가 모델 허브에 접근할 수 없다면 소스를 **로컬 경로**로 선택하고 서버 또는 워커에 모델을 저장한 디렉터리를 입력하세요. 이 디렉터리의 `config.json`으로 모델을 식별하므로 로컬 경로에서 모델을 배포할 때도 구성을 선택할 수 있습니다. 로컬 경로에서 배포한 모델을 레시피로 저장하면 이 정보가 자동 입력됩니다.

이렇게 추가한 구성은 모든 카탈로그 구성보다 우선하며 사용자 지정으로 표시됩니다. 조직 소유자가 추가한 구성은 해당 조직에 속합니다. 그 조직의 구성원만 **레시피** 목록, 배포 양식, 카탈로그 카드에서 플랫폼 레시피와 함께 볼 수 있습니다. 다른 조직의 구성은 표시되지 않습니다. 관리자가 조직을 선택하지 않고 추가한 플랫폼 구성은 모든 조직에 표시됩니다. 관리자는 **전체**에서 플랫폼 구성을 관리하고 조직으로 전환해 해당 조직의 구성을 관리합니다.

저장하기 전에 매개변수와 환경 변수에 자격 증명이 있는지 확인하세요. **배포 환경 변수 가져오기**를 선택한 경우에만 환경 변수가 초안에 추가됩니다. 이 경우에도 `HF_TOKEN`처럼 자격 증명에 흔히 사용하는 이름의 변수는 TokenFlash에서 제외합니다.

**모델 이름**으로 새 구성이 속할 모델을 지정합니다. 기존 이름을 입력하면 해당 모델의 레시피에 추가되고 새 이름을 입력하면 새 모델로 등록됩니다. 사용자 지정 구성만 있는 모델은 아이콘과 출시일 정보가 없어 **레시피** 목록에만 표시됩니다. 카탈로그 소스를 통해 모델을 추가하면 **모델 카탈로그** 카드가 생성되고 기존 구성도 카드에 추가됩니다.

체크포인트가 이미 레시피에 등록되어 있으면 해당 모델 이름이 자동으로 채워집니다. 예를 들어 `Qwen/Qwen3-8B-FP8`라면 Qwen3-8B가 입력됩니다. 일치하는 레시피가 없으면 체크포인트의 이름을 사용합니다. 미세 조정의 기반 모델처럼 구조가 같은 모델은 후보로만 제안합니다. `config.json`만으로는 원본 모델과 그 모델에서 파생된 재순위화 모델을 구분할 수 없기 때문입니다. 레시피에 등록된 체크포인트를 배포할 때는 해당 체크포인트용 구성이 먼저 표시되고 이어서 같은 저장 방식(예: 비양자화)을 사용하는 다른 체크포인트용 구성이 표시됩니다.

**레시피** 목록에서는 모든 열을 기준으로 정렬할 수 있고 출처, 백엔드, **GPU 공급업체**로 필터링할 수 있습니다. 구성을 다른 설치 환경으로 옮기거나 버전 관리하려면 여러 구성을 선택한 뒤 **YAML 내보내기**를 클릭하거나 개별 구성의 작업 메뉴에서 같은 항목을 선택하세요. 위 형식의 레시피 문서에 체크포인트, 사용 기능, 전략이 함께 저장됩니다.

관리자와 조직 소유자는 **YAML 가져오기**로 문서의 구성을 사용자 지정 구성으로 추가할 수 있습니다. 조직 소유자가 가져온 구성은 해당 조직에 속합니다. 각 구성은 `name`이 가리키는 사용자 지정 레시피에 추가됩니다. 같은 이름의 구성이 있으면 기존 구성을 대체합니다. 저장 전에 문서 전체를 검증합니다.

내장 구성과 원본 레시피의 구성은 내보낼 때 이름이 유지되므로 그대로 가져오면 같은 레시피에서 원래 구성을 대체합니다. 두 구성을 함께 유지하려면 파일에서 이름을 바꾼 뒤 가져오세요. API에서는 `POST /v2/recipes/export`와 `POST /v2/custom-recipes/import`로 같은 작업을 수행할 수 있습니다.

API 클라이언트는 `GET /v2/model-sets`로 숫자 ID가 있는 카탈로그 항목을 가져옵니다. 레시피 전용 카드도 포함하려면 `include_recipes=true`를 추가하세요. 식별, 상세 조회, 평가 및 렌더링에는 동일한 `cluster_id`를 사용하세요. 변경 사항을 감지하려면 렌더링할 때 상세 응답의 `revision`을 보내세요. 구성을 하나 추가하려면 `POST /v2/custom-recipes/variants`를 사용합니다. 사용자 지정 문서를 갱신하거나 삭제할 때는 정수형 쿼리 매개변수 `revision`이 필요합니다. 이전 버전으로 쓰기를 시도하거나 중복된 구성을 추가하면 HTTP 409가 반환됩니다. 문서를 다시 조회한 뒤 재시도하세요.

### 모델 카탈로그 스키마 { #model-catalog-schema }

모델 카탈로그 YAML 파일은 다음 항목으로 구성됩니다.

- `draft_models`는 추측 디코딩에 사용할 드래프트 모델 목록입니다.
- `model_sets`는 테스트와 최적화를 마친 모델 세트 목록입니다.
- `recipes`는 사용자 지정 배포 레시피로 선택 사항입니다. [배포 레시피](#deployment-recipes)를 참고하세요.
- `include_platform_entries`는 선택 사항입니다. `true`로 설정하면 플랫폼 카탈로그에 문서의 항목을 추가합니다. [모델 카탈로그 사용자 지정](#customize-model-catalog)을 참고하세요.

각 드래프트 모델에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
|---------------------|---------------|-------------------------------------------------------------------------------------------------|
| name | string | 드래프트 모델 이름입니다. |
| algorithm | string | 드래프트 모델의 추측 디코딩 알고리즘입니다. 패키지에 포함된 드래프트 모델 항목은 eagle3를 사용합니다. 배포할 때 사용할 수 있는 알고리즘은 추론 엔진과 대상 모델에 따라 달라집니다. |
| source | string | 모델 소스입니다(예: huggingface, model_scope). |
| huggingface_repo_id | string | source가 huggingface인 경우 모델의 Hugging Face 저장소 ID입니다. |
| model_scope_model_id | string | source가 model_scope인 경우 모델의 ModelScope 저장소 ID입니다. |

각 모델 세트에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
| ------------ | ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| name | string | 모델 이름입니다. |
| description | string | 모델에 대한 간단한 설명입니다. |
| home | string | 모델 홈페이지 URL입니다. |
| icon | string | 모델 아이콘 URL입니다. |
| categories | list of str | 모델이 속한 범주 목록입니다. |
| capabilities | list of str | 모델이 지원하는 기능 목록입니다. |
| size | float | 모델의 총 매개변수 수입니다. size_unit으로 단위를 지정하고 소수도 사용할 수 있습니다. |
| size_unit | string | 총 매개변수 수의 단위입니다. M은 백만, B는 십억, T는 조 단위이며 생략하면 카탈로그에 B 단위로 표시됩니다. |
| activated_size | float | 선택 사항입니다. 활성 매개변수 수는 size_unit과 관계없이 십억(B) 단위로 지정합니다. 총 1.6T 중 49B가 활성화되는 모델은 size에 1.6, size_unit에 T, activated_size에 49를 입력하세요. |
| licenses | list of str | 모델의 라이선스 목록입니다. |
| release_date | string | YYYY-MM-DD 형식의 모델 출시일입니다. |
| experimental | boolean | 선택 사항입니다. `true`로 설정하면 카탈로그 항목에 실험적 기능 배지가 표시됩니다. `false` 또는 `null`로 지정하거나 필드를 생략하면 배지가 숨겨집니다. 화면 표시에만 사용됩니다. |
| specs | list of spec | 모델의 배포 사양 목록입니다. |


각 배포 사양에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
|---------------------|---------------|-------------------------------------------------------------------------------------------------|
| mode | string | TokenFlash는 처리량, 지연 시간 등 목표에 맞춘 최적화 모드와 표준 모드를 제공합니다. 필요에 따라 모드를 직접 정의할 수도 있습니다. |
| quantization | string | 양자화 유형입니다(예: FP16, FP8, INT8). |
| gpu_filters | dict | 호환되는 GPU를 지정하는 필터입니다. |

배포 사양의 나머지 필드는 모델 API와 유사합니다. 자세한 내용은 [API 참조](../api-reference.md)를 확인하세요.

각 레시피에는 다음 필드가 있습니다. *자동 생성*으로 표시된 필드는 레시피를 동기화할 때 생성되므로 직접 작성하는 레시피에서는 생략할 수 있습니다.

| 필드 | 유형 | 설명 |
|----------------|--------------------|-------------|
| name | string | 모델 저장소입니다(예: `Qwen/Qwen3-8B`). 레시피마다 고유해야 합니다. |
| title | string | 표시 이름입니다. |
| description | string | 선택 사항입니다. 간단한 설명입니다. |
| categories | list of str | 선택 사항입니다. 모델 세트와 동일합니다(예: `llm`). |
| models | list of model | 각 구성이 배포하는 체크포인트입니다. 배포에 지정한 모델을 이 목록과 대조합니다. |
| variants | list of variant | 배포할 수 있는 구성입니다. |
| features | list of feature | 선택 사항입니다. 배포할 때 켜거나 끌 수 있는 구성 요소입니다. |
| strategies | map of str to str | 선택 사항입니다. 각 구성에서 사용하는 전략 ID와 해당 전략의 설명입니다. |
| notes | list of note | 선택 사항입니다. 레시피와 함께 표시할 메모로 `title`, `body`, 적용 대상의 `hardware` ID 및 `backend`를 지정합니다. |
| upstream | list of source | 선택 사항입니다. 레시피의 출처로 표시할 원본 페이지 정보(`source`, `url`)입니다. |
| icon, home, licenses, size, activated_size, size_unit, capabilities |  | 모델 세트에 포함되지 않은 모델의 카탈로그 카드에 표시할 정보입니다. 모델 세트와 형식이 같으며 선택 사항입니다. |
| modelscope_ids | map of str to str | *자동 생성* 레시피에서 배포하거나 다운로드하는 각 Hugging Face 저장소에 대응하는 ModelScope ID입니다. ModelScope에만 접근할 수 있는 클러스터에서는 이 ID로 배포합니다. |
| first_synced_at, model_created_at | date | *자동 생성* 동기화를 통해 레시피를 처음 가져온 날짜와 저장소가 생성된 날짜입니다. |

레시피의 각 모델에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
|------------------|--------|-------------|
| repo_id | string | 체크포인트의 저장소입니다. 로컬 사본으로만 식별할 수 있는 경우 해당 사본이 있는 디렉터리를 지정합니다. |
| local_path | string | 사용자 지정 레시피의 선택 항목입니다. 서버나 워커에서 체크포인트 사본이 있는 디렉터리입니다. 인터넷에 연결되지 않은 클러스터에서는 허브 대신 이 디렉터리에서 `config.json`을 읽습니다. |
| fingerprint | string | *자동 생성* `config.json`의 아키텍처 및 크기 필드로 계산한 해시입니다. 로컬 사본, 미세 조정된 모델, 다른 게시자가 양자화한 모델을 같은 모델로 식별할 때 사용합니다. |
| quantization_key | string | *자동 생성* 가중치의 저장 형식입니다. `config.json`에서 읽습니다. ModelSlim으로 Ascend용으로 양자화한 체크포인트의 `config.json`에 양자화 정보가 없으면 `quant_model_description.json`에서 읽습니다(예: `modelslim:w8a8_dynamic`). |

레시피의 각 구성에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
|--------------------|-------------------|-------------|
| name | string | 레시피 내에서 고유해야 합니다. |
| backend | string | 추론 백엔드입니다. `vLLM`, `SGLang` 또는 `llamacpp-custom`과 같은 사용자 지정 백엔드 이름을 지정합니다. 배포 시 해당 백엔드에 정의된 이미지와 실행 명령을 사용합니다. |
| backend_version | string | 선택 사항입니다. `>=0.30.0` 같은 버전 조건을 지정하면 클러스터에서 조건에 맞는 가장 높은 버전을 사용합니다. 생략하면 모든 버전을 사용할 수 있습니다. PEP 440 형식을 따르지 않는 버전(예: 사용자 지정 백엔드의 `b5000`)은 정확히 일치하는 값(`==b5000`)으로 지정하거나 생략해야 합니다. |
| repo_id | string | 배포할 체크포인트입니다. |
| source | string | 선택 사항입니다. `repo_id`가 있는 허브로 `huggingface`(기본값) 또는 `model_scope`를 지정합니다. 사용자 지정 레시피에서 `local_path`를 선택하면 `repo_id`는 서버나 워커에 체크포인트를 저장한 디렉터리입니다. |
| quantization | string | 선택 사항입니다. 표시할 정밀도입니다(예: `fp8`). |
| label, description | string | 선택 사항입니다. 정밀도만으로 구분하기 어려운 체크포인트의 이름과 설명입니다. |
| vram_gb | int | 선택 사항입니다. 필요한 GPU 메모리입니다. 구성에 필요한 워커 수만큼 GPU 메모리가 큰 순서로 워커를 골라도 메모리 합계가 요구량에 미치지 못하면 배포 불가로 표시됩니다. |
| mode | string | 선택 사항입니다. 최적화 목표로 `latency`, `throughput`, `balanced` 또는 `production`을 지정합니다. |
| strategy, strategy_label | string | 선택 사항입니다. 모델 배치 방식(예: `single_node_tp`)과 표시 이름입니다. |
| strategy_short | string | 선택 사항입니다. 구성 이름에 표시할 전략의 약칭입니다(예: `DEP`). 생략하면 vLLM Recipes의 전략에는 각 전략의 약칭(`TP`, `TEP`, `DEP`, `DPA+TP`, `TP+DP`, `TP+PP`, `PD`)이 표시되며 다른 전략에는 약칭이 표시되지 않습니다. |
| hardware | hardware | 선택 사항입니다. 대상 가속기 카드와 복제본 하나에 필요한 카드 수입니다. 생략하면 모든 하드웨어에서 이 구성을 선택할 수 있습니다. |
| backend_parameters | list of str | `--flag=value` 형식의 백엔드 매개변수입니다. |
| env | map of str to str | 선택 사항입니다. 환경 변수를 지정합니다. |
| disaggregation | disaggregation | 선택 사항입니다. `mode`, `roles`, `topology`를 설정합니다. 토폴로지의 기본값은 `pd`이며 별도의 멀티모달 인코더를 사용하는 경우 `epd`를 지정합니다. `GET /v2/pd-recipes`에서 지원되는 조합을 확인하세요. |
| features | list of str | 선택 사항입니다. 이 구성에서 활성화할 수 있는 해당 백엔드용 레시피 기능의 이름입니다. |
| default_features | list of str | 선택 사항입니다. 기본적으로 활성화할 기능입니다. |
| default_modes | map of str to str | 선택 사항입니다. 모드가 있는 기능이 이 구성에서 처음 사용할 모드입니다. 기능에 지정된 `default_mode`보다 우선합니다. |
| verification | string | *자동 생성* 원본 구성의 검증 주체와 지원 상태를 `upstream-verified`, `upstream-supported` 또는 `upstream-provided`로 표시합니다. 사용자 지정 카탈로그의 레시피는 모델 세트의 사양과 마찬가지로 입력한 값과 관계없이 `custom-provided`로 표시됩니다. |
| origin | origin | 구성의 출처입니다. 출처 표시에 사용하는 `source`와 선택 항목인 `url`, `ref` 및 원본의 `hardware`, `strategy`, `variant` 이름을 포함합니다. |
| title | string | *자동 생성* 구성의 표시 이름으로 체크포인트, 하드웨어, 백엔드, 모드, `strategy_short`로 구성됩니다(예: `DeepSeek-R1 · H200×8 · vLLM · Throughput-oriented · DEP`). 이름이 같은 두 구성의 게시자가 다르면 체크포인트 이름 뒤에 게시자를 붙이고(예: `Kimi-K2.6-NVFP4 (RedHatAI)`), 게시자도 같으면 끝에 원본 구성 이름을 덧붙입니다. 하드웨어를 지정하지 않은 경우 **하드웨어 제한 없음**으로 표시합니다. 사용자 지정 백엔드는 이름이 비슷한 내장 백엔드와 구분할 수 있도록 `-custom` 접미사를 유지합니다. 화면에서 직접 만든 구성의 이름은 모드와 전략 대신 `name`으로 끝납니다(예: `Any model · Any hardware · vLLM · any-qwen`). |

구성의 하드웨어 정보에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
|----------------|-------------|-------------|
| id, label | string | 카드의 ID와 표시 이름입니다. |
| vendor | string | 워커가 보고하는 GPU 공급업체입니다. `nvidia`, `amd`, `ascend`, `hygon`, `mthreads`, `iluvatar`, `cambricon`, `metax`, `thead` 중 하나입니다. |
| vendor_variant | string | 선택 사항입니다. Ascend의 CANN 유형으로 `910b`, `a3` 또는 `950`를 지정합니다. |
| gpu_names | list of str | 선택 사항입니다. 디바이스 이름과 대조할 글로브 패턴입니다. 대소문자를 구분하지 않고 패턴과 디바이스 이름 양쪽에서 맨 앞의 공급업체 표기(`NVIDIA`, `GeForce`, `AMD`, `Instinct`, `Ascend`)를 제거한 뒤 비교합니다. `H200*`는 `H200 NVL` 및 `H200-SXM`과도 일치합니다. 짧은 모델명이 더 긴 모델명과 일치하지 않도록 하려면 `H20`, `H20 *`, `H20-*`처럼 기본 모델과 각 변형을 명시하세요. 이 패턴은 `H200`과 일치하지 않습니다. 생략하면 해당 공급업체의 모든 카드가 일치합니다. |
| gpu_count | int | 복제본 하나가 각 워커에서 사용하는 카드 수입니다. |
| worker_count | int | 선택 사항입니다. 복제본 하나를 배치할 워커 수입니다. 두 대 이상이면 `distributed_inference_across_workers`를 사용해 배포합니다. 기본값은 `1`입니다. |
| memory_gb | int | 선택 사항입니다. 화면에 표시할 카드 한 장의 메모리 용량입니다. |

분리 배포 구성의 각 역할에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
| --- | --- | --- |
| name | string | `prefill`과 `decode`가 각각 하나씩 필요합니다. E/P/D 구성에만 `encoder`를 정확히 하나 포함하세요. `router`를 여기서 설정하지 않으면 플랫폼이 제공합니다. Ascend P/D에서는 선택적으로 `kv-conductor`를 지정해 MindIE-Motor의 KV 이벤트 라우팅을 조정할 수 있습니다. |
| replicas | int | 역할별 엔진 복제본 수로 기본값은 `1`입니다. 라우터와 KV Conductor는 각각 복제본 하나로 실행되며 가속기를 사용하지 않습니다. |
| gpu_count | int | 각 역할의 구성원 하나가 워커 한 대당 사용하는 카드 수입니다. |
| worker_count | int | 선택 사항입니다. 구성원 하나를 배치할 워커 수입니다. 기본값은 `1`입니다. |
| backend_parameters, env | list / map | 엔진 역할은 공통 설정에 역할별 설정을 추가합니다. 추측 디코딩은 프리필과 디코딩에만 적용됩니다. CPU 서비스는 자체 설정을 사용합니다. |
| backend, backend_version | string | 관리형 라우터를 선택하거나 역할별 버전을 고정합니다. 엔진 역할은 해당 구성의 백엔드를 사용합니다. |
| resources | map | CPU 서비스에 필요한 CPU 코어 수와 메모리 용량(바이트)입니다. |
| extended_kv_cache | map | 지원되는 엔진 역할의 로컬 캐시 크기입니다. 공유 캐시 서비스 ID, 워커 및 GPU 바인딩, 마운트, 사용자 지정 명령은 배포 대상에서 설정하세요. |
| default_suppressions | map | 선택 사항입니다. 제외할 기본 플래그 및 환경 변수 이름을 지정합니다. |

선택한 라우터와 토폴로지가 지원하면 `features: [kv_event_routing]`를 사용하세요. 선택 항목은 `vendor`, `readiness`(`any_per_role` 또는 `all`), `kv_load_failure_policy`(`fail` 또는 지원되는 경우 `recompute`)입니다. TokenFlash가 버전을 결정하고 대상 클러스터에서 배포 구성을 검증합니다. 다음 예시에서는 이미지 입력을 지원하는 모델을 사용합니다.

```yaml
disaggregation:
  mode: vllm-nixl
  topology: epd
  roles:
    - name: encoder
      replicas: 2
      backend_parameters: ["--tensor-parallel-size=1"]
    - name: prefill
      gpu_count: 4
      backend_parameters: ["--tensor-parallel-size=4"]
    - name: decode
      gpu_count: 4
      backend_parameters: ["--tensor-parallel-size=4"]
    - name: router
      backend: vLLM Router
      resources: {cpu: 2, memory: 2147483648}
```

레시피의 각 기능에는 다음 필드가 있습니다.

| 필드 | 유형 | 설명 |
|--------------|-------------------|-------------|
| name | string | 백엔드마다 고유한 이름으로 구성의 `features`에서 참조합니다. |
| backend | string | 기능이 적용되는 백엔드입니다. |
| description | string | 선택 사항입니다. 기능의 용도를 설명합니다. |
| default | bool | 선택 사항입니다. 구성에서 기본값을 따로 지정하지 않았을 때 이 기능을 처음부터 활성화할지 결정합니다. 기본값은 `true`입니다. |
| args, env | list / map | 선택 사항입니다. 기능을 켜면 추가되는 매개변수와 환경 변수입니다. |
| modes | list of mode | 선택 사항입니다. 기능을 사용할 수 있는 여러 모드입니다. 각 모드에는 `name`, `label`, `description`과 고유한 `args` 및 `env`가 있습니다. 기능을 활성화한 상태에서 한 가지 모드를 선택합니다. |
| default_mode | string | 선택 사항입니다. 구성에서 모드를 지정하지 않았을 때 사용할 기본 모드입니다. |
