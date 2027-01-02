# 재순위화 모델 사용 { #using-reranker-models }

**재순위화 모델**은 질의와의 관련성을 기준으로 항목의 순위를 다시 매기는 모델입니다. 검색 시스템에서는 초기 검색 결과를 재정렬해 사용자의 의도에 부합하는 문서를 우선 표시합니다. 검색 엔진, 추천 시스템, 질의응답 등에서 결과의 정확도를 높이는 데 유용합니다.

이 가이드에서는 TokenFlash에서 재순위화 모델을 배포하고 사용하는 방법을 설명합니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 조건을 확인하세요.

- TokenFlash가 설치되어 실행 중이어야 합니다. 아직 설치하지 않았다면 [빠른 시작 가이드](../quickstart.md)를 참고하세요.
- 모델 파일을 다운로드하려면 Hugging Face에 접근할 수 있어야 합니다.

## 1단계. 모델 배포 { #step-1-deploy-the-model }

모델 카탈로그에서 다음 절차에 따라 모델을 배포합니다.

1. TokenFlash에서 **모델 카탈로그** 페이지로 이동합니다.
2. 모델 목록 페이지의 드롭다운에서 **텍스트 재순위화**를 선택해 목록을 필터링합니다.
3. 모델 설명과 최대 컨텍스트 길이, 지원되는 모델 크기를 확인합니다.

배포 후 **모델 배포** 페이지에서 모델의 배포 상태를 확인할 수 있습니다.

## 2단계. API 키 생성 { #step-2-generate-an-api-key }

TokenFlash API로 모델을 호출하려면 먼저 API 키를 생성해야 합니다.

1. **접근 제어** > **API 키** 페이지로 이동합니다.
2. **API 키 추가** 버튼을 클릭합니다.
3. API 키 이름을 입력하고 **저장** 버튼을 클릭합니다.
4. 생성된 API 키를 복사합니다. 키는 한 번만 표시되므로 안전한 곳에 보관하세요.

## 3단계. 문서 재순위화 { #step-3-reranking }

모델을 배포하고 API 키를 준비하면 TokenFlash API로 문서 목록의 순위를 다시 매길 수 있습니다. 다음은 `curl`을 사용하는 예시입니다.

```bash
export SERVER_URL=<your-server-url>
export TOKENFLASH_API_KEY=<your-api-key>
curl $SERVER_URL/v1/rerank \
    -H "Content-Type: application/json" \
    -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
    -d '{
        "model": "qwen3-reranker-4b",
        "query": "What is a panda?",
        "top_n": 3,
        "documents": [
            "hi",
            "it is a bear",
            "The giant panda (Ailuropoda melanoleuca), sometimes called a panda bear or simply panda, is a bear species endemic to China."
        ]
    }' | jq
```

`<your-server-url>`은 TokenFlash 서버 URL로, `<your-api-key>`는 이전 단계에서 생성한 API 키로 바꾸세요.

응답 예시

```json
{
  "model": "qwen3-reranker-4b",
  "object": "list",
  "results": [
    {
      "index": 0,
      "document": {
        "text": "hi",
        "multi_modal": null
      },
      "relevance_score": 0.9996911287307739
    },
    {
      "index": 2,
      "document": {
        "text": "The giant panda (Ailuropoda melanoleuca), sometimes called a panda bear or simply panda, is a bear species endemic to China.",
        "multi_modal": null
      },
      "relevance_score": 0.8206241726875305
    },
    {
      "index": 1,
      "document": {
        "text": "it is a bear",
        "multi_modal": null
      },
      "relevance_score": 0.7244728803634644
    }
  ],
  "usage": {
    "total_tokens": 51
  }
}
```
