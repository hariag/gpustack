# Cherry Studio 연동 { #integrate-with-cherry-studio }

Cherry Studio를 TokenFlash와 연동하면 자체 호스팅하는 언어 모델, 임베딩 및 재순위화 기능을 사용할 수 있습니다.

## 모델 배포 { #deploying-models }

1. TokenFlash UI의 **모델 배포** 페이지에서 **모델 배포**를 클릭하고 필요한 모델을 배포합니다. 다음은 모델 예시입니다.

    - qwen3-instruct-2507
    - qwen2.5-vl-7b
    - bge-m3
    - bge-reranker-v2-m3

2. 모델의 작업 메뉴에서 **API 연결 정보**를 열어 해당 모델에 연결하는 방법을 확인합니다.

## API 키 만들기 { #create-an-api-key }

1. **접근 제어** > **API 키** 페이지에서 **API 키 추가**를 클릭합니다.

2. 이름을 입력한 후 **저장**을 클릭합니다.

3. API 키를 복사해 안전한 장소에 보관합니다.

## Cherry Studio에 TokenFlash 연결 { #integrating-tokenflash-into-cherry-studio }

1. Cherry Studio에서 **설정** → `Model Provider`를 엽니다. OpenAI 호환 공급자를 추가하고 이름을 `TokenFlash`로 지정한 다음 활성화합니다.

    - **API 키**에는 앞에서 복사한 API 키를 입력합니다.

    - `API Host`에는 **API 연결 정보** 패널에 표시된 **연결 주소** 값을 입력합니다.

2. TokenFlash 공급자 설정에서 Manage를 클릭한 후 필요한 모델을 활성화합니다.

3. 필요한 경우 API를 테스트합니다.

설정을 마친 후 Cherry Studio 홈 화면으로 돌아가 모델을 사용합니다.

## 언어 모델 사용 { #using-llms }

새 대화를 만들고 TokenFlash 공급자의 채팅 라우트를 선택해 짧은 메시지를 보냅니다. 모델 목록이 비어 있으면 배포가 실행 중인지, API 키에 해당 라우트의 사용 권한이 있는지 확인하세요.

## 멀티모달 모델 사용 { #using-multimodal-models }

1. 멀티모달 모델을 선택합니다.

2. 이미지와 텍스트 등 여러 형식의 입력을 함께 사용해 질문합니다.

## 임베딩과 재순위화로 지식 베이스의 질의응답 개선 { #use-embeddings-and-reranking-to-improve-knowledge-base-qa }

1. 지식 베이스 설정 화면을 엽니다.

   ![지식 베이스 설정](../assets/integrations/integration-cherrystudio-06.png)

2. 지식 베이스를 추가합니다.

3. 지식 베이스에 콘텐츠를 추가합니다. 다음은 Notes를 사용한 예시입니다.

   ![지식 베이스에 콘텐츠 추가](../assets/integrations/integration-cherrystudio-09.png)

4. 홈 화면으로 돌아가 지식 베이스를 선택한 후 질문합니다.
