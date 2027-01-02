---
hide:
  - toc
---

# tokenflash load-images { #tokenflash-load-images }

https://github.com/containers/skopeo.을 사용해 OCI 또는 Docker 아카이브에서 로컬 컨테이너 이미지 저장소로 이미지를 불러옵니다.

```bash
tokenflash load-images [OPTIONS] [input]

```

## 설정 { #configurations }

| <div style="width:220px">옵션</div> | <div style="width:120px">기본값</div> | 설명 |
| --------------------------------------------------------------------- | --------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `--repository` `REPOSITORY` | (비어 있음) | 저장소 이름으로 이미지를 필터링합니다. |
| `--platform` `{linux/amd64,linux/arm64}` | (비어 있음) | 플랫폼별로 이미지를 필터링합니다. |
| `--deprecated` |  | 더 이상 권장하지 않는 이미지도 목록에 포함합니다. |
| `--max-workers` `MAX_WORKERS` | `1` | 이미지를 동시에 복사할 때 사용할 최대 작업 스레드 수 |
| `--max-retries` `MAX_RETRIES` | `1` | 이미지 한 개를 복사할 때의 최대 재시도 횟수 |
| `--destination`, `--dest` `DESTINATION` | `docker.io`(환경 변수 `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY`) | 대상 레지스트리를 재지정합니다. |
| `--destination-namespace`, `--dest-namespace` `DESTINATION_NAMESPACE` | (환경 변수 `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE`) | 대상 레지스트리의 네임스페이스를 재지정합니다. |
| `--archive-format` `{oci,docker}` | `oci` | 아카이브 형식 |
| `--storage` `{docker,podman}` | `docker` | 이미지를 불러올 컨테이너 이미지 저장소 |
| `input` | (현재 작업 디렉터리) | 이미지를 불러올 입력 디렉터리 |
