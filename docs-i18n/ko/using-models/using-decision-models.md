# 의사 결정 모델 사용 { #using-decision-models }

**의사 결정 모델**은 정해진 형식의 질문에 구조화된 답을 반환합니다. 판단할 상황을 나타내는 *상태(state)* 와 일련의 *질문(questions)* 을 입력하면 각 질문의 유형에 따라 선택한 항목, 등급 점수 또는 예·아니요 응답을 반환합니다. 일반적으로 신뢰도도 함께 제공됩니다. 모델 선택과 라우팅, 분류, 간단한 평가 등 긴 텍스트를 생성할 필요가 없는 작업에 적합합니다.

TokenFlash는 `/v1/systemone` 엔드포인트에서 System One(Jev) 의사 결정 API 규격에 따라 모델을 제공합니다. 이 가이드에서는 의사 결정 모델을 배포하고 사용하는 방법을 설명합니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 조건을 확인하세요.

- TokenFlash가 설치되어 실행 중이어야 합니다. 아직 설치하지 않았다면 [빠른 시작 가이드](../quickstart.md)를 참고하세요.
- 모델 파일을 다운로드하려면 Hugging Face에 접근할 수 있어야 합니다.

## 1단계. 모델 배포 { #step-1-deploy-the-model }

TokenFlash는 현재 두 가지 방식으로 의사 결정 API를 제공할 수 있습니다.

### vLLM에서 텍스트 생성 모델 활용 { #vllm-repurpose-a-text-generation-model }

vLLM `0.32.0` 이상은 기본 서비스 포트에서 System One 의사 결정 API를 제공합니다. 평소와 같이 `vLLM` 백엔드로 텍스트 생성 모델을 배포한 다음 모델 카테고리를 **의사 결정 모델**로 변경하세요. TokenFlash는 이 카테고리를 기준으로 의사 결정 서비스를 식별합니다.

1. `vLLM` 백엔드(`0.32.0` 이상)로 텍스트 생성 모델을 배포합니다. [모델 배포 관리](../user-guide/model-deployment-management.md)를 참고하세요.
2. 모델을 편집하고 설정에서 `Category` 값을 **의사 결정 모델**로 변경합니다.

![모델 카테고리](../assets/using-models/using-decision-models/model-category.png)

### llama.cpp에서 Laya 의사 결정 GGUF 모델 제공 { #llamacpp-serve-a-laya-decision-gguf }

Laya 의사 결정 GGUF 파일에는 범용 백본(modern-bert, qwen, llama) 정보 외에 의사 결정 모델임을 나타내는 메타데이터 키가 있습니다. 일반 GGUF 모델처럼 배포하면 llama.cpp가 모델을 제공합니다. TokenFlash는 배포할 때 이 키를 감지해 모델을 자동으로 `decision` 카테고리로 분류합니다. 이 키가 없으면 동일한 파일이 재순위화 모델이나 임베딩 모델로 잘못 분류될 수 있습니다.

![모델 목록](../assets/using-models/using-decision-models/model-list.png)

어느 방식으로 배포하든 모델이 실행되면 **모델 배포** 페이지의 `Category` 열에 **의사 결정 모델**이 표시됩니다. 카테고리는 수동으로 수정할 수도 있습니다. 입력한 값은 저장 전에 검증되며 잘못된 카테고리는 거부됩니다.

## 2단계. 의사 결정 요청 { #step-2-ask-a-decision }

UI 또는 API에서 의사 결정을 요청할 수 있습니다.

### UI 사용 { #via-the-ui }

1. **체험 센터** > **의사 결정 모델**로 이동하거나 **모델 배포** 페이지에서 해당 모델의 **체험 센터에서 열기**를 클릭합니다.
2. 모델 선택기에서 의사 결정 모델을 선택합니다. `decision` 카테고리에 속한 모델만 표시됩니다. 의사 결정 요청에서 조정할 수 있는 매개변수는 모델뿐입니다.
3. `State` 편집기에 판단할 상황을 입력합니다. 처음에는 대화 메시지 예시가 표시되며 일반 텍스트와 구조화된 JSON을 모두 입력할 수 있습니다. **질문** 편집기에 질문을 입력합니다. 기본적으로 `choice` 유형의 질문이 하나 있으며 `+ choice`, `+ score`, `+ noul` 버튼으로 질문을 추가할 수 있습니다.
4. **실행**을 클릭하거나 `Ctrl`/`Cmd` + `Enter` 키를 눌러 실행한 뒤 질문 유형별 응답을 확인합니다.

편집기와 응답 카드에 대한 자세한 내용은 [체험 센터의 의사 결정 모델](../user-guide/playground/decision.md)을 참고하세요.

### API 사용 { #via-the-api }

`POST /v1/systemone`로 모델에 상태와 질문을 전송합니다. **API 키** 페이지에서 생성한 API 키로 인증합니다. OpenAI 호환 엔드포인트와 마찬가지로 필수 항목인 `model` 필드에 배포된 모델의 이름이나 모델 라우트 이름을 입력합니다.

다음은 `curl`을 사용하는 스크립트 예시입니다.

```bash
export SERVER_URL=<your-server-url>
export TOKENFLASH_API_KEY=<your-api-key>
curl $SERVER_URL/v1/systemone \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
    -d '{
        "model": "qwen3-decision-8b",
        "state": {
            "messages": [
                { "role": "user", "content": "Write a 200-word poem in Hungarian." }
            ]
        },
        "questions": {
            "model_selection": {
                "type": "choice",
                "instructions": "Pick the model best suited.",
                "criteria": {
                    "qwen3-8b": "Strong multilingual generation.",
                    "llama3-8b": "Faster, weaker multilingual."
                }
            }
        }
    }' | jq
```

`<your-server-url>`은 TokenFlash 서버 URL로, `<your-api-key>`는 **API 키** 페이지에서 생성한 API 키로 바꾸세요.

응답 예시

```json
{
  "model": "qwen3-decision-8b",
  "usage": {
    "input_tokens": 189,
    "output_tokens": 12
  },
  "answers": {
    "model_selection": {
      "type": "choice",
      "choice": "qwen3-8b",
      "confidence": 0.93,
      "probabilities": {
        "qwen3-8b": 0.93,
        "llama3-8b": 0.07
      }
    }
  }
}
```

`questions`의 각 항목은 질문 ID와 질문 정의를 연결합니다. 일반적으로 다음 세 가지 유형을 사용합니다. 각 질문의 응답은 `answers`에서 같은 ID로 확인할 수 있습니다.

| 유형 | 의미 | `criteria` | 응답 필드 |
| --- | --- | --- | --- |
| `choice` | 선택지 하나 고르기 | 선택지 이름 → 설명 | `choice`에 선택한 항목 이름 반환 |
| `score` | 순서가 있는 등급 기준으로 상태 평가 | 등급별 설명을 순서대로 나열한 목록 | `score`에 등급 인덱스 반환 |
| `noul` | 이진 질문(예 또는 아니요) | `true` 및 `false`에 대한 설명(선택 사항) | `noul`에 불리언 값 반환 |

TokenFlash는 `model` 필드로 대상을 결정하고 요청 본문의 나머지를 변경 없이 의사 결정 엔진에 전달합니다. 엔진의 응답도 그대로 반환합니다. API 규격에서 질문 구성을 확장할 수 있으므로 엔진에 따라 추가 필드를 지원할 수 있습니다.

## 다음 단계 { #next-steps }

- 배포된 의사 결정 모델을 라우트의 [의사 결정 서비스 라우팅](../user-guide/model-route-management.md#decision-service-routing) 정책에 연결하면 요청마다 라우트 대상의 점수를 계산할 수 있습니다.
- 전체 엔드포인트 명세는 [추론 API](../integrations/inference-apis.md)를 참고하세요.
