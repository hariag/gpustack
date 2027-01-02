# 클러스터 및 워커 노드 { #cluster-management }

TokenFlash는 클러스터 단위로 워커를 관리하며 여러 유형의 클러스터를 지원합니다. `DigitalOcean`과 같은 **클라우드 환경**을 통해 클러스터를 만들거나 자체 호스팅 클러스터를 생성한 후 `Docker` 실행 명령으로 워커를 추가할 수 있습니다. 자체 호스팅 `Kubernetes` 클러스터의 모든 노드를 TokenFlash 워커로 등록할 수도 있습니다.

## 클러스터 만들기 { #create-cluster }

1. **리소스 관리**에서 **클러스터**를 열고 **클러스터 추가**를 클릭합니다.
2. 자체 호스팅 환경(`Docker` 또는 `Kubernetes`)이나 클라우드 환경(`DigitalOcean` 또는 `SHUIHUA FUTURE`)을 선택합니다.
3. 조직에서 중복되지 않는 클러스터 이름을 입력합니다. **고급**에서 **TokenFlash 서버 URL**을 확인하고 필요에 따라 노드 설정을 변경합니다.
4. 아래에서 해당 환경의 절차를 따릅니다. 콘솔에 클러스터를 저장하는 것만으로는 노드에 서비스가 설치되지 않습니다.

### Docker 클러스터 만들기 { #create-docker-cluster }

1. `Docker`를 선택한 후 **이름**을 입력하고 **저장**을 클릭합니다. 설명은 선택 사항입니다.
2. **노드 추가**에서 대상 호스트의 GPU 제조사를 선택하고 **다음**을 클릭합니다. 실험적으로 지원하는 하드웨어는 카드에 별도로 표시됩니다.
3. 대상 호스트에서 **환경 점검**에 표시된 명령을 실행합니다. 점검에 실패한 항목을 해결한 후 계속합니다.
4. **매개변수 지정**에서 서버가 접근할 수 있는 **노드 IP**를 지정하거나 **자동 감지**를 선택합니다. 기존 모델 파일을 다시 사용하려면 **추가 볼륨 마운트**를 설정합니다.
5. **명령 실행**에서 스크립트를 복사해 대상 호스트에서 실행합니다. `docker run` 명령을 직접 작성할 때는 `--token` 또는 `TOKENFLASH_TOKEN`으로 등록 토큰을 전달합니다. 토큰이 외부에 노출되지 않도록 주의하세요.

나중에 호스트를 추가하려면 **클러스터**에서 해당 클러스터의 작업 메뉴를 열고 **노드 추가**를 선택한 다음 2–5단계를 반복합니다.

### Kubernetes 클러스터 등록 { #register-kubernetes-cluster }

1. `Kubernetes`를 선택합니다. **설정**에서 **이름**을 입력하고 용도에 따라 **모델 서비스** 또는 **GPU 서비스**를 선택합니다.
2. **고급**을 펼쳐 서버 URL, 네임스페이스, **볼륨 마운트**의 첫 번째 항목을 확인합니다. 예약된 볼륨 이름은 `tokenflash-data-dir`입니다. 컨테이너 경로와 기본 호스트 경로는 모두 `/var/lib/tokenflash`입니다. 기존 클러스터를 편집하기 전에 호스트마다 실제 데이터 디렉터리를 확인합니다. 예약된 볼륨이 누락된 경우 안내에 따라 기존 호스트 경로를 절대 경로로 입력합니다.
3. **저장**을 클릭하고 **클러스터 등록**을 선택합니다. **지금은 건너뛰기**를 선택한 후 나중에 클러스터 목록의 작업 메뉴에서 등록할 수도 있습니다.
4. **하드웨어 유형 선택**에서 사용할 GPU 제조사를 모두 선택합니다. GPU가 없는 노드에도 워커를 배포하려면 **CPU 노드**를 선택합니다. CPU 전용 클러스터에서는 기본으로 선택된 GPU 제조사를 해제합니다. 하나 이상 선택해야 합니다. 선택한 GPU 제조사별로 DaemonSet이 생성되고 `nodeSelector`로 해당 노드가 지정됩니다.
5. 대상 환경에서 **환경 점검**에 표시된 명령을 실행합니다. 모든 점검을 통과하면 **명령 실행**을 엽니다. `kubeconfig`가 대상 클러스터를 가리키는지 확인한 후 생성된 명령을 `kubectl`로 실행합니다. 마지막으로 콘솔에서 해당 워커가 준비 상태인지 확인합니다.

#### Kubernetes 클러스터 옵션 { #kubernetes-cluster-options }

`Kubernetes` 클러스터를 만들거나 편집할 때 **설정** 단계에서 **이름**과 **설명** 외에 다음 옵션을 설정할 수 있습니다.

- **클러스터 유형**(필수)에서 클러스터의 용도를 선택하세요.
    - **모델 서비스**는 모델 API와 토큰 기반 서비스를 제공할 때처럼 LLM 추론 및 API 서빙에 사용합니다.
    - **GPU 서비스**는 대화형 개발, 학습 작업, 사용자 지정 환경 등 필요할 때 GPU 연산 자원을 할당받는 용도로 사용합니다.

**고급**에서 다음 Kubernetes 배포 옵션을 설정할 수 있습니다.

- **네임스페이스**는 클러스터 매니페스트에 지정할 Kubernetes 네임스페이스입니다. 비워 두면 `tokenflash-system`을 사용합니다.
- **볼륨 마운트**는 모든 워커 Pod에 마운트할 볼륨입니다. 서버에서 관리하는 첫 번째 항목은 TokenFlash 데이터 디렉터리 전용입니다. 나머지 항목은 각각 **볼륨 이름**, **컨테이너 내부 경로**, **읽기 전용** 여부를 지정하고 **스토리지 소스**를 선택하세요.
    - **호스트 경로**는 노드의 경로입니다. **경로 유형**을 지정하세요. 예를 들어 `Directory`, **디렉터리(없으면 생성)**, `File`, `Socket`, `Character Device`, `Block Device` 중에서 선택할 수 있습니다.
    - **영구 볼륨 클레임(PVC)**를 선택하면 기존 PVC의 **PVC 이름**을 지정합니다. 읽기 전용으로 설정할 수 있습니다.
    - `ConfigMap`를 선택하면 **ConfigMap 이름**을 지정합니다. ConfigMap이 없어도 되도록 설정할 수 있습니다.

    첫 번째 항목은 `tokenflash-data-dir` 전용입니다. 컨테이너의 `/var/lib/tokenflash`에 읽기·쓰기로 마운트하며 소스는 항상 **호스트 경로**입니다. 화면에서 호스트 경로만 편집할 수 있고, 저장할 때마다 서버에서 고정 필드를 다시 설정합니다. 이 항목은 삭제하거나 순서를 바꾸거나 소스 유형을 변경할 수 없습니다. API에서도 `k8s_options`을 보낼 때 이 항목이 맨 앞에 없으면 요청이 거부됩니다. `k8s_options`은 저장한 옵션 전체를 교체하므로 첫 항목이 빠지면 **네임스페이스** 및 **GPU 서비스** 설정도 함께 유실될 수 있습니다. 기존 설정을 그대로 두려면 업데이트 요청에서 `k8s_options`을 생략하세요. 저장된 설정에 이 항목이 없는 경우 [Kubernetes 클러스터 설정을 저장할 수 없음](../troubleshooting.md#kubernetes-cluster-settings-cannot-be-saved)을 참고해 복구하세요.
- **레지스트리 자격 증명**은 프라이빗 레지스트리에서 TokenFlash 이미지를 가져올 때 사용하는 시크릿입니다. 항목마다 **레지스트리 주소**, **사용자 이름**, **비밀번호**를 지정하세요.
- **노드 선택기**를 지정하면 라벨이 일치하는 노드에서만 이 클러스터의 TokenFlash 워크로드가 실행됩니다. 차트의 `global.nodeSelector`로 전달되어 각 구성 요소의 기본 선택자로 사용됩니다. 워커 DaemonSet과 오퍼레이터에 적용되며, 이 설정을 지원하는 오퍼레이터 버전에서는 오퍼레이터가 배포하는 Kueue, Node Feature Discovery 컨트롤 플레인, CSI 컨트롤러에도 적용됩니다. 예외는 두 가지입니다. 첫째, Node Feature Discovery의 라벨러와 CSI 노드 플러그인은 담당 노드 전체에서 실행되어야 합니다. 적용 범위를 좁히면 나머지 노드에 워커 선택에 필요한 라벨조차 붙지 않습니다. 둘째, 차트 설치 훅은 릴리스가 생성되기 전에 실행되므로 릴리스가 추가할 라벨을 기다릴 수 없습니다. 워커 DaemonSet은 GPU 공급업체 라벨 조건도 유지하므로 노드는 두 조건을 모두 충족해야 합니다.
- **기본 컨테이너 레지스트리**는 이 클러스터에서 TokenFlash 이미지를 가져올 기본 레지스트리입니다. 지정하지 않으면 서버 기본값을 사용합니다. 입력란의 예시는 `docker.io`입니다.
- **Operator 이미지**로 TokenFlash Operator의 컨테이너 이미지를 지정합니다. 비워 두면 서버 기본값을 사용합니다.
- **GPU 서비스 고정 접속 주소**는 **클러스터 유형**이 **GPU 서비스**일 때만 표시됩니다. 오퍼레이터가 이 클러스터의 GPU 인스턴스에 접근할 때 사용할 고정 주소입니다. 예를 들어 LoadBalancer의 가상 IP를 입력할 수 있습니다. 선택 사항입니다.
- **노드 설정 YAML**에 대해서는 아래 [워커 구성 YAML](#worker-configuration-yaml)을 참고하세요.

    **호스트 경로를 변경하기 전에** 각 워커의 기존 데이터 디렉터리를 확인하세요. 새 클러스터에서는 호스트 경로도 기본적으로 `/var/lib/tokenflash`입니다. 기존 데이터가 다른 경로에 있다면 해당 경로를 계속 사용할 수 있습니다. 설정을 저장해도 파일이 복사되지는 않습니다. 경로를 변경하려면 데이터를 옮기고 마운트 상태를 확인한 뒤 워크로드를 다시 시작하세요.

#### 네임스페이스와 Pod Security Admission { #namespaces-and-pod-security-admission }

TokenFlash는 직접 관리하는 네임스페이스인 `tokenflash-system` 또는 **네임스페이스**에 지정된 네임스페이스와 이 클러스터를 사용하는 각 조직의 `tokenflash-<org>` 네임스페이스를 만듭니다. 각 네임스페이스에는 [Pod Security Admission](https://kubernetes.io/docs/concepts/security/pod-security-admission/) 수준을 `privileged`로 지정하는 라벨을 추가합니다.

```yaml
pod-security.kubernetes.io/enforce: privileged
pod-security.kubernetes.io/audit: privileged
pod-security.kubernetes.io/warn: privileged
```

**이 설정이 필요한 이유** Kubernetes에 내장된 Pod Security Admission은 Pod를 *생성할 때* 적용됩니다. 지정한 보안 수준을 충족하지 못하는 Pod는 Pending 상태로 대기하지 않고 생성 단계에서 거부됩니다. 모델, 캐시 서비스, 벤치마크 Pod에는 `baseline` 및 `restricted` 수준에서 허용되지 않는 다음 기능이 필요합니다.

| 필요한 기능 | 사용 목적 |
| --- | --- |
| 호스트 네트워크 | RDMA의 GID를 네트워크 인터페이스의 주소에 바인딩 |
| hostPort | 분리 배포된 두 구성 요소 간의 보조 통신 채널 제공 |
| 호스트 IPC | CUDA IPC를 통한 KV 캐시 버퍼 공유 |
| 디바이스 마운트 | 가속기 직접 사용 |

프리필과 디코딩을 분리한 배포에는 네 가지 기능이 모두 필요하므로 이 라벨이 없을 때 가장 먼저 큰 영향을 받습니다.

**세 키를 모두 설정하는 이유** `warn`와 `audit`을 클러스터 기본값으로 두면 Pod를 생성할 때마다 경고가 표시되고 감사 주석이 기록됩니다. 예외 적용이 필요한 네임스페이스에서 이런 메시지가 반복되면 다른 곳에서 발생한 중요한 경고를 놓치기 쉽습니다.

**영향 범위** `privileged` 수준을 지정하면 해당 네임스페이스의 모든 Pod가 Pod Security Admission의 제한에서 제외됩니다. 따라서 TokenFlash에서 생성하고 관리하는 전용 네임스페이스에는 다른 워크로드를 배치하지 마세요. 이 라벨은 별도의 승인 웹훅인 Kyverno, Gatekeeper, OPA에는 영향을 주지 않습니다. 해당 정책이 호스트 네트워크나 디바이스 마운트를 금지하면 Pod 생성이 계속 거부됩니다. 이러한 정책을 사용한다면 TokenFlash 네임스페이스에 필요한 권한이 있는지 확인하세요.

**더 엄격한 수준에서 거부될 항목 확인** 다음 명령으로 실행 중인 워크로드를 변경하지 않고 확인할 수 있습니다.

```bash
kubectl label --dry-run=server --overwrite ns <namespace> \
  pod-security.kubernetes.io/enforce=baseline
```

API 서버가 네임스페이스에 있는 기존 Pod를 지정한 수준으로 평가한 뒤 거부 대상 Pod별로 위반 항목을 경고에 표시합니다.

#### Helm 차트 값 { #chart-values }

`Kubernetes` 클러스터 양식에서 **고급**을 펼치고 **Helm 차트 값(YAML)**을 입력합니다. 최상위에는 TokenFlash 차트의 키를 사용하고 Operator 설정은 `tokenflash-operator` 아래에 작성합니다. 다음 예시는 S3 CSI 드라이버 설치를 건너뜁니다. 클러스터에 적합한 드라이버가 이미 설치된 경우에만 적용하세요.

```yaml
tokenflash-operator:
  csi-driver-s3:
    enabled: false
```

API 필드는 `k8s_options.helmValues`입니다. `PUT` 요청에 `k8s_options`를 포함하면 해당 객체 전체가 교체됩니다. `volumeMounts`의 첫 번째 항목을 포함해 기존 설정을 모두 유지하세요. 다음 예시는 현재 설정을 읽고 이름과 변경된 객체만 전송합니다. 먼저 환경 변수 `TOKENFLASH_SERVER_URL`, `TOKENFLASH_API_KEY`, `CLUSTER_ID`를 설정하고 대상 클러스터에 쓰기 권한이 있는지 확인하세요. 대상과 변경 내용을 확인한 후 저장하고 매니페스트를 다시 적용하세요.

```bash
set -euo pipefail
url="$TOKENFLASH_SERVER_URL/v2/clusters/$CLUSTER_ID"
auth="Authorization: Bearer $TOKENFLASH_API_KEY"
payload=$(curl -fsS -H "$auth" "$url" | jq -ce '
  select(.k8s_options.volumeMounts[0].name == "tokenflash-data-dir")
  | {name, k8s_options}
  | .k8s_options.helmValues["tokenflash-operator"]["csi-driver-s3"].enabled = false
')
curl -fsS -X PUT -H "$auth" -H "Content-Type: application/json" \
  --data-binary @- "$url" <<< "$payload" | jq '{id, name}'
```

설정값은 클러스터에서 생성한 값에 키별로 재귀적으로 병합됩니다. Helm과 마찬가지로 목록은 통째로 교체됩니다. 사용할 수 있는 키는 TokenFlash 차트의 `values.yaml`을, `tokenflash-operator` 아래의 키는 TokenFlash Operator 차트를 참고하세요.

서버가 클러스터 등록 정보에서 가져오는 일부 경로는 덮어쓸 수 없습니다. 워커의 보고 대상, 실행할 이미지와 해당 레지스트리, 토큰을 보관하는 Secret 등 릴리스가 지정된 클러스터에 배포되도록 하는 설정입니다. 허용되지 않는 경로는 API 응답에 표시됩니다. 최신 목록은 `helmValues` 필드 설명에서 확인하세요.

!!! note

    클러스터 설정을 저장하는 것만으로는 Kubernetes에 변경 사항이 반영되지 않습니다. **클러스터 등록**을 다시 실행하고 반환된 매니페스트를 적용하세요. 클러스터 내 Job이 매니페스트의 설정을 릴리스 설치 당시의 설정과 비교해 차이가 있을 때만 업그레이드합니다.

!!! note

    업그레이드로 배포 구성이 달라지면 더 이상 생성 대상이 아닌 워커 DaemonSet이 자동으로 삭제됩니다. 예를 들어 CPU 전용 노드에서 컨트롤 플레인을 실행하는 클러스터에서 CPU 워커 DaemonSet을 비활성화하거나(`helmValues`에서 `worker.cpuEnabled=false` 지정), 사용하지 않는 GPU 공급업체를 제외하는 경우입니다. `kubectl apply`는 매니페스트에서 빠진 오브젝트를 삭제하지 않으므로 업그레이드 Job이 더 이상 생성되지 않는 모든 `<release>-worker[-<vendor>]` DaemonSet을 삭제합니다. 이전 Helm 리비전의 관리 대상이었는지와 관계없이 적용됩니다.

    자동 정리 기능이 도입되기 전부터 남아 있던 DaemonSet도 같은 방식으로 삭제됩니다. 구성이 그대로여도 최신 매니페스트를 한 번 적용하면 Job이 정리합니다. Job을 전혀 실행할 수 없는 클러스터에서만 다음 수동 절차를 사용하세요.

    ```bash
    kubectl delete daemonset/tokenflash-worker -n tokenflash-system
    kubectl delete daemonset/tokenflash-worker-<vendor> -n tokenflash-system
    ```

    버전만 업그레이드하려면 **클러스터 등록**의 매개변수(GPU 공급업체와 옵션)를 마지막으로 적용한 매니페스트와 동일하게 유지하세요. 매개변수를 바꾸면 구성도 변경됩니다.

!!! warning

    Kueue와 Node Feature Discovery는 필수입니다. 오퍼레이터가 이 두 구성 요소를 기반으로 스케줄링을 구성하고 시작 시 해당 CRD를 기다립니다. 클러스터에서 별도로 제공하지 않는 구성 요소를 끄면 오퍼레이터가 시작되지 않습니다. 이 릴리스에서 설치한 구성 요소를 끄면 해당 구성 요소가 삭제됩니다. Kueue의 CRD는 차트에 포함되어 있으므로 이때 모든 `Workload`와 `ClusterQueue`도 함께 삭제됩니다.

#### Kubernetes 클러스터에서 TokenFlash 제거 { #uninstalling-a-kubernetes-cluster }

등록할 때 설치된 릴리스에 `helm uninstall`을 실행하고 Helm에서 관리하지 않는 오브젝트도 삭제해야 합니다. 먼저 오퍼레이터가 배포한 구성 요소(Kueue, Node Feature Discovery, CSI 드라이버, 디바이스 관리자)의 컨트롤러가 파이널라이저를 설정한 사용자 정의 리소스를 삭제해야 합니다. 컨트롤러가 먼저 제거되면 이 리소스가 속한 네임스페이스(`tokenflash-system`, `tokenflash-default`)는 `Terminating` 상태에서 벗어나지 못합니다. 다음 순서대로 작업하세요.

1. 서버에서 이 클러스터에 배포한 모델을 삭제하거나 다른 곳으로 옮긴 뒤 클러스터 등록 정보를 삭제하세요. 그러면 곧 제거될 워커에 서버가 작업을 더 이상 배정하지 않습니다.
2. **컨트롤러가 실행 중일 때** 사용자 정의 리소스를 삭제하고 완료될 때까지 기다리세요. 먼저 이 클러스터에 설치된 릴리스가 관리하는 리소스를 정확히 확인하세요.

    ```bash
    kubectl get crd -o json | jq -r '.items[]
      | select(((.metadata.annotations // {})["meta.helm.sh/release-name"] // "")
        | . == "tokenflash" or . == "tokenflash-kueue"
          or . == "tokenflash-node-feature-discovery"
          or . == "tokenflash-csi-driver-nfs" or . == "tokenflash-csi-driver-s3"
          or . == "tokenflash-operator-device-manager")
      | .metadata.name'
    ```

    표시된 CRD마다 해당하는 오브젝트를 모두 삭제하고 남은 오브젝트가 없을 때까지 기다리세요.

    ```bash
    kubectl delete <crd-name> --all -A          # e.g. clusterqueues.kueue.x-k8s.io
    kubectl get <crd-name> -A                   # empty before you move on
    ```

3. 릴리스를 제거하세요. 기본 릴리스는 `tokenflash`입니다. 차트가 기존 오브젝트를 관리하기 전에 등록한 클러스터에는 `tokenflash-*` 애플리케이션 릴리스가 다섯 개 있습니다. 존재하지 않는 릴리스에 `helm uninstall`을 실행하면 오류가 발생하므로 대상을 먼저 확인하세요.

    ```bash
    for release in tokenflash tokenflash-kueue tokenflash-node-feature-discovery \
                   tokenflash-csi-driver-nfs tokenflash-csi-driver-s3 \
                   tokenflash-operator-device-manager; do
      kubectl get secret -n tokenflash-system \
        --selector "owner=helm,name=${release}" >/dev/null 2>&1 || continue
      helm uninstall "${release}" -n tokenflash-system --timeout 10m
    done
    ```

    이때 `--wait`를 사용하지 마세요. `--wait`를 지정하면 Node Feature Discovery의 **삭제 후 정리 훅**이 `node-feature-discovery-prune` ServiceAccount와 ClusterRole을 만든 뒤 삭제를 기다리며 멈춥니다. 이 상태는 `--timeout`을 초과해 지속됩니다. `helm --debug`로 확인하면 제한 시간이 지난 후에도 몇 분 동안 `waiting for resources to be deleted count=1` 메시지가 표시되고 방금 만든 ServiceAccount가 남아 있습니다. 이때 Helm을 강제 종료하면 정리용 RBAC 리소스의 소유자가 사라지므로 4단계에서 직접 삭제해야 합니다. `--wait`를 생략하면 제거 작업이 신속하게 끝나고 훅 리소스도 함께 정리됩니다. Helm에서 관리하지 않아 남은 오브젝트는 4단계에서 삭제하세요.

4. `helm uninstall`로 제거되지 않은 항목을 정리하세요. Helm은 CRD를 삭제하지 않으며 오퍼레이터는 릴리스에서 관리하지 않는 클러스터 범위의 오브젝트 세 종류를 추가로 등록합니다.

    - **오퍼레이터 자체 CRD**는 `worker.tokenflash.ai` 그룹의 `devices`, `instances`, `instancetypes`입니다. 오퍼레이터가 시작할 때 직접 생성하므로 `meta.helm.sh/release-name` 주석이 없으며 2단계의 조회 결과에 나타나지 않습니다. `instancetype` 오브젝트에는 `tokenflash.ai/controlled` 파이널라이저가 남을 수 있습니다. 아래 절차에 따라 CRD 삭제 전이나 삭제 중에 이 파이널라이저를 제거하세요. 그대로 두면 CRD 삭제가 끝나지 않고 그룹의 API도 남습니다.
    - **오퍼레이터의 승인 웹훅**은 `tokenflash-worker-mutation`(Mutating)과 `tokenflash-worker-validation`(Validating)입니다. 오퍼레이터의 Service로 요청을 전달하고 전달에 실패하면 요청을 거부합니다. 웹훅을 삭제하기 전에는 아래에서 파이널라이저를 제거하는 작업을 포함해 `worker.tokenflash.ai` 오브젝트에 대한 모든 쓰기 작업이 `service "tokenflash-operator-worker" not found` 오류로 거부됩니다.
    - **오퍼레이터의 APIService**인 `v1.tokenflash.ai`과 `v1.worker.tokenflash.ai`도 오퍼레이터의 Service를 참조합니다. 이를 제거하지 않으면 네임스페이스를 삭제하는 동안 해당 그룹에 `stale GroupVersion discovery` 오류가 발생해 삭제가 끝나지 않습니다.

    ```bash
    kubectl delete mutatingwebhookconfiguration tokenflash-worker-mutation --ignore-not-found
    kubectl delete validatingwebhookconfiguration tokenflash-worker-validation --ignore-not-found
    kubectl delete apiservice v1.tokenflash.ai v1.worker.tokenflash.ai --ignore-not-found
    kubectl delete crd devices.worker.tokenflash.ai instances.worker.tokenflash.ai \
      instancetypes.worker.tokenflash.ai --ignore-not-found
    ```

    Node Feature Discovery의 정리용 RBAC 리소스도 `helm uninstall` 이후 남아 있을 수 있습니다. `ClusterRole/node-feature-discovery-prune`과 해당 바인딩은 삭제 후 정리 훅의 리소스로, 훅이 실행되는 동안 Helm을 강제 종료하면 소유자가 사라집니다. 위의 `--wait` 관련 설명을 참고하세요. 다시 등록할 때 이 리소스를 인수하지 못해 설치가 거부되므로 함께 삭제하세요.

    ```bash
    kubectl delete clusterrole node-feature-discovery-prune --ignore-not-found
    kubectl delete clusterrolebinding node-feature-discovery-prune --ignore-not-found
    ```

    이어서 클러스터 범위의 부트스트랩 RBAC 리소스와 네임스페이스를 차례로 삭제하세요. `tokenflash-system` 네임스페이스를 삭제하면 그 안의 부트스트랩 ConfigMap, ServiceAccount, 등록 토큰 Secret도 함께 삭제됩니다.

    ```bash
    kubectl delete clusterrolebinding tokenflash-bootstrap --ignore-not-found
    kubectl delete namespace tokenflash-default tokenflash-system
    ```

5. *(선택 사항)* 각 노드에 남은 데이터를 정리하세요. 워커 Pod는 호스트의 `/var/lib/tokenflash`를 마운트합니다. 위 절차에서는 다운로드한 모델 가중치와 캐시가 있는 이 디렉터리가 그대로 유지됩니다. 같은 노드에 클러스터를 다시 등록하면 기존 파일을 재사용하므로 다시 다운로드할 필요가 없습니다. 저장 공간을 다른 용도로 사용해야 할 때만 삭제하세요.

    ```bash
    rm -rf /var/lib/tokenflash
    ```

`kubectl get all -n tokenflash-system`의 결과가 `NotFound`인지 확인한 뒤 `kubectl get clusterrolebinding | grep tokenflash` 및 `kubectl get ds -A | grep -E 'tokenflash|csi'`의 결과를 점검하세요. 4단계에서만 삭제되는 오브젝트는 `kubectl get apiservice,mutatingwebhookconfiguration,validatingwebhookconfiguration 2>/dev/null | grep tokenflash`과 `kubectl get crd | grep -E 'tokenflash|worker\.tokenflash'`을 실행해 두 명령 모두 아무것도 출력하지 않는지 확인하세요.

네임스페이스가 이미 `Terminating` 상태에서 멈췄다면 컨트롤러가 사라진 오브젝트에 파이널라이저가 남아 있는지 확인하세요. 해당 오브젝트를 찾아 파이널라이저를 직접 제거하는 작업은 폐기하는 클러스터에서만 수행하세요. 먼저 4단계의 승인 웹훅을 삭제해야 합니다. 그렇지 않으면 이미 사라진 Service를 참조하는 웹훅이 패치 요청을 차단합니다.

```bash
kubectl api-resources --verbs=list --namespaced -o name |
  xargs -n1 -I{} sh -c 'kubectl get {} -n tokenflash-default -o name 2>/dev/null'
kubectl patch <kind>/<name> -n tokenflash-default \
  -p '{"metadata":{"finalizers":null}}' --type=merge
```

클러스터 범위에 남은 오브젝트도 마찬가지입니다. `instancetype.worker.tokenflash.ai` 오브젝트에 `tokenflash.ai/controlled` 파이널라이저가 남아 있으면 해당 CRD와 `worker.tokenflash.ai` 그룹 전체의 삭제가 완료되지 않습니다. `kubectl patch instancetypes.worker.tokenflash.ai <name> -p '{"metadata":{"finalizers":null}}' --type=merge`을 실행하세요.

### DigitalOcean 클러스터 만들기 { #creating-digitalocean-cluster }

1. **설정** 단계에서 **이름**은 필수이고 **설명**은 선택 사항입니다. DigitalOcean API와 통신할 클라우드 자격 증명을 만들거나 선택하세요. GPU Droplet을 지원하는 리전을 선택하고 새로 만들 DigitalOcean Droplet에서 접근할 수 있는 **TokenFlash 서버 URL**도 설정하세요.
2. **다음**을 클릭합니다.
3. **노드 풀**에서 풀을 하나 이상 추가하세요. 풀마다 **이름**, **인스턴스 유형**, **운영 체제 이미지**, **복제본 수**, **배치 크기**, **레이블**, **스토리지 볼륨**을 지정할 수 있습니다.
4. 워커 풀을 구성한 후 **저장**을 클릭하세요.

클러스터를 만든 후에도 워커 풀을 추가할 수 있습니다.

1. **클러스터** 페이지로 이동합니다.
2. 워커 풀을 추가할 `DigitalOcean` 클러스터를 찾으세요.
3. 작업 열에서 더 보기 버튼을 클릭하고 **노드 풀 추가**를 선택하세요.
4. 위의 3단계에서 설명한 옵션을 설정해 새 워커 풀을 추가하세요.

### SHUIHUA FUTURE 클러스터 만들기 { #creating-shuihua-future-cluster }

1. **설정** 단계에서 **이름**은 필수이고 **설명**은 선택 사항입니다. Shuihua API와 통신할 클라우드 자격 증명을 만들거나 선택하세요. Shuihua에는 리전 구분이 없어 선택할 필요가 없습니다. 새 인스턴스에서 접근할 수 있는 **TokenFlash 서버 URL**도 설정하세요.
2. 이 공급자에서는 **기본 컨테이너 레지스트리**를 지정해야 합니다. Shuihua 인스턴스가 Docker Hub에 접근할 수 없으므로 Docker Hub로 연결되는 레지스트리는 사용할 수 없습니다. 입력란에 `quay.io`와 `swr.cn-south-1.myhuaweicloud.com`가 추천되며 자체 Harbor나 미러 등 접근 가능한 다른 레지스트리도 사용할 수 있습니다.
3. **다음**을 클릭합니다.
4. **노드 풀**에서 풀을 하나 이상 추가하세요. 풀마다 **이름**, **인스턴스 유형**, **운영 체제 이미지**, **복제본 수**, **배치 크기**, **레이블**을 지정할 수 있습니다. **인스턴스 유형**은 Shuihua의 사양 템플릿으로 GPU 모델, 시간당 가격, 남은 수량이 함께 표시됩니다. 품절된 템플릿은 선택할 수 없습니다. Shuihua는 블록 스토리지 API를 제공하지 않으므로 볼륨을 추가할 수 없습니다.
5. 워커 풀을 구성한 후 **저장**을 클릭하세요.

클러스터를 만든 후에도 DigitalOcean 클러스터와 같은 방식으로 워커 풀을 추가할 수 있습니다.

Shuihua 인스턴스는 NAT 뒤에 있고 22번과 80번 포트만 매핑됩니다. 따라서 클러스터는 기본적으로 `tunnel` 프록시 모드를 사용하고 워커는 서버의 WebSocket 터널을 통해 추론 서비스를 제공합니다. 목록의 IP는 인스턴스의 사설 주소입니다. 실제로 접근할 수 있는 엔드포인트는 워커에서 **SSH 접속 정보 보기**를 선택해 확인하세요. 전체 절차는 [Shuihua로 GPU 클러스터 추가하기](../tutorials/adding-gpucluster-using-shuihua.md)를 참고하세요.

### 워커 풀 관리 { #operating-worker-pools }

클라우드 공급자 클러스터의 워커 풀은 **클러스터** 페이지에서 관리할 수 있습니다.

1. **클러스터** 페이지로 이동합니다.
2. 관리할 클라우드 공급자 클러스터를 찾아 펼치면 워커 풀이 표시됩니다.
3. 워커의 복제본 수는 워커 열에서 직접 변경할 수 있습니다.
4. 워커 풀을 편집하려면 **편집** 버튼을 클릭하고 필요에 따라 **이름**, `Replica`, **배치 크기**, **레이블**을 수정하세요.
5. 워커 풀을 삭제하려면 해당 워커 풀의 작업 열에서 더 보기 버튼을 클릭한 뒤 **삭제**를 선택하세요.

## 클러스터 수정 { #update-cluster }

1. **클러스터** 페이지로 이동합니다.
2. 수정할 클러스터를 찾으세요.
3. **편집** 버튼을 클릭합니다.
4. 필요에 따라 **이름**, **설명**, **노드 설정 YAML**을 변경하세요.
5. **저장** 버튼을 클릭합니다.

## 클러스터 삭제 { #delete-cluster }

1. **클러스터** 페이지로 이동합니다.
2. 삭제할 클러스터를 찾으세요.
3. 작업 열에서 더 보기(…) 버튼을 클릭한 후 **삭제**를 선택합니다.
4. 삭제를 확인합니다.
5. 모델이나 워커가 남아 있는 클러스터는 삭제할 수 없습니다.

## 워커 구성 YAML { #worker-configuration-yaml }

클러스터를 만들거나 수정할 때 다음 YAML 예시를 참고해 워커 구성을 미리 지정할 수 있습니다.

```yaml
debug: false
cache_dir: "/var/lib/tokenflash/cache"
log_dir: "/var/lib/tokenflash/log"
worker_port: 10150
worker_metrics_port: 10151
disable_worker_metrics: false
service_port_range: "40000-40063"
ray_port_range: "41000-41999"
system_reserved:
  ram: 0
  vram: 0
insecure_tls: false
```

워커 서비스는 `worker_port`(기본값 10150), 메트릭은 `worker_metrics_port`(기본값 10151)를 사용합니다. 두 포트는 1~65535 범위에서 서로 다른 정수로 설정하세요. Kubernetes에서는 Helm 값의 `worker.port`와 `worker.metricsPort`도 확인하세요. 메트릭 수집을 끄더라도 Service에 두 포트가 모두 선언됩니다.

`kv_transfer_ifname`으로 내장 vLLM NIXL 및 SGLang NIXL 배포에서 KV 전송에 사용할 클러스터 기본 인터페이스를 지정합니다. 노드마다 인터페이스 이름이 다르면 **워커 노드 편집**에서 각 노드의 로컬 디바이스를 선택하세요. [KV 전송 인터페이스 선택](pd-disaggregation.md#the-kv-transfer-interface)을 참고하세요.

위의 YAML은 현재 **노드 설정 YAML**의 주요 설정을 보여 줍니다. 각 옵션의 의미는 TokenFlash [구성 파일 참조](../cli-reference/start.md#config-file)에서 확인하세요. `proxy_mode` 옵션은 서버가 워커에 연결하는 방식을 결정합니다. [워커 연결 모드](#worker-connection-modes)를 참고하세요.

`container_namespace`는 TokenFlash 기본 워커, 러너, 런타임 이미지에서 사용하는 `tokenflash` 네임스페이스를 대체합니다. 예를 들어 클러스터의 **기본 컨테이너 레지스트리**를 `registry.example.com`으로 지정하고 `container_namespace: tokenflash-ai`를 설정하면 기본 워커 이미지 주소는 `registry.example.com/tokenflash-ai/tokenflash:<version>`이 되고 러너와 런타임 이미지는 각각 `registry.example.com/tokenflash-ai/runner`과 `registry.example.com/tokenflash-ai/runtime` 아래에서 가져옵니다. `image_name_override`를 명시하면 이 설정보다 우선합니다. 클러스터의 `image_repo`를 명시하면 워커 이미지에만 우선 적용되고 러너와 런타임 이미지는 계속 `container_namespace`를 사용합니다.

`Docker` 및 `Kubernetes` 클러스터 모두 기본 컨테이너 레지스트리는 클러스터의 **고급** 설정에서 **기본 컨테이너 레지스트리** 옵션으로 지정합니다. 이 YAML에서는 설정하지 않습니다. `Kubernetes` 클러스터의 **네임스페이스** 옵션은 Kubernetes 리소스의 네임스페이스를 지정하며 컨테이너 이미지의 네임스페이스와는 별개입니다. [Kubernetes 클러스터 옵션](#kubernetes-cluster-options)을 참고하세요.

## 워커 연결 모드 { #worker-connection-modes }

서버와 API 게이트웨이가 워커의 모델 인스턴스로 추론 요청을 전달하려면 해당 워커와 통신할 네트워크 경로가 필요합니다. 워커의 `proxy_mode` 옵션으로 경로를 선택하세요. [워커 구성 YAML](#worker-configuration-yaml) 또는 `--proxy-mode` 플래그에서 설정할 수 있습니다.

- `direct`에서는 서버와 게이트웨이가 워커에서 알린 주소와 포트에 직접 연결합니다. 오버헤드가 가장 적지만 서버가 워커에 직접 접근할 수 있어야 합니다.
- `worker`에서는 워커에 내장된 HTTP 리버스 프록시가 로컬 추론 프로세스로 요청을 전달합니다. 서버에서 워커에 접근할 수 있어야 하지만 워커 포트 하나만 열면 됩니다.
- `tunnel`에서는 워커가 서버로 향하는 **아웃바운드** WebSocket 연결 한 개를 유지합니다. 서버는 이 터널을 통해서만 워커에 접근합니다. 워커가 서버의 인바운드 연결을 받을 수 없을 때 사용하세요.

서버에 내장된 워커의 기본값은 `direct`이고 독립 실행형 워커의 기본값은 `worker`입니다.

!!! note

    Kubernetes에 배포한 경우 프록시 모드에 관계없이 워커의 `--server-url`(등록, 하트비트, 변경 감시, 터널용 WebSocket)가 **Higress 게이트웨이를 거치지 않고** 서버에 직접 연결되도록 구성하세요. 게이트웨이의 인그레스 주소를 사용하면 게이트웨이를 다시 시작하거나 메모리 부족으로 프로세스가 종료될 때 모든 워커의 연결이 한꺼번에 끊어집니다. 자세한 영향은 [워커를 서버에 직접 연결하기](../installation/helm.md#connecting-workers-directly-to-the-server)를 참고하세요. 서버의 클러스터 내부 Service 주소를 권장합니다. Docker나 내장 구성에서는 서버의 `port`(기본값 80)에서 내장 Higress가 수신하고 API는 `api_port`(기본값 30080)에서 수신합니다. 따라서 요청의 호스트를 사용하는 기본 워커 추가 명령은 워커를 게이트웨이에 연결합니다. 워커가 API 포트에 직접 접근할 수 있을 때만 `--server-url`에 이 포트를 지정하세요.

### 터널 모드(방화벽 또는 NAT 뒤에 있는 워커) { #tunnel-mode-worker-behind-a-firewall-or-nat }

`direct` 및 `worker` 모드에서는 서버가 연결을 시작하므로 서버에서 워커에 접근할 수 있어야 합니다. 워커가 방화벽이나 NAT 뒤에 있거나, 다른 네트워크에 있거나, 아웃바운드 트래픽만 허용하는 사설 서브넷에 있으면 직접 연결이 어려울 수 있습니다.

`tunnel` 모드에서는 **워커에서 서버로만** 연결을 시작합니다.

1. 워커가 등록할 때 사용하는 것과 동일한 `--server-url` 엔드포인트에 지속적인 아웃바운드 WebSocket 연결을 엽니다. 토큰으로 인증하며 연결이 끊어지면 자동으로 다시 연결합니다.
2. 서버는 프록시 포트(기본값 `30079`, `--proxy-port`로 변경 가능)에서 HTTP/HTTPS 프록시를 실행합니다.
3. 게이트웨이는 터널 모드 워커의 모델 인스턴스에 접근할 때 서버의 프록시 포트로 요청을 보냅니다. 서버는 기존 터널을 통해 요청을 워커로 중계합니다.

워커는 아웃바운드 연결만 시작하므로 워커 측에서 인바운드 포트를 열 필요가 없습니다. 워커에서 서버의 API 포트에 접근할 수 있고 게이트웨이에서 서버의 프록시 포트에 접근할 수 있어야 합니다.

터널 모드를 활성화하려면 워커의 `proxy_mode`를 `tunnel`로 설정하세요.

```yaml
proxy_mode: tunnel
```

워커에 HTTP 포워드 프록시가 필요하다면 `--server-url`에 TokenFlash 서버 주소(예: `https://tokenflash.example.com`)를 유지하고 워커의 환경 변수에 `HTTPS_PROXY=http://proxy.example.com:3128`를 설정하세요. 프록시에서 서버의 HTTPS 포트로 연결하는 `CONNECT`를 허용해야 합니다.

`wss://` 및 `ws://` 터널 모두 워커의 환경 변수에 지정된 HTTP 또는 HTTPS 프록시를 사용합니다. `wss://`의 경우 `WSS_PROXY`, `HTTPS_PROXY` 순으로 확인하고 `ws://`의 경우 `WS_PROXY`, `HTTPS_PROXY`, `HTTP_PROXY` 순으로 확인합니다. 시스템 프록시 설정, `SOCKS_PROXY` 및 SOCKS URL은 무시합니다.

다운로드에만 프록시를 사용한다면 **업그레이드 전에** 서버 호스트 이름이나 IP 주소를 `NO_PROXY`에 추가해 터널이 직접 연결되도록 하세요. `10.0.0.0/8`과 같은 IPv4 CIDR 항목은 `--server-url`에 IP 주소를 직접 입력했을 때만 적용됩니다.
