# 폐쇄망에 설치 { #air-gapped-installation }

인터넷에 연결되지 않은 폐쇄망(오프라인 환경)에서도 TokenFlash를 설치할 수 있습니다.

서버가 시작되면 이 문서를 직접 제공합니다. 아래의 [문서](#documentation) 항목을 참조하세요.

## 사전 준비 { #prerequisites }

### 드라이버 { #driver }

하드웨어에 맞는 GPU 드라이버가 설치되어 있는지 확인합니다.

드라이버 호환성은 [설치 요구 사항](./requirements.md)을 참조하세요.

### 컨테이너 실행 환경 { #container-running-environment }

[Docker](https://docs.docker.com/engine/install/)를 설치해야 합니다.

시스템에서 컨테이너 툴킷을 지원하는 경우 필요에 따라 NVIDIA Container Toolkit이나 AMD ROCm Container Toolkit 등을 설치하고 구성합니다.

### 컨테이너 이미지 { #container-images }

TokenFlash CLI를 사용해 오프라인 설치에 필요한 컨테이너 이미지를 확인하고 전송한 뒤 가져옵니다. 원본 레지스트리에 접근할 수 있는 시스템에서 이미지를 준비한 다음 격리된 환경으로 옮기세요.

- `tokenflash copy-images` 명령으로 레지스트리 간에 이미지를 동기화합니다.
- `tokenflash save-images` 명령으로 이미지를 다운로드해 로컬에 저장합니다.
- `tokenflash load-images` 명령으로 로컬 패키지에서 이미지를 가져옵니다.
- `tokenflash list-images` 명령으로 현재 버전의 이미지 매니페스트를 확인합니다.

각 CLI 명령의 사용법은 다음과 같습니다.

- **이미지 복사**

배포할 구성 요소와 추론 백엔드의 이미지가 게시된 레지스트리를 확인하세요. [Docker Hub](https://hub.docker.com/)나 [Quay.io](https://quay.io/)를 사용하는 경우 해당 버전의 이미지와 태그가 있는지 먼저 확인합니다.

인터넷에 연결된 시스템에서 필요한 컨테이너 이미지를 내부 레지스트리로 전송하려면 TokenFlash의 `copy-images` 명령을 사용합니다.

인터넷에 연결된 호스트에서 `TOKENFLASH_IMAGE`에 검증한 애플리케이션 이미지를, `TOKENFLASH_REGISTRY`에 내부 레지스트리를 지정합니다. 레지스트리에 인증이 필요하면 `TOKENFLASH_REGISTRY_ENV`에 접근 권한을 제한한 환경 변수 파일의 경로를 지정하고 이 파일에 `DESTINATION_USERNAME`과 `DESTINATION_PASSWORD`를 설정합니다. 인증이 필요 없으면 환경 변수 파일 옵션을 생략하세요. `save-images`로 내보낸 패키지와 함께 애플리케이션 이미지 자체도 오프라인 환경으로 전송해야 합니다.

```bash
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

`Docker Hub`에서 이미지를 가져올 수 없거나 다운로드가 너무 느릴 때 `Quay.io`에 동일한 이미지가 있다면 원본 레지스트리를 `quay.io`로 지정할 수 있습니다.

```bash hl_lines="3"
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --source quay.io \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

!!! note

    이미지 패키지를 나열하고 저장하고 불러올 때 같은 버전을 사용합니다. 패키지를 불러오기 전에 오프라인 호스트의 `TOKENFLASH_IMAGE`에 이미 가져온 애플리케이션 이미지를 지정합니다.

`copy-images`의 자세한 사용법은 [CLI 참조](../cli-reference/copy-images.md)를 확인하세요.

- **이미지 목록 조회**

내부 레지스트리에 직접 접근할 수 없다면 먼저 `TOKENFLASH_IMAGE` 이미지를 가져온 후 `list-images` 명령으로 다운로드할 이미지 목록을 확인할 수 있습니다.

```bash
sudo docker run --rm -it --entrypoint "" \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash list-images
```

!!! note

    이미지 패키지를 나열하고 저장하고 불러올 때 같은 버전을 사용합니다. 패키지를 불러오기 전에 오프라인 호스트의 `TOKENFLASH_IMAGE`에 이미 가져온 애플리케이션 이미지를 지정합니다.

목록에는 지원하는 모든 가속기, 추론 백엔드, 버전, 아키텍처가 포함됩니다. 일부 이미지만 필요하다면 [CLI 참조](../cli-reference/list-images.md)에서 필터 옵션을 확인하세요.

- **이미지 복사 및 불러오기**

대상 환경이 폐쇄망이거나 인터넷에 연결되어 있지 않다면 인터넷에 연결된 시스템에서 필요한 이미지를 다운로드합니다. 그런 다음 오프라인 환경으로 옮겨 불러옵니다.

이 작업에는 TokenFlash의 `save-images` 및 `load-images` 명령을 사용합니다.

**이미지 복사**

인터넷에 연결된 시스템에서 다음 명령을 실행해 필요한 이미지를 다운로드하고 패키지로 묶습니다.

```bash
sudo docker run --rm -it --entrypoint "" \
 -v ./tokenflash-air-gapped:/tokenflash-air-gapped \
 --workdir /tokenflash-air-gapped \
 "${TOKENFLASH_IMAGE:?}" \
 tokenflash save-images \
 --platform linux/amd64 \
 --backend cuda \
 --backend-version 12.9 \
 --service vllm \
 --service-version 0.15.1 \
 --max-workers 3 \
 --max-retries 3
```

지정한 플랫폼, 백엔드, 서비스 구성에 필요한 컨테이너 이미지를 모두 다운로드해 `tokenflash-air-gapped` 디렉터리에 로컬 패키지로 저장합니다. 예제에서는 필터를 적용해 일부 이미지만 다운로드합니다.

!!! note

    이미지 패키지를 나열하고 저장하고 불러올 때 같은 버전을 사용합니다. 패키지를 불러오기 전에 오프라인 호스트의 `TOKENFLASH_IMAGE`에 이미 가져온 애플리케이션 이미지를 지정합니다.

필터를 조정하면 필요한 이미지만 다운로드할 수 있습니다. 전체 옵션은 [CLI 참조](../cli-reference/save-images.md)에서 확인하세요.

다운로드가 끝나면 USB 드라이브나 내부 파일 전송 등 적절한 방법으로 생성된 디렉터리를 폐쇄망에 옮깁니다.

**이미지 불러오기**

대상 시스템에서 저장된 이미지를 로컬 컨테이너 런타임으로 불러옵니다.

```bash
sudo docker run --rm -it --entrypoint "" \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume ./tokenflash-air-gapped:/tokenflash-air-gapped \
    --workdir /tokenflash-air-gapped \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash load-images \
    --platform linux/amd64 \
    --max-workers 3 \
    --max-retries 3 \
    /tokenflash-air-gapped
```

이 명령은 지정된 디렉터리의 모든 이미지 패키지를 로컬 Docker 데몬으로 가져와 TokenFlash에서 사용할 수 있게 합니다.

!!! note

    이미지 패키지를 나열하고 저장하고 불러올 때 같은 버전을 사용합니다. 패키지를 불러오기 전에 오프라인 호스트의 `TOKENFLASH_IMAGE`에 이미 가져온 애플리케이션 이미지를 지정합니다.

`load-images`의 자세한 사용법은 [CLI 참조](../cli-reference/load-images.md)를 확인하세요.

### Helm 설치 시 선택적으로 사용하는 Higress 이미지 { #optional-higress-images-for-helm }

Promtail과 Higress 내장 플러그인 서버는 기본적으로 비활성화되어 있습니다. 포함된 Higress 차트에서 둘 중 하나를 활성화하면 해당 이미지를 별도로 미러링하세요. TokenFlash의 `copy-images` 및 `save-images` 명령은 이 이미지를 포함하지 않습니다. `global.hub`만 지정하면 여전히 공개 Higress 레지스트리에서 이미지를 가져옵니다.

- `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/promtail:2.9.4` 이미지를 `myregistry.example.com/higress/promtail:2.9.4`로 미러링합니다.
- `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/plugin-server:2.2.8` 이미지를 `myregistry.example.com/higress/plugin-server:2.2.8`로 미러링합니다.

사용할 구성 요소의 설정을 Helm values 파일에 추가합니다. 다음 예제에서는 두 구성 요소를 모두 활성화합니다.

```yaml
global:
  hub: myregistry.example.com
higress-core:
  global:
    o11y:
      enabled: true
      promtail:
        image:
          repository: myregistry.example.com/higress/promtail
          tag: "2.9.4"
    enablePluginServer: true
  pluginServer:
    hub: myregistry.example.com
    tag: "2.2.8"
```

Promtail의 `repository`에는 전체 저장소 경로를 입력하고 태그는 별도로 지정합니다. 플러그인 서버에서 기본 이미지 이름을 사용할 때 차트는 `/higress/plugin-server` 경로를 `pluginServer.hub` 값 뒤에 붙입니다. 레지스트리 인증이 필요하면 Promtail의 `higress-core.gateway.imagePullSecrets` 및 플러그인 서버의 `higress-core.pluginServer.imagePullSecrets`에 이미지 풀 Secret을 추가합니다.

## 설치 { #installation }

내부 컨테이너 레지스트리에 필요한 이미지를 준비하면 폐쇄망에서 TokenFlash를 설치할 수 있습니다.

```diff
 sudo docker run -d --name tokenflash \
     --restart unless-stopped \
     --stop-timeout 60 \
     -p 80:80 \
     --volume tokenflash-data:/var/lib/tokenflash \
     "${TOKENFLASH_IMAGE:?}" \
+    --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### 인증이 필요한 레지스트리에서 추론 백엔드 이미지 가져오기 { #pulling-inference-backend-images-from-a-secure-registry }

내부 컨테이너 레지스트리에 인증이 필요하면
TokenFlash 워커를 시작할 때 다음 환경 변수를 설정해 실행기 이미지를 가져올 수 있도록 합니다.

레지스트리에 인증이 필요하면 `TOKENFLASH_WORKER_ENV`에 접근 권한을 제한한 환경 변수 파일의 경로를 지정합니다. 파일에 `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME`과 `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD`를 설정하고 워커 컨테이너에 전달합니다.

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env-file "${TOKENFLASH_WORKER_ENV:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### 기본 네임스페이스 이외의 경로에서 추론 백엔드 이미지 가져오기 { #pulling-inference-backend-images-from-non-default-namespace }

내부 레지스트리에서 기본값인 `tokenflash`와 다른 네임스페이스를 사용한다면 TokenFlash 워커를 시작할 때 다음 환경 변수를 설정해야 실행기 이미지를 가져올 수 있습니다.

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE="${TOKENFLASH_NAMESPACE:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"
```

TokenFlash 클러스터에서 관리하는 워커는 `container_namespace` 값을 클러스터의 [워커 구성 YAML](../user-guide/cluster-management.md#worker-configuration-yaml)에서 지정할 수도 있습니다. 이 네임스페이스가 기본 워커, 실행기 및 런타임 이미지에 적용되므로 워커 이미지 저장소만 별도로 지정할 때를 제외하면 `image_repo`를 설정할 필요가 없습니다.

`container_namespace`을 설정하면 워커가 찾는 다른 기본 `tokenflash/*` 이미지에도 적용됩니다. 여기에는 `benchmark-runner` 및 캐시 서비스 이미지가 포함됩니다. 사용하는 워크로드에 필요한 이미지를 모두 미러링하세요.

## 문서 { #documentation }

서버에 이 문서가 포함되어 있고 `/help/`에서 제공되므로 폐쇄망에서도 외부 문서 사이트에 접속할 필요가 없습니다.

```
http://<your_tokenflash_server>/help/
```

서버 이미지를 빌드한 버전의 온라인 문서와 내용이 같으며 오프라인 검색도 지원합니다.
