# 추론 API { #inference-apis }

## OpenAI 호환 API { #openai-compatible-apis }

TokenFlash는 [OpenAI 호환 API](https://platform.openai.com/docs/api-reference)를 `/v1` 엔드포인트로 제공합니다.

OpenAI 호환 API를 지원하는 애플리케이션이나 프레임워크에서 접속 주소를 TokenFlash의 OpenAI 호환 엔드포인트로 지정하면 TokenFlash에 배포된 모델을 사용할 수 있습니다.

TokenFlash 서버가 음성 전사, 이미지 편집 등의 멀티파트 추론 요청을 중계할 때 공통 파서는 텍스트만 포함된 양식도 멀티파트 형식으로 유지하며 이름이 같은 필드가 여러 번 나와도 모두 보존합니다.

### 지원 엔드포인트 { #supported-endpoints }

다음 API 엔드포인트를 지원합니다.

- [x] [모델 목록 조회](https://platform.openai.com/docs/api-reference/models/list)
- [x] [모델 정보 조회](https://platform.openai.com/docs/api-reference/models/retrieve)
- [x] [텍스트 완성 생성](https://platform.openai.com/docs/api-reference/completions/create)
- [x] [채팅 응답 생성](https://platform.openai.com/docs/api-reference/chat/create)
- [x] [응답 생성](https://platform.openai.com/docs/api-reference/responses/create)
- [x] [임베딩 생성](https://platform.openai.com/docs/api-reference/embeddings/create)
- [x] [이미지 생성](https://platform.openai.com/docs/api-reference/images/create)
- [x] [이미지 편집](https://platform.openai.com/docs/api-reference/images/createEdit)
- [x] [음성 합성](https://platform.openai.com/docs/api-reference/audio/createSpeech)
- [x] [음성을 텍스트로 변환](https://platform.openai.com/docs/api-reference/audio/createTranscription)

### 사용량 통계 { #usage }

#### cURL 예시 { #curl-example }

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3",
    "messages": [
      {
        "role": "system",
        "content": "You are a helpful assistant."
      },
      {
        "role": "user",
        "content": "Hello!"
      }
    ],
    "stream": true
  }'
```

### 멀티모달 임베딩 { #multimodal-embeddings }

텍스트만 포함된 요청에서는 `POST /v1/embeddings`가 표준 `input` 필드를 사용합니다. 항목 중 하나라도 이미지가 포함되어 있으면 클라이언트와 체험 센터의 텍스트 임베딩 화면에서 2차원 `messages` 배열로 배치를 전송합니다. 각 항목은 `text` 또는 `image_url` 콘텐츠를 포함하거나 두 유형을 모두 포함하는 단일 턴 대화입니다.

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/embeddings \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3-vl-embedding-2b",
    "encoding_format": "float",
    "messages": [
      [
        {
          "role": "user",
          "content": [
            { "type": "image_url", "image_url": { "url": "https://example.com/cat.png" } },
            { "type": "text", "text": "A cat on a sofa" }
          ]
        }
      ],
      [
        {
          "role": "user",
          "content": [
            { "type": "text", "text": "Plain text document" }
          ]
        }
      ]
    ]
  }'
```

| 백엔드 | 요구 사항 및 게이트웨이 동작 |
| --- | --- |
| **vLLM** | 2차원 `messages` 배치를 사용하려면 vLLM `>= 0.24.0` 버전이 필요합니다. 이전 버전은 하나의 대화만 허용합니다. |
| **SGLang** | TokenFlash 게이트웨이는 `messages` 배치(항목당 이미지 최대 한 개)를 SGLang의 `input` 객체 배열(`[{ "text": "...", "image": "..." }]`)로 자동 변환합니다. |

### 동영상 생성 { #video-generation }

SGLang Diffusion, vLLM-Omni 등 OpenAI 동영상 프로토콜을 구현한 추론 엔진에서 비동기 작업을 사용할 수 있습니다.

| 메서드 | 엔드포인트 | 용도 |
| --- | --- | --- |
| POST | `/v1/videos` | `application/json` 또는 `multipart/form-data` 형식으로 비동기 작업을 생성합니다. `model`에 모델 라우트 이름을, `prompt`에 생성할 내용을 입력합니다. |
| POST | `/v1/videos/sync` | 동기 생성을 구현한 엔진용 멀티파트 호환 엔드포인트입니다. `model`에 모델 라우트 이름을 지정하고 엔진이 지원하는 기본 매개변수를 전송하면 같은 응답으로 생성된 동영상을 받습니다. |
| GET | `/v1/videos/{video_id}` | 작업 상태를 조회합니다. 엔진이 진행률을 제공하면 함께 표시됩니다. |
| GET | `/v1/videos/{video_id}/content` | 작업이 완료된 후 생성된 동영상을 다운로드합니다. |
| DELETE | `/v1/videos/{video_id}` | 작업을 생성한 인스턴스에서 해당 작업을 취소하거나 삭제합니다. 실제 취소와 파일 정리는 추론 엔진이 처리합니다. |

동영상 생성 모델은 `video` 카테고리로 배포합니다. `GET /v1/models?categories=video`로 사용 가능한 동영상 라우트를 조회할 수 있습니다. 동영상을 이해하는 모델은 계속 `llm` 카테고리에서 Chat Completions API를 사용합니다.

새 카테고리를 사용하기 전에 서버와 워커를 함께 업그레이드하세요. 자동 설정으로 배포하면 배포 이름과 관계없이 `model_index.json`에서 알려진 Diffusers 동영상 파이프라인을 식별합니다. 기존 `image` 등 직접 선택한 카테고리는 그대로 유지됩니다. 백그라운드 작업은 `video` 배포의 기능 정보를 갱신하고 메타데이터를 가져오지 못하면 재시도 간격을 늘려 가며 다시 시도합니다. 기존 배포나 자동으로 인식되지 않는 파이프라인의 경우 필요에 따라 `Video`를 직접 선택하세요.

참조 이미지나 동영상을 입력할 수 있는지는 카테고리만으로 판단할 수 없습니다. 선택한 모델의 지원 범위를 확인하세요.

Higress 모드에서 비동기 API(`/v1/videos`, `/v1/videos/{video_id}`, `/v1/videos/{video_id}/content`)와 동기 API(`/v1/videos/sync`)는 모델 Ingress를 통해 라우팅됩니다. 모델 라우트는 관리 대상 인스턴스 또는 호환되는 외부 동영상 공급자를 가리킬 수 있습니다.

TokenFlash 서버에 직접 연결해 비동기 작업을 실행하려면 인스턴스마다 엔진이 하나씩 실행되는 관리 대상 배포를 사용하세요. 서버는 `video_`로 시작하는 작업 ID를 반환합니다. 후속 작업에도 같은 서비스 주소, 전체 ID, 동일한 계정과 조직을 사용하세요. API 키를 사용했다면 생성할 때와 같은 키가 필요합니다. 서버는 모델 접근 권한을 다시 확인하고 원래 인스턴스에 요청을 전달합니다. 작업이 없거나 권한이 바뀌었다면 HTTP 404가 반환될 수 있습니다.

상태를 확인하거나 동영상을 다운로드하거나 작업을 삭제하려면 TokenFlash가 반환한 동영상 ID 전체를 사용해야 합니다. 생성 응답이 Higress를 통과할 때 게이트웨이는 원래 엔진 작업 ID에 라우팅 정보를 추가합니다. 관리 대상 인스턴스는 `tokenflash_<route_id>-<instance_id>_<origin_video_id>`, 외부 공급자는 `tokenflash_<route_id>-provider-<provider_id>_<origin_video_id>` 형식을 사용합니다. 후속 요청에서는 라우트를 확인하고 게이트웨이의 `ext-auth`로 인증 및 권한 검사를 수행한 후 작업을 생성한 인스턴스 또는 공급자로 전달합니다. 인스턴스가 삭제되었거나 원래 엔진에 작업이 남아 있지 않으면 HTTP 404가 반환될 수 있습니다.

MiniMax H3 배포의 API를 호출할 때는 대상 엔진이 지원하는 매개변수를 직접 전송합니다. SGLang Diffusion은 `task`, `conditions`, `target`을 사용하며 vLLM-Omni는 `extra_params`와 엔진별 참조 필드(`image_reference`, `video_reference`, `audio_reference`, `frame_indices`)를 사용합니다. 체험 센터의 동영상 생성 화면에서는 `POST /v1/videos` 요청을 보내기 전에 입력한 값을 선택한 엔진의 매개변수로 변환합니다.

체험 센터의 동영상 생성 화면에서 업로드할 수 있는 파일 크기는 PNG, JPEG 이미지가 최대 1MiB, MP4, MOV 동영상이 최대 2MiB, MP3, WAV 오디오가 최대 1MiB입니다. API 요청에는 선택한 추론 엔진의 제한이 적용됩니다. HTTP(S)로 참조한 자료는 추론 엔진에서 가져와 검증합니다. 사설 주소에 접근할 수 있는지는 엔진의 네트워크 환경과 접근 정책에 따라 달라집니다.

## Anthropic 호환 API { #anthropic-compatible-apis }

TokenFlash는 Anthropic 호환 [`/v1/messages` API](https://platform.claude.com/docs/en/api/messages/create)를 제공합니다.

### 사용량 통계 { #usage_1 }

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/messages \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3",
    "messages": [
      {
        "role": "user",
        "content": "Hello!"
      }
    ],
    "max_tokens": 1024
  }'
```

## Jina 호환 재순위화 API { #jina-compatible-rerank-api }

검색 증강 생성(RAG)에서 재순위화란 검색된 문서나 지식 자료를 관련성에 따라 다시 정렬해 사용자에게 보여 주거나 답변 생성에 사용할 정보를 선별하는 과정입니다.

OpenAI 호환 API에 `rerank` 엔드포인트가 없으므로 TokenFlash는 [Jina 호환 재순위화 API](https://jina.ai/reranker/)를 `/v1/rerank` 경로에서 제공합니다.

### 사용량 통계 { #usage_2 }

#### cURL 예시 { #curl-example_1 }

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/rerank \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
    -d '{
        "model": "bge-reranker-v2-m3",
        "query": "What is a panda?",
        "top_n": 3,
        "documents": [
            "hi",
            "it is a bear",
            "The giant panda (Ailuropoda melanoleuca), sometimes called a panda bear or simply panda, is a bear species endemic to China."
        ]
    }' | jq
```

출력 예시

```json
{
  "model": "bge-reranker-v2-m3",
  "object": "list",
  "results": [
    {
      "document": {
        "text": "The giant panda (Ailuropoda melanoleuca), sometimes called a panda bear or simply panda, is a bear species endemic to China."
      },
      "index": 2,
      "relevance_score": 1.951932668685913
    },
    {
      "document": {
        "text": "it is a bear"
      },
      "index": 1,
      "relevance_score": -3.7347371578216553
    },
    {
      "document": {
        "text": "hi"
      },
      "index": 0,
      "relevance_score": -6.157620906829834
    }
  ],
  "usage": {
    "prompt_tokens": 69,
    "total_tokens": 69
  }
}
```

### 멀티모달 재순위화 { #multimodal-rerank }

텍스트만 포함된 요청에서 `POST /v1/rerank`는 문자열 `query`와 문자열 배열 `documents`를 받습니다. 이미지를 포함하는 요청에서 `query`는 문자열 또는 `{ "content": [...] }`가 될 수 있습니다. 문서 중 하나라도 이미지를 포함하면 `documents`에 `{ "content": [...] }` 객체 배열을 사용합니다.

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/rerank \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "jina-reranker-m0",
    "top_n": 2,
    "query": {
      "content": [
        { "type": "image_url", "image_url": { "url": "https://example.com/query.png" } },
        { "type": "text", "text": "Find the matching chart" }
      ]
    },
    "documents": [
      {
        "content": [
          { "type": "image_url", "image_url": { "url": "https://example.com/doc-1.png" } }
        ]
      },
      {
        "content": [
          { "type": "text", "text": "Quarterly revenue summary" }
        ]
      }
    ]
  }'
```

| 백엔드 | 요구 사항 및 게이트웨이 동작 |
| --- | --- |
| **vLLM** | 멀티모달 `documents` 배열을 사용하려면 vLLM `>= 0.16.0` 버전이 필요합니다. `0.13.0` 등 이전 버전에서는 단일 `documents` 객체 또는 일반 문자열 배열만 허용합니다. |
| **SGLang** | TokenFlash 게이트웨이는 각 `content` 배열을 자동으로 펼치고 값이 생략된 경우 `return_documents: false`로 설정합니다. |

## System One 의사 결정 API { #system-one-decision-api }

`decision` 카테고리로 배포된 의사 결정 모델은 System One(Jev) 규격을 따릅니다. 상태와 질문 목록을 입력하면 각 질문에 대해 지정된 유형의 답을 반환합니다. TokenFlash는 `/v1/systemone` 경로에서 이 API를 제공합니다.

`model` 필드는 필수 항목으로 `/v1/chat/completions`와 마찬가지로 모델 라우트 이름을 지정합니다. TokenFlash는 대상 모델을 결정한 후 나머지 요청 본문을 의사 결정 엔진에 그대로 전달하고 엔진의 응답 전체를 변경 없이 반환합니다.

### 사용량 통계 { #usage_3 }

#### cURL 예시 { #curl-example_2 }

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/systemone \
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

출력 예시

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

`state`는 의사 결정의 근거가 되는 상황입니다. 일반 텍스트 또는 채팅 메시지와 같은 구조화된 JSON으로 표현할 수 있습니다. `questions`의 각 항목은 질문 ID와 질문 정의를 연결합니다. 일반적으로 다음 세 가지 유형을 사용합니다.

| 유형 | 의미 | `criteria` | 응답 필드 |
| --- | --- | --- | --- |
| `choice` | 선택지 하나 고르기 | 선택지 이름 → 설명 | `choice`에 선택한 항목 이름 반환 |
| `score` | 순서가 있는 등급 기준으로 상태 평가 | 등급별 설명을 순서대로 나열한 목록 | `score`에 등급 인덱스 반환 |
| `noul` | 이진 질문(예 또는 아니요) | `true` 및 `false`에 대한 설명(선택 사항) | `noul`에 불리언 값 반환 |

답변은 `answers`에서 질문과 동일한 ID로 반환되며, 판정 결과와 함께 `confidence` 및 `probabilities`가 포함됩니다. 질문 형식은 확장 가능하므로 엔진에 따라 추가 필드가 허용될 수 있습니다. TokenFlash는 `model`만 검증하고 나머지 필드를 그대로 전달합니다. 의사 결정 모델을 배포하는 방법은 [의사 결정 모델 사용](../using-models/using-decision-models.md)을 참조하세요.

## 기타 API { #other-apis }

다른 유형의 API가 필요하면 모델 배포 시 **범용 프록시** 기능을 활성화할 수 있습니다.

활성화 후 다음 두 가지 방법으로 대상 모델을 지정할 수 있습니다.

**경로로 지정(권장)** URL에 `/model/proxy/<model_route_id>/<upstream-path>` 형식으로 모델 라우트 ID를 직접 넣습니다. 모델을 선택하기 위한 추가 헤더는 필요하지 않습니다.

```bash
export TOKENFLASH_API_KEY=your_api_key
# Assume the model route id is 42.
curl http://your_tokenflash_server_url/model/proxy/42/embed \
  -X POST \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{"inputs": ["What is Deep Learning?", "Deep Learning is not..."]}'
```

**헤더로 지정(지원 중단 예정)** `/model/proxy/<upstream-path>`로 요청을 보내고 `X-TokenFlash-Model` 헤더 또는 JSON 본문의 `model` 필드에 대상 모델을 지정합니다.

```bash
curl http://your_tokenflash_server_url/model/proxy/embed \
  -X POST \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -H "X-TokenFlash-Model: bge-m3" \
  -d '{"inputs": ["What is Deep Learning?", "Deep Learning is not..."]}'
```

헤더 방식은 하위 호환성을 위해 유지되고 있으며 향후 릴리스에서 제거될 예정입니다. 새로 연동할 때는 경로 방식을 사용하세요.

자세한 내용은 [범용 프록시 활성화](../user-guide/model-deployment-management.md#enable-generic-proxy)를 참조하세요.
