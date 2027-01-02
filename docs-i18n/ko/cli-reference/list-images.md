---
hide:
  - toc
---

# tokenflash list-images { #tokenflash-list-images }

이미지 목록을 표시합니다.

```bash
tokenflash list-images [OPTIONS]

```

## 설정 { #configurations }

| <div style="width:220px">옵션</div> | <div style="width:120px">기본값</div> | 설명 |
|-----------------------------------------------------------------|----------------------------------------|------------------------------------------------------------------------------------|
| `--backend` `{cann,corex,cuda,dtk,hggc,maca,musa,neuware,rocm}` | (비어 있음) | 백엔드 이름으로 tokenflash/runner 이미지를 필터링합니다. |
| `--backend-version` `BACKEND_VERSION` | (비어 있음) | 백엔드 버전이 정확히 일치하는 tokenflash/runner 이미지만 표시합니다. |
| `--backend-version-prefix` `BACKEND_VERSION_PREFIX` | (비어 있음) | 백엔드 버전 접두사로 tokenflash/runner 이미지를 필터링합니다. |
| `--backend-variant` `BACKEND_VARIANT` | (비어 있음) | 백엔드 변형에 따라 tokenflash/runner 이미지를 필터링합니다. |
| `--service` `{voxbox,vllm,mindie,sglang}` | (비어 있음) | 서비스 이름으로 tokenflash/runner 이미지를 필터링합니다. |
| `--service-version` `SERVICE_VERSION` | (비어 있음) | 서비스 버전이 정확히 일치하는 tokenflash/runner 이미지만 표시합니다. |
| `--service-version-prefix` `SERVICE_VERSION_PREFIX` | (비어 있음) | 서비스 버전 접두사로 tokenflash/runner 이미지를 필터링합니다. |
| `--repository` `REPOSITORY` | (비어 있음) | 저장소 이름으로 이미지를 필터링합니다. |
| `--platform` `{linux/amd64,linux/arm64}` | (비어 있음) | 플랫폼별로 이미지를 필터링합니다. |
| `--format {text,json}` | `text` | 출력 형식입니다. 읽기 쉬운 텍스트는 `text`, JSON 배열은 `json`을 지정합니다. |
