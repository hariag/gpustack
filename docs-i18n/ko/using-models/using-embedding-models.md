# 임베딩 모델 사용 { #using-embedding-models }

**텍스트 임베딩**은 텍스트의 의미를 수치로 표현하여 서로 다른 텍스트 간의 관계와 유사성을 파악할 수 있게 합니다. 텍스트를 연속 공간의 벡터로 변환하면 의미가 비슷한 텍스트는 서로 가까이 위치합니다. 자연어 처리, 정보 검색, 추천 시스템 등에 널리 사용됩니다.

이 가이드에서는 TokenFlash에 임베딩 모델을 배포한 후 해당 모델로 텍스트 임베딩을 생성하는 방법을 설명합니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 조건을 확인하세요.

- TokenFlash가 설치되어 실행 중이어야 합니다. 아직 설치하지 않았다면 [빠른 시작 가이드](../quickstart.md)를 참고하세요.
- 모델 파일을 다운로드하려면 Hugging Face에 접근할 수 있어야 합니다.

## 1단계. 모델 배포 { #step-1-deploy-the-model }

모델 카탈로그에서 다음 절차에 따라 모델을 배포합니다.

1. TokenFlash에서 **모델 카탈로그** 페이지로 이동합니다.
2. 모델 목록 페이지의 드롭다운에서 **텍스트 임베딩**을 선택해 목록을 필터링합니다.
3. 모델 설명과 최대 컨텍스트 길이, 지원되는 모델 크기를 확인합니다.

배포 후 **모델 배포** 페이지에서 모델의 배포 상태를 확인할 수 있습니다.

## 2단계. API 키 생성 { #step-2-generate-an-api-key }

TokenFlash API로 텍스트 임베딩을 생성하려면 API 키가 필요합니다.

1. **접근 제어** > **API 키** 페이지로 이동합니다.
2. **API 키 추가** 버튼을 클릭합니다.
3. API 키 이름을 입력하고 **저장** 버튼을 클릭합니다.
4. 생성된 API 키를 복사합니다. 키는 한 번만 표시되므로 안전한 곳에 보관하세요.

## 3단계. 텍스트 임베딩 생성 { #step-3-generate-text-embeddings }

모델을 배포하고 API 키를 준비하면 TokenFlash API로 텍스트 임베딩을 생성할 수 있습니다. 다음은 `curl`을 사용하는 예시입니다.

```bash
export SERVER_URL=<your-server-url>
export TOKENFLASH_API_KEY=<your-api-key>
curl $SERVER_URL/v1/embeddings \
-H "Content-Type: application/json" \
-H "Authorization: Bearer ${TOKENFLASH_API_KEY}" \
-d '{
  "model": "qwen3-embedding-4b",
  "input": "The food was delicious and the waiter...",
  "encoding_format": "float"
}'
```

`<your-server-url>`은 TokenFlash 서버 URL로, `<your-api-key>`는 이전 단계에서 생성한 API 키로 바꾸세요.

응답 예시

```json
{
  "data": [
    {
      "embedding": [
        -0.012189436703920364, 0.016934078186750412, 0.003965042531490326,
        -0.03453584015369415, -0.07623119652271271, -0.007116147316992283,
        0.11278388649225235, 0.019714849069714546, 0.010370955802500248,
        -0.04219457507133484, -0.029902394860982895, 0.01122555136680603,
        0.022912170737981796, 0.031186765059828758, 0.006303929258137941,
        # ... additional values
      ],
      "index": 0,
      "object": "embedding"
    }
  ],
  "model": "qwen3-embedding-4b",
  "object": "list",
  "usage": {
    "prompt_tokens": 9,
    "total_tokens": 9,
    "completion_tokens": 0,
    "prompt_tokens_details": null
  }
}
```
