# MaxKB 연동 { #integrate-with-maxkb }

MaxKB를 TokenFlash와 연동하면 로컬에 배포한 **대규모 언어 모델, 임베딩 모델, 재순위화 모델**로 지식 베이스를 활용하는 AI 어시스턴트를 만들 수 있습니다.

## 모델 배포 { #deploying-models }

1. TokenFlash UI의 **모델 배포** 페이지에서 **모델 배포**를 클릭하고 필요한 모델을 배포합니다. 다음은 모델 예시입니다.

* `qwen3.5-35b-a3b`

* `qwen3-embedding-4b`

* `qwen3-reranker-4b`

2. 배포 후 **체험 센터**에서 모델을 테스트할 수 있습니다.

## 모델 접속 정보 확인 { #obtain-model-access-information }

1. TokenFlash 사이드바에서 **모델 라우트**를 엽니다.

2. 라우트 옆의 **더 보기** 메뉴에서 **API 접속 정보**를 선택합니다.

다음 정보를 기록합니다.

```
Base URL
Model Name
API Key
```

예시

```
Base URL: http://your-tokenflash-url/v1

Model Name:
qwen3.5-35b-a3b
qwen3-embedding-4b
qwen3-reranker-4b

API Key:
tokenflash_xxxxxxxxxxxxx
```

!!! note

    화면의 안내에 따라 API 키를 생성할 수 있습니다.

## MaxKB 배포 { #deploy-maxkb }

Docker로 MaxKB를 배포할 수 있습니다.

```bash
docker run -d \
  --name maxkb \
  --restart always \
  -p 8080:8080 \
  -v ~/.maxkb:/opt/maxkb \
  1panel/maxkb
```

기본 로그인 정보

```
admin / MaxKB@123..
```

![](../assets/integrations/maxkb/50.png)

처음 로그인한 후 안내에 따라 비밀번호를 변경합니다.

## MaxKB에 TokenFlash 연결 { #integrating-tokenflash-into-maxkb }

1. MaxKB 화면 상단 메뉴에서 **Model**을 엽니다.

![](../assets/integrations/maxkb/51.png)

2. **Add Model**을 클릭하고 모델을 설정합니다.

![](../assets/integrations/maxkb/52.png)
![](../assets/integrations/maxkb/53.png)

모델 설정 시 다음 사항을 확인하세요.

* **Base Model**에 TokenFlash의 모델 라우트 이름을 정확하게 입력합니다.
* **API URL**: `http://your-tokenflash-url/v1`
* **API Key**에 TokenFlash에서 만든 API 키를 입력합니다.

!!! note

    **Base Model을 입력하고 Enter 키를 누르면** `API URL`과 **API 키** 항목이 나타납니다.

3. 같은 방법으로 임베딩 모델과 재순위화 모델을 추가합니다.

* `qwen3-embedding-4b`

  ![](../assets/integrations/maxkb/56.png)

* `qwen3-reranker-4b`

  **qwen3-reranker-4b**는 **Generic Proxy**를 켭니다.

  MaxKB에서 다음 엔드포인트를 사용하기 때문입니다.

  ```
  /v2/rerank
  ```

  ![](../assets/integrations/maxkb/57.png)

설정을 마치면 모델 목록에 추가한 모델이 표시됩니다.

![](../assets/integrations/maxkb/58.png)

## 지식 베이스 만들기 { #create-a-knowledge-base }

1. **Knowledge** 페이지를 엽니다.

2. **Create**를 클릭하고 **Web Knowledge**를 선택합니다.

![](../assets/integrations/maxkb/59.png)

3. 문서 URL이나 다른 데이터 원본을 입력합니다. MaxKB가 콘텐츠를 자동으로 수집하고 분석합니다.

수집이 완료되면 결과를 확인합니다.

## AI 에이전트 만들기 { #create-an-ai-agent }

1. **Agent** 페이지를 엽니다.

2. **Create**를 클릭해 에이전트를 만듭니다.

![](../assets/integrations/maxkb/62.png)

3. 다음 항목을 설정합니다.

* 대화 모델
* 지식 베이스
* 검색 설정

4. **Publish**를 클릭해 에이전트를 활성화합니다.

## 지식 베이스를 활용한 대화 { #chat-with-the-knowledge-base }

대화 화면을 열어 어시스턴트와 대화합니다.

이제 어시스턴트가 연결된 지식 베이스와 TokenFlash에 배포한 모델을 활용해 질문에 답할 수 있습니다.
