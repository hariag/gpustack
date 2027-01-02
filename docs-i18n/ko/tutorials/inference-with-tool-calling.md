# 도구 호출을 활용한 추론 { #inference-with-tool-calling }

도구 호출을 사용하면 모델을 외부 도구 및 시스템과 연결할 수 있습니다. 이를 통해 AI 어시스턴트에 기능을 추가하거나 애플리케이션에 모델을 통합할 수 있습니다.

이 튜토리얼에서는 TokenFlash에서 도구 호출을 설정하고 사용하는 방법을 설명합니다.

!!! note

    1. [vLLM](../user-guide/built-in-inference-backends.md#vllm)과 [SGLang](../user-guide/built-in-inference-backends.md#sglang) 추론 백엔드는 도구 호출을 지원합니다.
    2. 모든 언어 모델이 도구 호출을 지원하는 것은 아닙니다. 모델의 도구 호출 지원 여부와 함께 채팅 템플릿 및 백엔드의 도구 호출 파서가 해당 모델과 호환되는지 확인하세요.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 사항을 확인합니다.

- TokenFlash가 설치되어 실행 중이어야 합니다.
- GPU가 장착된 Linux 워커 노드가 필요합니다. 이 예시에서는 [Qwen2.5-7B-Instruct](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct)를 사용하며 VRAM이 18GB 이상인 GPU를 기준으로 합니다.
- 모델 파일을 다운로드하려면 Hugging Face에 접근할 수 있어야 합니다.

## 1단계. 모델 배포 { #step-1-deploy-the-model }

### 모델 카탈로그에서 배포 { #deploy-from-catalog }

도구 호출을 지원하는 언어 모델에는 카탈로그에 `tools` 기능이 표시됩니다. 카탈로그에서 이러한 모델을 선택하면 기본적으로 도구 호출이 활성화됩니다.

### llama-box를 사용한 사용자 지정 배포 예시 { #example-of-custom-deployment-using-llama-box }

llama-box로 도구 호출을 지원하는 GGUF 모델을 배포하면 기본적으로 도구 호출이 활성화됩니다.

1. TokenFlash UI에서 **모델 배포** 페이지를 열고 **모델 배포** 버튼을 클릭합니다. 드롭다운에서 모델 소스로 `Hugging Face`를 선택합니다.
2. `GGUF` 확인란을 선택해 GGUF 형식의 모델만 표시합니다.
3. 검색창에서 `Qwen/Qwen2.5-7B-Instruct-GGUF` 모델을 찾습니다.
4. **저장** 버튼을 클릭해 모델을 배포합니다.

### vLLM을 사용한 사용자 지정 배포 예시 { #example-of-custom-deployment-using-vllm }

vLLM으로 배포하는 경우 이 예시에서는 추가 매개변수로 도구 호출을 활성화합니다.

1. TokenFlash UI에서 **모델 배포** 페이지를 열고 **모델 배포** 버튼을 클릭합니다. 드롭다운에서 모델 소스로 `Hugging Face`를 선택합니다.
2. 검색창에서 `Qwen/Qwen2.5-7B-Instruct` 모델을 찾습니다.
3. 설정에서 **고급** 영역을 펼친 뒤 **백엔드 매개변수** 항목까지 아래로 스크롤합니다.
4. **매개변수 추가**를 클릭하고 다음 매개변수를 추가합니다.

- `--enable-auto-tool-choice`
- `--tool-call-parser=hermes`

5. **저장** 버튼을 클릭해 모델을 배포합니다.

배포 후 **모델 배포** 페이지에서 모델 상태를 확인할 수 있습니다.

## 2단계. API 키 생성 { #step-2-generate-an-api-key }

TokenFlash API로 모델을 호출하려면 먼저 API 키를 생성해야 합니다.

1. **접근 제어** > **API 키** 페이지로 이동합니다.
2. **API 키 추가** 버튼을 클릭합니다.
3. API 키 이름을 입력하고 **저장** 버튼을 클릭합니다.
4. 생성된 API 키를 복사해 안전한 곳에 보관합니다.

## 3단계. 추론 실행 { #step-3-do-inference }

모델 배포와 API 키 생성이 끝나면 TokenFlash API로 모델을 호출할 수 있습니다. 다음은 `curl` 예시입니다. `<your-server-url>`을 TokenFlash 서버 URL로, `<your-api-key>`를 앞에서 생성한 API 키로 바꾸세요.

```bash
export TOKENFLASH_SERVER_URL=<your-server-url>
export TOKENFLASH_API_KEY=<your-api-key>
curl $TOKENFLASH_SERVER_URL/v1-openai/chat/completions \
-H "Content-Type: application/json" \
-H "Authorization: Bearer $TOKENFLASH_API_KEY" \
-d '{
  "model": "qwen2.5-7b-instruct",
  "messages": [
    {
      "role": "user",
      "content": "What'\''s the weather like in Boston today?"
    }
  ],
  "tools": [
    {
      "type": "function",
      "function": {
        "name": "get_current_weather",
        "description": "Get the current weather in a given location",
        "parameters": {
          "type": "object",
          "properties": {
            "location": {
              "type": "string",
              "description": "The city and state, e.g. San Francisco, CA"
            },
            "unit": {
              "type": "string",
              "enum": ["celsius", "fahrenheit"]
            }
          },
          "required": ["location"]
        }
      }
    }
  ],
  "tool_choice": "auto"
}'
```

응답 예시

```json
{
  "model": "qwen2.5-7b-instruct",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": null,
        "tool_calls": [
          {
            "id": "chatcmpl-tool-b99d32848b324eaea4bac5a5830d00b8",
            "type": "function",
            "function": {
              "name": "get_current_weather",
              "arguments": "{\"location\": \"Boston, MA\", \"unit\": \"fahrenheit\"}"
            }
          }
        ]
      },
      "finish_reason": "tool_calls"
    }
  ],
  "usage": {
    "prompt_tokens": 212,
    "total_tokens": 242,
    "completion_tokens": 30
  }
}
```
