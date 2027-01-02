---
hide:
  - toc
---

# tokenflash copy-images { #tokenflash-copy-images }

https://github.com/containers/skopeo.을 사용해 이미지를 다른 레지스트리로 복사합니다.

```bash
tokenflash copy-images [OPTIONS]

```

## 설정 { #configurations }

| <div style="width:220px">옵션</div> | <div style="width:120px">기본값</div> | 설명 |
|-----------------------------------------------------------------------|-----------------------------------------------------------------|-------------------------------------------------------------------------|
| `--backend` `{cann,corex,cuda,dtk,hggc,maca,musa,neuware,rocm}` | (비어 있음) | 백엔드 이름으로 tokenflash/runner 이미지를 필터링합니다. |
| `--backend-version` `BACKEND_VERSION` | (비어 있음) | 백엔드 버전이 정확히 일치하는 tokenflash/runner 이미지만 표시합니다. |
| `--backend-version-prefix` `BACKEND_VERSION_PREFIX` | (비어 있음) | 백엔드 버전 접두사로 tokenflash/runner 이미지를 필터링합니다. |
| `--backend-variant` `BACKEND_VARIANT` | (비어 있음) | 백엔드 변형에 따라 tokenflash/runner 이미지를 필터링합니다. |
| `--service` `{voxbox,vllm,mindie,sglang}` | (비어 있음) | 서비스 이름으로 tokenflash/runner 이미지를 필터링합니다. |
| `--service-version` `SERVICE_VERSION` | (비어 있음) | 서비스 버전이 정확히 일치하는 tokenflash/runner 이미지만 표시합니다. |
| `--service-version-prefix` `SERVICE_VERSION_PREFIX` | (비어 있음) | 서비스 버전 접두사로 tokenflash/runner 이미지를 필터링합니다. |
| `--repository` `REPOSITORY` | (비어 있음) | 저장소 이름으로 이미지를 필터링합니다. |
| `--platform` `{linux/amd64,linux/arm64}` | (비어 있음) | 플랫폼별로 이미지를 필터링합니다. |
| `--deprecated` |  | 더 이상 권장하지 않는 이미지도 목록에 포함합니다. |
| `--max-workers` `MAX_WORKERS` | `1` | 이미지를 동시에 복사할 때 사용할 최대 작업 스레드 수 |
| `--max-retries` `MAX_RETRIES` | `1` | 이미지 한 개를 복사할 때의 최대 재시도 횟수 |
| `--source`, `--src` `SOURCE` | `docker.io` | 원본 레지스트리 |
| `--source-namespace`, `--src-namespace` `SOURCE_NAMESPACE` | (비어 있음) | 원본 레지스트리의 네임스페이스 |
| `--source-username`, `--src-user` `SOURCE_USERNAME` | (환경 변수 `SOURCE_USERNAME`) | 원본 레지스트리 인증용 사용자 이름 |
| `--source-password`, `--src-passwd` `SOURCE_PASSWORD` | (환경 변수 `SOURCE_PASSWORD`) | 원본 레지스트리 인증용 비밀번호 또는 토큰 |
| `--destination`, `--dest` `DESTINATION` | `docker.io`(환경 변수 `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY`) | 대상 레지스트리 |
| `--destination-namespace`, `--dest-namespace` `DESTINATION_NAMESPACE` | (환경 변수 `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE`) | 대상 레지스트리의 네임스페이스 |
| `--destination-username`, `--dest-user` `DESTINATION_USERNAME` | (환경 변수 `DESTINATION_USERNAME`) | 대상 레지스트리 인증용 사용자 이름 |
| `--destination-password`, `--dest-passwd` `DESTINATION_PASSWORD` | (환경 변수 `DESTINATION_PASSWORD`) | 대상 레지스트리 인증용 비밀번호 또는 토큰 |
