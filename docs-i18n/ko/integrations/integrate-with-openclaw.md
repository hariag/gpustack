# OpenClaw 연동 { #integrating-with-openclaw }

[OpenClaw](https://openclaw.ai/)는 로컬 기기에서 실행되는 개인용 AI 어시스턴트로, Telegram, WhatsApp, Slack, Discord 등의 채널에서 대화를 지원합니다.

## 모델 배포 { #deploy-the-model }

TokenFlash 문서의 [**모델 배포**](../user-guide/model-deployment-management.md#deploy-model) 절을 참고해 모델을 배포합니다.

## API 접속 정보 { #api-access-info }

1. TokenFlash 웹 콘솔에 로그인합니다.
2. **모델 라우트** 페이지를 엽니다.
3. 대상 모델 오른쪽의 메뉴에서 **API 접속 정보**를 선택합니다.

다음 정보를 기록합니다. API 키가 없다면 화면 안내에 따라 만듭니다.

* **접속 URL**
* **모델 이름**
* **API 키**

## OpenClaw 설치 { #install-openclaw }

OpenClaw 공식 문서에 따라 설치합니다. [https://docs.openclaw.ai/install](https://docs.openclaw.ai/install)

## OpenClaw에서 TokenFlash 설정 { #configure-tokenflash-in-openclaw }

1. 대화형 설정 마법사를 실행합니다.

   ```bash
   openclaw onboard --install-daemon
   ```

2. **Model / Auth Provider**에서 **Custom Provider**를 선택합니다.

   ![](../assets/integrations/openclaw-03.png)

3. 안내에 따라 TokenFlash 접속 정보를 입력합니다.

    * **API Base URL**에 접속 URL을 입력합니다.
    * **API Key**에 API 키를 입력합니다.
    * **Model ID**에 모델 라우트 이름을 입력합니다.

설정이 끝나면 OpenClaw가 TokenFlash를 통해 해당 모델을 호출해 추론합니다.

## 채널 설정 { #configure-channels }

OpenClaw 공식 문서에 따라 사용할 채널을 설정합니다. [https://docs.openclaw.ai/channels](https://docs.openclaw.ai/channels)
