# Helm으로 업그레이드 { #upgrade-via-helm }

`helm upgrade`로 Kubernetes에 설치한 TokenFlash를 업그레이드할 수 있습니다.

다음 업그레이드 절차는 처음으로 Helm 배포를 지원한 TokenFlash v2.2.0 이상에만 적용됩니다.

!!! note

    Higress를 사용한 Kubernetes 환경에서 TokenFlash 배포 및 업그레이드는 현재 **실험적 기능**입니다.

!!! warning

    **먼저 백업하세요.** 업그레이드하기 전에 데이터베이스를 백업하는 것이 좋습니다.

    내장 PostgreSQL 데이터는 서버의 PVC(`tokenflash-data-dir-<release-name>-server-0`)에 저장됩니다. 예를 들어 기본 릴리스 이름이 `tokenflash-server`이면 PVC 이름은 `tokenflash-data-dir-tokenflash-server-server-0`입니다. 이 볼륨은 서버 Pod 내부의 `/var/lib/tokenflash`에 마운트되며 PostgreSQL 데이터 디렉터리의 상대 경로는 `postgresql/data`입니다. 업그레이드 전에 백업합니다.

    외부 데이터베이스(`server.externalDatabaseURL`)를 사용한다면 해당 공급자의 백업 절차를 따르세요.

!!! note

    데이터베이스와 별도로 Helm 설정값과 `TOKENFLASH_SYSTEM_SETTINGS_KEY`가 포함된 Secret을 백업합니다.

    현재 버전에서 설정 기능을 지원한다면 기존 차트 버전과 설정값을 유지한 채 `helm upgrade`를 먼저 실행합니다. 이때 [`--set-string server.environmentConfig.TOKENFLASH_SYSTEM_SETTINGS_READ_ONLY=true`](../environment-variables.md#authentication-security)를 추가합니다. 서버 Pod가 모두 읽기 전용 모드로 재시작되면 버전을 업그레이드합니다.

    모든 복제본에서 같은 키와 배포 옵션을 유지합니다. 배포 옵션이 활성 상태인 설정 그룹의 값을 덮어쓰는 경우 새 복제본은 준비 상태에 도달하기 전에 중단됩니다. 충돌하는 옵션을 되돌리고 다시 시도하세요. 업그레이드 중에는 읽기 전용 모드를 유지합니다. 모든 서버를 업그레이드한 후 웹 콘솔을 업데이트하고 해당 옵션을 `false`로 변경한 다음 서버의 순차 업데이트가 끝날 때까지 기다립니다.

    Loki 쿼리 URL만 지원하는 버전으로 롤백하려면 쓰기가 허용된 상태에서 현재 웹 콘솔의 쿼리 인증 정보를 먼저 지웁니다. 설정 기능이 없는 버전으로 롤백하려면 배포 설정에서 필요한 연동을 복원합니다.

## Helm 업그레이드 시 추적 데이터 저장 { #trace-storage-on-helm-upgrades }

내장 Tempo를 사용하는 경우 각 서버 Pod에서 워커의 추적 데이터를 수신할 TCP `30082` 포트를 확보해야 합니다. 포트가 충돌하면 서버가 시작되지 않습니다. 다른 내부 포트를 사용하려면 업그레이드 전에 설정 파일의 `server.environmentConfig.TOKENFLASH_TRACE_INGEST_PORT`에 포트를 지정합니다. 추적을 끄려면 `tracing.enabled=false`로 설정합니다.

내장 Tempo는 별도 워크로드로 실행됩니다. 서버 Pod에서 Tempo를 실행하던 릴리스를 업그레이드하면 새 Tempo 워크로드는 별도의 볼륨을 사용합니다. 기존 `<data_dir>/tempo` 파일은 서버 데이터 볼륨에 남습니다. 과거 추적 데이터를 보존해야 한다면 이 파일을 따로 백업하세요.

새 Tempo Pod는 기본적으로 `emptyDir`을 사용하므로 Pod를 교체할 때마다 빈 추적 저장소로 시작합니다. 이후 Pod를 교체해도 추적 데이터를 보존하려면 업그레이드 전에 `tracing.tempo.existingClaim`에 기존 PVC를 지정합니다. [Helm 설정](../user-guide/observability.md#configure-helm)을 참고하세요.

## 릴리스 업그레이드 { #upgrade-the-release }

내장 Tempo에 `tracing.tempo.queryTLSSecretName`을 설정했다면 업그레이드 전에 해당 Secret을 업데이트하세요. `tls.crt`와 `tls.key`의 값이 각각 `client.crt` 및 `client.key`와 같아야 합니다. 기본 제공 Higress는 이 별칭을 사용해 Tempo에 인증합니다.

검증한 소스 버전의 `charts/tokenflash-chart`를 사용합니다. 차트와 애플리케이션의 버전은 별도로 관리됩니다. `TOKENFLASH_REGISTRY`에 레지스트리 호스트를, `TOKENFLASH_IMAGE_TAG`에 고정된 태그를, `TOKENFLASH_VALUES`에 검토한 설정 파일의 경로를 지정합니다. 저장소 루트에서 다음 예제를 실행합니다. 서버 릴리스 이름이 `tokenflash` 또는 `tokenflash-server`인 항목이 한 개일 때만 진행합니다.

```bash
RELEASE_NAME=$(kubectl get statefulset -n tokenflash-system \
  -o jsonpath='{range .items[*]}{.metadata.annotations.meta\.helm\.sh/release-name}{"\n"}{end}' \
  | grep -E '^tokenflash(-server)?$' | sort -u)
[ "$(printf '%s\n' "$RELEASE_NAME" | grep -c .)" -eq 1 ] \
  || { echo "expected one TokenFlash server release in tokenflash-system, got: '$RELEASE_NAME'" >&2; false; } \
  && helm upgrade "$RELEASE_NAME" ./charts/tokenflash-chart \
    --namespace tokenflash-system \
    --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
    --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
    -f "${TOKENFLASH_VALUES:?}"
```

!!! warning

    릴리스가 여러 개라면 먼저 네임스페이스와 Helm 어노테이션을 확인합니다. PVC와 데이터 경로가 이전한 데이터를 가리키는지 확인하세요. Helm 업그레이드 시 볼륨이 자동 복사되거나 기존 등록 인증 정보가 자동 변환되지는 않습니다.

## 서버 및 워커 업그레이드 순서 { #server-and-worker-ordering }

TokenFlash 서버는 `StatefulSet`으로, 차트에서 관리하는 워커는 `DaemonSet`으로 배포됩니다. 릴리스를 업그레이드하면 둘 다 새 이미지로 순차 업데이트됩니다. **같은 릴리스**에 속한 경우 `helm upgrade` 한 번으로 서버를 먼저 업그레이드한 후 워커를 업그레이드하는 순서를 보장할 수 없습니다. 순서를 엄격히 지켜야 하는 환경에서는 서버 Pod가 준비 상태가 될 때까지 워커 Pod의 업데이트를 보류하세요.

```bash
kubectl rollout status "statefulset/${RELEASE_NAME:?}-server" -n tokenflash-system
```

웹 콘솔로 추가한 Docker 또는 Kubernetes 클러스터처럼 차트 외부에서 등록한 워커는 이 Helm 릴리스가 관리하지 않습니다. [클러스터 배포 업그레이드](cluster.md) 절차에 따라 업그레이드하세요.
