# API 참조 { #api-reference }

TokenFlash에는 Swagger UI가 포함되어 있습니다. 브라우저에서 `<tokenflash-server-url>/docs`를 열어 API 명세를 확인하고 직접 호출할 수 있습니다.

## 배포 백엔드 { #deployment-backends }

**API 클라이언트에 영향을 주는 호환성 변경입니다.** `POST /v2/models` 요청은 `backend` 필드를 명시해야 합니다(예: `"backend": "vLLM"`). 필드를 생략하거나 `null`, 빈 문자열 또는 공백만 전달하면 HTTP 422를 반환합니다. 모델 평가와 카탈로그 추천은 백엔드를 생략할 수 있습니다.

`PUT /v2/models/{id}` 요청에서 `backend`를 생략하면 기존 엔진을 유지합니다. 설정된 백엔드를 지우기 위해 `null`이나 빈 이름을 보내면 HTTP 400을 반환합니다.

기존 배포나 이전 형식의 YAML에서 백엔드가 누락되었거나 `null` 또는 빈 문자열이면 GGUF 파일에는 `Custom`을, 나머지 파일에는 `vLLM`을 사용합니다. 내보낸 결과에는 실제 적용된 백엔드가 포함됩니다.

수동으로 선택한 GPU 풀에 저장된 `gpu_selector.gpus_per_replica` 값이 엔진의 병렬도와 맞지 않으면 값을 지워 복제본당 GPU 수를 다시 계산하거나 직접 지정합니다. 예를 들어 GPU 4개를 선택하고 `--tensor-parallel-size=2`만 지정했다면 복제본당 GPU 수를 `2`로 설정합니다.
