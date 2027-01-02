# 클러스터 배포 업그레이드 { #upgrade-a-cluster-deployment }

`TOKENFLASH_IMAGE`에 직접 빌드하거나 검증한 이미지의 전체 참조를 지정합니다. 고정된 태그 또는 다이제스트를 포함하세요. 로컬에 이미지가 있는지 먼저 확인하고 없을 때만 가져옵니다. 서버와 워커에는 같은 버전을 사용합니다.

TokenFlash는 워커 노드를 [클러스터](../user-guide/cluster-management.md) 단위로 관리합니다. 이 페이지에서는 TokenFlash 서버를 업그레이드한 후 클러스터의 워커를 업그레이드하는 방법을 설명합니다.

!!! note

    1. 먼저 TokenFlash **서버**를 업그레이드한 다음 클러스터 배포를 업그레이드합니다. [Docker로 업그레이드](docker.md) 또는 [Helm으로 업그레이드](helm.md)를 참고하세요.

    2. 워커를 서버와 **같은 버전**으로 업그레이드합니다. 안정 버전의 서버에 `main` 브랜치의 개발 버전이나 릴리스 후보(RC) 버전의 워커 이미지를 혼용하지 마세요.

업그레이드 절차는 처음 클러스터를 배포한 방식에 따라 다릅니다([클러스터 관리](../user-guide/cluster-management.md) 참고). Docker 클러스터는 새 이미지로 다시 배포하고, Kubernetes 클러스터는 새 이미지를 지정한 매니페스트를 다시 적용합니다.

## Docker 클러스터 { #docker-cluster }

Docker 클러스터의 워커는 **노드 추가** 단계에서 받은 `docker run` 명령으로 시작한 컨테이너에서 실행됩니다. 워커마다 새 이미지를 가져오고 기존 컨테이너를 제거한 후 이전과 **같은 인수와 볼륨**으로 다시 생성합니다.

각 워커에서 실행 중인 작업이 끝나면 해당 클러스터에서 새로 생성한 명령으로 워커를 다시 생성합니다. 워커 이름과 데이터 볼륨을 유지하고 등록할 서버 URL을 확인합니다. 유효하지 않은 등록 토큰은 다시 발급해야 합니다. 다음 명령은 워커를 중지하지 않고 대상 이미지를 확인합니다.

```bash
docker image inspect "${TOKENFLASH_IMAGE:?}" --format "{{.Id}}" || docker pull "${TOKENFLASH_IMAGE:?}"
```

!!! tip

    대상 버전에 맞는 최신 `docker run` 명령은 TokenFlash 웹 콘솔에서 확인할 수 있습니다. **클러스터** 페이지에서 클러스터의 **노드 추가** 단계를 열고 생성된 **시작 명령**을 복사하세요.

### 기존 Docker 워커에서 추적 활성화 { #enable-tracing-on-existing-docker-workers }

서버에서 내장 Tempo를 활성화한 경우 업그레이드한 Docker 워커는 `4317` 포트를 외부에 공개할 필요 없이 인증된 서버 API로 추적 데이터를 자동 전송합니다. 내장 Tempo를 사용하려면 서버와 Tempo 간 상호 TLS 인증이 필요합니다.

외부 수신기로 전환하려면 먼저 서버 컨테이너를 다시 생성합니다. 이때 `TOKENFLASH_TRACE_OTLP_ENDPOINT=<server-reachable-host>:<port>`을 지정하고 `TOKENFLASH_TRACE_INGEST_URL`은 설정하지 않습니다. 그런 다음 각 워커 컨테이너에 `-e TOKENFLASH_TRACE_OTLP_ENDPOINT=<worker-reachable-host>:<port>`을 지정해 다시 생성합니다. 같은 워커로 인식되도록 기존 워커 이름과 데이터 볼륨을 유지합니다.

업그레이드 후 기존 모델 인스턴스를 재시작하면 각 인스턴스 전용 추적 인증 정보가 적용됩니다.

## Kubernetes 클러스터 { #kubernetes-cluster }

Kubernetes 클러스터의 워커는 클러스터 등록 시 적용한 매니페스트에 따라 DaemonSet으로 배포됩니다. 업그레이드하려면 새 버전에 맞게 생성된 매니페스트를 다시 적용합니다.

1. **클러스터** 페이지에서 업그레이드할 Kubernetes 클러스터를 찾습니다.
2. 작업 열에서 더 보기(…) 버튼을 클릭한 후 **클러스터 등록**을 선택합니다.
3. **시작 명령** 단계까지 진행해 생성된 명령을 복사합니다.
4. `kubectl`이 설치되어 있고 대상 클러스터의 `kubeconfig`가 설정된 환경에서 명령을 실행합니다. 새 매니페스트가 적용되고 워커 DaemonSet이 새 버전으로 순차 업데이트됩니다.

워커 Pod가 모두 `Ready` 상태가 되면 클러스터가 새 버전으로 실행됩니다.

워커 전용 Helm 릴리스는 생성된 등록 설정을 다시 적용하거나, 워커와 추론 컨테이너에서 접근할 수 있는 수신기 주소를 `tracing.endpoint`에 지정합니다. 로그 내보내기는 `logging.endpoint`으로 따로 설정합니다. [Helm 설정](../user-guide/observability.md#configure-helm)을 참고하세요.

## 클라우드 공급자 클러스터 { #cloud-provider-cluster }

DigitalOcean 등 클라우드 공급자가 프로비저닝한 클러스터에서는 cloud-init이 워커 노드를 초기화하면서 `/var/lib/tokenflash/config.yaml`에 설정을 기록합니다. 그런 다음 `/opt/tokenflash-run-worker.sh`로 `tokenflash-worker` 컨테이너를 시작합니다. 기존 노드를 업그레이드하려면 SSH로 접속해 기존 설정과 볼륨을 유지한 채 새 이미지로 컨테이너를 다시 생성합니다.

```bash
# SSH into the worker node, then:
NEW_IMAGE="${TOKENFLASH_IMAGE:?}"

set -e
docker image inspect "$NEW_IMAGE" >/dev/null || docker pull "$NEW_IMAGE"
docker stop -t 60 tokenflash-worker
docker rm tokenflash-worker

docker run -d --name tokenflash-worker \
  -e "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME=tokenflash-worker" \
  --restart=unless-stopped \
  --privileged \
  --network=host \
  -v /var/lib/tokenflash:/var/lib/tokenflash \
  -v /var/run/docker.sock:/var/run/docker.sock \
  "$NEW_IMAGE" \
  --config-file=/var/lib/tokenflash/config.yaml
```

!!! note

    워커 풀 확장 등으로 **새로 프로비저닝하는 노드**에도 새 버전을 사용하려면 웹 콘솔에서 클러스터 이미지 설정도 변경합니다. [클러스터 관리](../user-guide/cluster-management.md#operating-worker-pools)를 참고하세요.
