# 공급자 { #model-provider-management }

TokenFlash는 Higress를 통해 외부 모델 서비스와 연동합니다. **지능형 게이트웨이 > 공급자**에서 공급자를 관리하세요.

**텍스트 대화에서 외부 모델 사용하기**. 모델을 추가하고 **지능형 게이트웨이 > 모델 라우트**에서 해당 모델을 라우트 대상으로 지정하세요. **체험 센터 > 텍스트 대화**에서 사용 권한이 있는 라우트를 선택하세요. 예를 들어 공급자 이름이 DS이고 라우트 이름이 DeepSeek-V4라면 표시 이름이 중복되지 않을 때 **DS · DeepSeek**로 표시됩니다. 실제 요청에는 전체 라우트 ID가 사용되며 표시 이름이 겹치면 목록에도 전체 ID가 표시됩니다. 외부 대상이 포함된 라우트는 요청이 외부로 전송되고 공급자 요금이 발생할 수 있습니다.

현재 지원되는 공급자는 다음과 같습니다.

- AI360
- Microsoft Azure
- Baichuan Intelligent Technology
- Baidu AI Cloud
- Amazon Bedrock
- Anthropic Claude
- Cloudflare AI
- Cohere
- Coze
- DeepL
- DeepSeek
- Dify
- Doubao
- Fireworks AI
- Galadriel
- Google Gemini
- 범용 공급자
- GitHub Copilot
- xAI Grok
- Groq
- Tencent Hunyuan
- LongCat AI
- MiniMax
- Mistral AI
- Moonshot AI
- Ollama
- OpenAI
- OpenRouter
- Alibaba Qwen
- iFLYTEK SparkDesk
- StepFun
- Together AI
- NVIDIA Triton Inference Server
- 01 AI
- Zhipu AI

## 공급자 만들기 { #create-provider }

1. **공급자** 페이지로 이동하세요.
2. **공급자 추가**를 클릭합니다.
3. **이름**, `Type`, **API 키** 등 필수 항목을 입력하세요.
4. **모델 추가**를 클릭해 이 공급자의 모델을 하나 이상 설정하세요.
5. **저장** 버튼을 클릭합니다.

## Anthropic 호환 엔드포인트 사용 { #use-an-anthropic-compatible-endpoint }

`Anthropic Claude` 공급자는 기본적으로 `api.anthropic.com`에 연결합니다. 같은 API를 제공하는 자체 호스팅 서비스나 프록시로 연결하려면 `claudeCustomUrl`에 포트와 경로 접두사를 포함한 절대 `http(s)` URL을 지정하세요. 예를 들어 `http://192.168.50.14:8080` 또는 `https://gateway.example.com/anthropic`를 사용할 수 있습니다.

서비스의 원본 주소와 서비스가 연결된 경로 접두사까지만 입력하세요. Anthropic 경로는 설정한 값 뒤에 자동으로 추가됩니다. 따라서 호환 서비스에서 제공하는 API 기본 주소와 달리 `claudeCustomUrl`의 끝에는 `/v1`을 붙이지 마세요. `http://192.168.50.14:8080/v1`을 지정하면 TokenFlash는 `/v1/v1/models`와 `/v1/v1/messages`로 요청합니다. 이 경우 추론 요청은 전송되더라도 `Test Model`에 실패할 수 있습니다. 한편 `openaiCustomUrl`에는 `/v1`을 포함한 전체 API 기본 주소를 지정합니다. 자격 증명, 쿼리 또는 프래그먼트가 포함된 URL은 허용되지 않습니다. API 키는 공급자의 전용 키 필드에 입력하세요.

이 공급자도 기본적으로 OpenAI API를 통해 제공됩니다. 요청은 엔드포인트로 전달될 때 Anthropic 프로토콜로 변환되고 응답은 다시 OpenAI 형식으로 변환됩니다. 변환 없이 전달하려면 공급자 설정에 `protocol: original`을 추가하세요. 그대로 전달하면 프롬프트 캐싱, 추론 블록, 도구 사용 블록 등 OpenAI 스키마에서 표현할 수 없는 정보가 유지됩니다. 단, 이 경우 해당 공급자는 **Anthropic 프로토콜만** 제공합니다. `/v1/chat/completions`로 보내는 OpenAI 형식의 요청은 더 이상 변환되지 않으므로 Anthropic 경로(`/v1/messages`)를 사용하세요.

## 공급자를 통해 Qwen 모델 사용 { #use-qwen-models-through-a-provider }

`Alibaba Qwen` 공급자는 기본적으로 `dashscope.aliyuncs.com`에 연결하며 다음 API를 제공합니다.

- **대규모 언어 모델(LLM)** — `/v1/chat/completions`
- **텍스트 임베딩** — `/v1/embeddings`
- **텍스트 재순위화** — `/v1/rerank`
- **이미지 생성** — `/v1/images/generations`(예: qwen-image 계열 모델)

기본 도메인에서는 이미지 생성만 예외입니다. DashScope는 이 API를 **워크스페이스별 `maas.aliyuncs.com` 도메인에서만** 제공하며 `dashscope.aliyuncs.com`에서는 404를 반환합니다. 이미지 모델을 사용하려면 `qwenDomain`에 워크스페이스 도메인을 설정하세요. 이 도메인은 DashScope(Bailian) 워크스페이스 페이지에서 확인할 수 있습니다. 나머지 범주도 같은 설정으로 계속 사용할 수 있습니다. 직접 호스팅하거나 프록시로 연결한 Qwen 호환 서비스도 같은 방식으로 설정합니다.

`qwenDomain`에는 호스트를 지정하고 포트가 443이 아니면 포트도 포함하세요(예: `maas.aliyuncs.com`). 이 값은 TokenFlash의 연결 주소와 업스트림에 전송되는 Host 헤더에 함께 사용됩니다. 연결 방식은 항상 HTTPS입니다.

이미지 응답의 `data[].url`에는 24시간 동안 유효한 사전 서명 OSS 링크가 포함됩니다. 응답에 base64 데이터가 포함되지 않으므로 이 시간 안에 이미지를 다운로드하거나 전달하세요. `usage` 객체는 DashScope 고유 형식(`width`, `height`, `image_count`)이며 OpenAI의 토큰 사용량과는 다릅니다.

## 공급자에 라우트 추가 { #add-route-for-provider }

1. **공급자** 페이지로 이동하세요.
2. 라우트를 만들 공급자를 찾으세요.
3. 해당 공급자의 **작업** 열에서 **라우트 추가**를 클릭하세요.
4. 필요에 따라 공급자의 라우트 **이름**과 **라우팅 대상**을 수정하세요.
5. **저장** 버튼을 클릭합니다.

## 업스트림 접근 권한 오류 진단 { #diagnose-upstream-authorization-errors }

공급자에 연결된 라우트가 HTTP `502 Bad Gateway`를 반환할 때는 외부 모델 공급자에서 오류가 발생했을 수 있습니다. 예를 들어 지능형 게이트웨이는 업스트림 응답 본문을 유지하면서 HTTP `403`을 `502`로 변환해 반환할 수 있습니다.

재시도하기 전에 게이트웨이 로그에서 `upstream_auth_error_remapped`와 해당 레코드의 `original_status` 필드를 확인하세요. 원래 상태가 업스트림에서의 권한 거부를 나타낸다면 공급자 자격 증명, 해당 모델 사용 권한 및 공급자의 접근 제한을 확인하세요. 연결 테스트가 성공해도 개별 추론 요청은 거부될 수 있습니다.

## 공급자 편집 { #edit-provider }

1. **공급자** 페이지로 이동하세요.
2. 편집할 공급자를 찾으세요.
3. 필요에 따라 이름, 유형, API 키를 변경하고 모델 목록에서 모델을 추가하거나 삭제하세요.
4. **저장** 버튼을 클릭합니다.

## 공급자 삭제 { #delete-provider }

1. **공급자** 페이지로 이동하세요.
2. 삭제할 공급자를 찾으세요.
3. **작업** 열에서 **삭제** 버튼을 클릭합니다.
4. 삭제를 확인합니다.
