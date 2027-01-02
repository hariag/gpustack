# LiteLLM 연동 { #integrate-with-litellm }

OpenAI 호환 API로 LiteLLM에서 TokenFlash의 대화 모델 라우트에 연결합니다. 문서를 검색하려면 임베딩 라우트를 별도로 등록합니다.

## TokenFlash에 모델 배포 { #deploying-models-in-tokenflash }

1. **모델 서비스 → 모델 배포**에서 대화 모델을 배포하고 모델 라우팅을 활성화합니다. 예를 들어 대화에는 `qwen3-8b`, 임베딩에는 `bge-m3`를 사용합니다. 복제본이 준비될 때까지 기다립니다. 기존 라우트를 사용해도 됩니다.

2. **지능형 게이트웨이 → 모델 라우트**에서 대상 라우트의 **API 연결 정보**를 열고 접속 URL과 호출할 때 쓰는 모델 ID를 복사합니다. 라우트 이름과 배포 이름은 다를 수 있습니다. **체험 센터**에서 먼저 작동 여부를 확인합니다.

## TokenFlash에서 API 키 만들기 { #create-an-api-key-in-tokenflash }

**접근 제어 → API 키**에서 모델 접근 권한이 있는 전용 키를 만듭니다. 사용할 라우트만 선택하고 만료일을 설정합니다. 저장할 때 키를 복사해 애플리케이션의 인증 정보 저장소에 보관합니다.

## LiteLLM에 TokenFlash 연결 { #integrating-tokenflash-into-litellm }

LiteLLM 프록시 관리 화면에서 **Models + Endpoints → Add Model**을 열고 [OpenAI 호환 공급자](https://docs.litellm.ai/docs/providers/openai_compatible)를 선택합니다. 라우트 이름이 `qwen3-8b`이면 `model`에 `openai/qwen3-8b`를 지정하고 `api_base`에 `/v1`이 포함된 실제 기본 URL을 입력합니다. TokenFlash 키는 `api_key`에 저장하고 클라이언트에는 별도의 LiteLLM 키를 발급합니다.

![LiteLLM 대시보드](../assets/integrations/litellm-1.png)

![LiteLLM 모델 설정](../assets/integrations/litellm-3.png)

LiteLLM의 체험 센터에서 공개 모델 별칭을 선택하고 짧은 메시지를 보냅니다. TokenFlash의 요청 감사 화면에서 실제로 사용된 라우트를 확인합니다.

![LiteLLM 대화](../assets/integrations/litellm-4.png)
