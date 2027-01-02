# NewAPI 연동 { #integrate-with-newapi }

NewAPI를 TokenFlash와 연동하면 로컬에 배포한 대규모 언어 모델과 임베딩, 재순위화, 음성 인식, 음성 합성 기능을 사내 사용자를 위한 단일 OpenAI 호환 API 게이트웨이에 통합할 수 있습니다.

## TokenFlash에 모델 배포 { #deploying-models-in-tokenflash }

1. TokenFlash UI의 **모델 배포** 페이지에서 **모델 배포**를 클릭하고 필요한 모델을 배포합니다. 다음은 모델 예시입니다.

- qwen3-8b
- qwen2.5-vl-3b-instruct
- bge-m3
- bge-reranker-v2-m3

2. 모델의 작업 메뉴에서 **API 연결 정보**를 열어 연동 방법을 확인합니다.

## TokenFlash에서 API 키 만들기 { #create-an-api-key-in-tokenflash }

1. TokenFlash에서 **접근 제어** > **API 키**로 이동해 **API 키 추가**를 클릭합니다.

2. 이름을 입력한 후 **저장**을 클릭합니다.

3. API 키를 복사해 안전한 장소에 보관합니다.

## NewAPI에 TokenFlash 연결 { #integrating-tokenflash-into-newapi }

1. NewAPI 관리 콘솔의 왼쪽 사이드바에서 **알림 채널**을 열고 `Add Channel`을 클릭합니다.

2. 채널을 다음과 같이 설정합니다.

- **Type**에서 `OpenAI` 또는 **직접 설정**을 선택합니다. TokenFlash는 OpenAI 호환 엔드포인트와 Anthropic 호환 엔드포인트를 제공합니다.

- **Name**에 채널 이름을 입력합니다. 일반적으로 `qwen3-8b`처럼 모델 ID를 사용합니다.

- **Base URL**에 `http://your-tokenflash-url`처럼 TokenFlash의 주소를 입력합니다. OpenAI와 Anthropic 모두 NewAPI가 v1을 자동으로 붙이므로 주소에서 v1을 뺍니다. Docker에서 NewAPI를 실행할 때 `localhost`는 컨테이너 내부를 가리키므로 사용하지 마세요. TokenFlash 서버에서 TLS를 사용하는 경우 HTTPS 주소를 입력합니다.

- **Key**에 앞에서 복사한 TokenFlash API 키를 입력합니다.

- **Models**에서 TokenFlash에 공개한 모델 라우트의 정확한 이름(예: `qwen3-8b`, `bge-m3`, `bge-reranker-v2-m3`)을 입력하거나 선택합니다.

![NewAPI 채널 설정](../assets/integrations/newapi1.png)
![NewAPI 채널 설정](../assets/integrations/newapi4.png)

3. 모델 요금을 설정합니다.

![NewAPI 채널 설정](../assets/integrations/newapi5.png)
![NewAPI 채널 설정](../assets/integrations/newapi6.png)
![NewAPI 채널 설정](../assets/integrations/newapi7.png)

4. 채널 목록에서 **테스트**를 클릭해 NewAPI와 TokenFlash의 연결을 확인할 수 있습니다.

![NewAPI 채널 설정](../assets/integrations/newapi8.png)

---

## NewAPI에서 연동된 모델 확인 및 사용 { #verifying-and-using-the-integrated-models-in-newapi }

1. NewAPI에서 `api keys` 페이지를 열고 `create api key`를 클릭합니다.

* API 키와 채널이 같은 그룹에 속해야 모델에 접근할 수 있습니다.

2. 새로 발급한 NewAPI 키(`sk-`로 시작)를 복사합니다.

3. 이제 NewAPI의 통합 엔드포인트에서 키에 허용된 TokenFlash 모델을 호출할 수 있습니다.

- **통합 기본 URL**은 `http://your-newapi-url/v1`입니다.
- **통합 API 키**는 발급받은 NewAPI 키(`sk-xxxxxx`)입니다.

`curl`로 요청을 보내는 예입니다.

```bash
curl http://your-newapi-url/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-your-newapi-token" \
  -d '{
    "model": "qwen3-8b",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```
