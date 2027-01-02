# n8n 연동 { #integrating-with-n8n }

[n8n](https://n8n.io/)은 fair-code 방식으로 배포되는 확장 가능한 워크플로 자동화 도구입니다. API를 제공하는 애플리케이션을 연결해 작업을 자동화하고 AI 노드로 대규모 언어 모델을 워크플로에 통합할 수 있습니다.

## 모델 배포 { #deploy-the-model }

TokenFlash 문서의 **[모델 배포](../user-guide/model-deployment-management.md#deploy-model)** 절을 참고해 모델을 배포합니다.

## API 접속 정보 { #api-access-info }

1. TokenFlash 웹 콘솔에 로그인합니다.
2. **모델 라우트** 페이지를 엽니다.
3. 대상 모델 오른쪽의 메뉴에서 **API 접속 정보**를 선택합니다.

다음 정보를 기록합니다. API 키가 없다면 화면 안내에 따라 만듭니다.

* **접속 URL**
* **API 키**

## n8n 설치 { #install-n8n }

n8n 공식 문서에 따라 직접 설치하거나 n8n Cloud를 이용합니다. [https://docs.n8n.io/hosting/](https://docs.n8n.io/hosting/)

## n8n에 TokenFlash 연결 { #integrating-tokenflash-in-n8n }

TokenFlash는 OpenAI 호환 API를 제공하므로 n8n의 OpenAI 노드에서 바로 설정할 수 있습니다.

1. n8n에 **Credential** 추가

   ![](../assets/integrations/n8n-04.png)

   추가가 완료되면 다음과 같이 표시됩니다.

2. TokenFlash 인증 정보 사용

   ![](../assets/integrations/n8n-06.png)

## 고급 AI 워크플로 만들기 { #build-advanced-ai-workflows }

여러 앱의 노드와 AI를 결합해 작업을 자동화하는 방법은 n8n 공식 문서에서 확인하세요. [https://docs.n8n.io/advanced-ai/](https://docs.n8n.io/advanced-ai/)
