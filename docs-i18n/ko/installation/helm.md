# Helm으로 설치 { #installation-via-helm }

v2.2.0부터는 공식 Helm 차트로 클러스터 내부의 [Higress](https://higress.io/) API 게이트웨이와 함께 Kubernetes에 TokenFlash를 배포할 수 있습니다.

!!! note

    Higress와 함께 Kubernetes에 TokenFlash를 배포하는 방식은 현재 **실험적 기능**입니다. 진행하기 전에 [제한 사항](#limitations)을 확인하세요.

## 사전 준비 { #prerequisites }

| 구성 요소 | 버전 |
| ---------- | ---------- |
| Helm | >= v3.18.4 |
| Kubernetes | >= v1.30.0 |
| TokenFlash | >= v2.2.0 |

다음 조건도 충족해야 합니다.

- 서버 데이터 볼륨에 사용할 기본 `StorageClass`를 클러스터에 설정합니다. k3s의 기본값은 `local-path`입니다. 또는 `server.dataVolume.hostPath`를 지정해 PVC 대신 호스트 경로 볼륨을 사용합니다.
- GPU 워커를 사용할 노드에는 적합한 GPU 드라이버와 컨테이너 툴킷을 설치합니다([설치 요구 사항](./requirements.md) 참고). GPU 노드에 레이블을 지정하도록 [Node Feature Discovery(NFD)](https://kubernetes-sigs.github.io/node-feature-discovery/)도 설치합니다.

## 제한 사항 { #limitations }

- 서버는 기본적으로 복제본 하나를 사용하는 `StatefulSet`으로 배포됩니다. `server.replicas`를 2 이상으로 설정하려면 먼저 `server.externalDatabaseURL`을 지정해야 합니다. 모든 복제본이 같은 외부 데이터베이스를 사용해야 합니다. 기본 안티어피니티 규칙에 따라 각 복제본을 서로 다른 노드에 배치합니다.
- 서버의 `tokenflash-data-dir` 볼륨은 기본적으로 PVC를 사용합니다. 워커는 기본 호스트 경로로 `/var/lib/tokenflash`를 사용하며 컨테이너 내부의 `/var/lib/tokenflash`에 마운트합니다. 업그레이드 전에 대상 저장소에 기존 데이터가 있는지 확인하세요. 빈 디렉터리를 자동으로 생성해도 기존 파일이 이전되지는 않습니다.
- 기본적으로 내장 `PostgreSQL` 데이터베이스를 사용합니다. 운영 환경에서는 `server.externalDatabaseURL`로 외부 데이터베이스를 지정하는 것이 좋습니다.
- Higress 플러그인은 TokenFlash와 함께 설치되는 전용 Deployment에서 제공합니다. 기본적으로 TokenFlash 서버 이미지를 사용하므로 플러그인 모듈 버전이 서버와 일치합니다. Higress 게이트웨이는 재시작 시 이 서비스에서 플러그인을 내려받습니다. 서비스에 연결할 수 없으면 플러그인을 받을 때까지 게이트웨이가 시작되지 않습니다. 모든 게이트웨이 복제본이 시작 시 각 모듈을 동시에 요청하므로 서비스 리소스(`higressPlugins.resources`)를 설정할 때 순간 부하를 고려해야 합니다. 에이전트의 제한 시간 안에 다운로드가 끝나지 않으면 해당 게이트웨이 Pod는 재시작할 때까지 준비 상태로 전환되지 않습니다.
- 기본 제공 `higress-core` 하위 차트는 Higress를 클러스터의 인그레스 컨트롤러로 배포합니다. 기존 Higress를 사용하려면 `higress-core.enabled=false`로 설정하고 `gateway.ingressClassname`에 해당 인그레스 클래스 이름을 지정합니다.

## k3s 설치(선택 사항) { #install-k3s-optional }

다음은 Kubernetes 배포판으로 k3s를 사용하는 예입니다. 위 버전 요구 사항을 충족하는 RKE2, kubeadm 기반 클러스터, 관리형 클라우드 Kubernetes 등 다른 CNCF 인증 배포판도 사용할 수 있습니다.

Higress를 인그레스 컨트롤러로 사용하므로 Traefik을 비활성화한 상태로 k3s를 설치합니다. k3s 고가용성 클러스터 구성은 [k3s 문서](https://docs.k3s.io/datastore/ha)를 참고하세요.

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.30.11+k3s1 INSTALL_K3S_EXEC="--disable=traefik" sh -
```

설치를 확인합니다.

```bash
kubectl version
```

## Helm으로 TokenFlash 설치 { #install-tokenflash-with-helm }

이 릴리스에 포함된 차트를 사용합니다. 저장소 루트에서 `charts/`로 이동합니다. `TOKENFLASH_REGISTRY`에 레지스트리 호스트를, `TOKENFLASH_IMAGE_TAG`에 검증한 이미지 태그를 지정합니다. 예제에서는 해당 레지스트리의 `tokenflash` 네임스페이스를 사용합니다.

기존 Higress를 사용한다면 `HIGRESS_INGRESS_CLASS`에 실제 IngressClass 이름을 지정합니다. 설치 예제는 환경에 맞는 하나만 사용하세요. 기존 릴리스를 업그레이드할 때는 현재 설정을 먼저 확인합니다. 외부 데이터베이스를 사용한다면 `TOKENFLASH_DB_URL_FILE`에 끝에 줄 바꿈이 없는 한 줄짜리 연결 문자열 파일의 경로를 지정합니다. 레지스트리 인증 정보가 필요하다면 `TOKENFLASH_PULL_VALUES`에 해당 설정 파일의 경로를 지정합니다. 두 파일 모두 읽기 권한을 제한하세요.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

!!! note

    서버 릴리스 이름은 `tokenflash-server`입니다. 이름을 `tokenflash`로 지정하면 서버가 실행되는 클러스터를 **클러스터 등록**으로 워커에 추가할 때 이름이 충돌할 수 있습니다. 워커 전용 Helm 릴리스는 `tokenflash`라는 고정 이름으로 같은 `tokenflash-system` 네임스페이스에 설치되기 때문입니다. 서버 릴리스 이름을 구분하면 클러스터 등록과 워커 업그레이드 시 이 충돌을 피할 수 있습니다. 기존 `tokenflash` 릴리스도 계속 사용할 수 있습니다. 위 예시와 같은 이름으로 설치한 경우에만 `helm upgrade tokenflash-server …` 명령을 사용하세요.

    이는 기본 설정인 `worker.enabled=false`일 때 적용됩니다. 서버 릴리스에서 차트로 관리하는 워커를 활성화하면(`worker.enabled=true`) 이름이 고정된 `worker-config` ConfigMap, `worker` Service, `registration-token` Secret도 생성됩니다. 같은 네임스페이스에 등록하면 초기화 단계의 사전 검사에서 거부됩니다. 이때는 이미 등록 매니페스트가 서버 Pod에서 읽는 `registration-token` Secret을 덮어쓴 상태입니다. 서버 릴리스에서 워커를 활성화했다면 다른 네임스페이스에 등록하세요.

다른 버전을 설치하려면 해당 버전의 소스를 체크아웃하고, 의존성을 미러링한 후 일치하는 이미지 태그를 사용합니다.

기본 설정에서는 `higress-core` 하위 차트가 활성화되어 TokenFlash와 함께 배포됩니다. 클러스터에 Higress가 설치되어 있다면 기본 제공 Higress를 비활성화하고 기존 인스턴스를 지정합니다.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set higress-core.enabled=false \
  --set-string gateway.ingressClassname="${HIGRESS_INGRESS_CLASS:?}"
```

설치 시 `--set key=value` 또는 `-f your-values.yaml`을 사용해 매개변수를 변경합니다. 아래 [차트 매개변수](#chart-parameters)를 참고하세요.

### 복제한 저장소에서 설치 { #installing-from-a-cloned-repository }

`TOKENFLASH_REPOSITORY`에 저장소 URL을, `TOKENFLASH_REF`에 현재 버전에서 검증한 릴리스 태그나 브랜치를 지정하세요.

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/charts
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

### Higress 별도 설치 { #installing-higress-separately }

`higress-core.enabled=false`로 설정한 경우 TokenFlash를 배포하기 전에 호환되는 Higress 인스턴스를 설치합니다.

```bash
# Add the Higress Helm repository
helm repo add higress.io https://higress.io/helm-charts

# Install higress-core (match the version pinned by the TokenFlash chart)
helm install higress higress.io/higress-core \
  --namespace higress-system --create-namespace \
  --version 2.2.8
```

IngressClass를 사용할 수 있고 이름이 `gateway.ingressClassname`와 일치하는지 확인합니다.

```bash
kubectl get ingressclass higress
# NAME      CONTROLLER                      PARAMETERS   AGE
# higress   higress.io/higress-controller   <none>       3m46s
```

Higress 사용자 지정 방법은 [Higress 문서](https://higress.cn/en/docs/latest/ops/deploy-by-helm)를 참고하세요.

## TokenFlash 접속 { #accessing-tokenflash }

서버 Pod가 준비 상태가 될 때까지 기다립니다.

```bash
kubectl get pods -n tokenflash-system -w
```

초기 관리자 비밀번호를 확인합니다. 서버 Pod의 이름은 `<release-name>-server-0` 형식입니다. 기본 릴리스 이름이 `tokenflash-server`이면 서버 Pod 이름은 `tokenflash-server-server-0`입니다.

```bash
kubectl exec -it -n tokenflash-system tokenflash-server-server-0 -- \
  cat /var/lib/tokenflash/initial_admin_password
```

`server.ingress.hostname`을 설정하지 않은 경우 릴리스와 이름이 같은 인그레스에서 TokenFlash 웹 콘솔 주소를 확인합니다. 기본 릴리스의 인그레스 이름은 `tokenflash-server`입니다.

```bash
kubectl get ingress -n tokenflash-system tokenflash-server \
  -o jsonpath="{.status.loadBalancer.ingress[0].ip}"
```

브라우저에서 해당 주소를 열고 사용자 이름 `admin`과 앞에서 확인한 비밀번호로 로그인합니다.

## 자주 사용하는 설정 { #common-configuration }

### 워커 DaemonSet 활성화 { #enabling-worker-daemonsets }

워커 DaemonSet은 기본적으로 비활성화됩니다(`worker.enabled=false`). 활성화하면 차트가 CPU 워커 DaemonSet(`<release>-worker`)과 `worker.gpuVendors`에 지정한 GPU 공급자별 DaemonSet(`<release>-worker-<vendor>`)을 생성합니다.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set 'worker.gpuVendors={nvidia}'
```

`worker.gpuVendors`에서 지원하는 값은 `nvidia`, `mthreads`, `amd`, `ascend`, `hygon`, `metax`, `iluvatar`, `cambricon`, `denglin`, `thead`, `intel`입니다. 오타 등으로 다른 값을 입력하면 렌더링이 실패하고 지원하는 값 목록이 표시됩니다.

!!! note

    예를 들어 NVIDIA의 기본 `nodeSelector`는 `feature.node.kubernetes.io/pci-10de.present: "true"` 레이블을 요구합니다. NFD가 지정한 노드 레이블을 확인합니다. 일치하는 노드가 없으면 DaemonSet에서 생성하려는 Pod 수가 0일 수 있습니다. `Pending` 상태인 Pod만 확인하면 이 문제를 놓칠 수 있습니다.

    `intel`은 예외입니다. Intel PCI 공급자 ID(`8086`)는 네트워크 카드와 내장 GPU에도 쓰이므로 차트는 NFD의 `NodeFeatureRule`을 설치합니다. 이 규칙은 Intel 디스플레이 클래스(`03xx`) 장치에 `feature.node.kubernetes.io/pci-03_8086.present` 레이블을 지정하고, 차트는 이를 `feature.tokenflash.ai/acceleratable=true`와 함께 사용합니다. 이를 위해 NFD의 `NodeFeatureRule` CRD가 필요합니다. 자체 레이블을 사용하고 기본 제공 규칙을 설치하지 않으려면 `worker.intel.nodeSelector`를 설정합니다(예: `--set-string 'worker.intel.nodeSelector.intel\.feature\.node\.kubernetes\.io/gpu=true'`). 내장 GPU만 있는 노드는 오퍼레이터가 `acceleratable=false`로 표시해 CPU 워커를 실행합니다. Intel 내장 GPU와 다른 공급자의 외장 GPU(예: NVIDIA)가 함께 있는 노드는 외장 GPU로 인해 `acceleratable=true`로 표시됩니다. 여러 공급자를 활성화하면(예: `worker.gpuVendors={nvidia,intel}`) 두 DaemonSet의 조건에 모두 맞아 호스트 이름 기준의 파드 안티어피니티 규칙에 따라 서로 경합합니다. `worker.intel.nodeSelector`로 Intel 워커를 Intel 외장 GPU가 있는 노드에만 배치하세요. 모델 Pod는 `worker.intel.injectionPolicy`에 따라 Intel GPU를 할당받습니다. 기본값은 비어 있으므로 런타임이 `Auto`를 사용합니다. 오퍼레이터가 Intel 카드를 관리하면 KDP를, 그렇지 않으면 `Env`를 사용합니다. [Intel GPU 요구 사항](requirements.md#intel-gpu)을 참고하세요.

GPU 공급자를 하나 이상 지정하면(`worker.gpuVendors`가 비어 있지 않으면) 모든 워커 Pod에 호스트 이름을 기준으로 하는 필수 `podAntiAffinity` 규칙이 추가됩니다. 노드 하나에 워커 두 개가 배치되지 않도록 해 `hostNetwork: true` 구성의 포트 충돌을 방지합니다.

CPU 워커 DaemonSet은 `nodeSelector`에 `feature.tokenflash.ai/acceleratable: "false"`를 사용해 가속 장치가 없는 노드에 워커를 배치합니다. 이들 노드에 워커를 배치하지 않으려면 `worker.cpuEnabled=false`로 설정합니다. 예를 들어 제어 영역과 GPU 노드가 같은 클러스터에 있고 제어 영역에서 워커를 실행하지 않아야 할 때 사용합니다.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set worker.cpuEnabled=false \
  --set 'worker.gpuVendors={nvidia}'
```

이 경우 `worker.gpuVendors`에 지원하는 공급자를 하나 이상 지정해야 합니다. 지정하지 않으면 워커 DaemonSet이 하나도 생성되지 않아 설치가 거부됩니다. GPU DaemonSet은 `-<vendor>` 접미사를 유지하므로 CPU 워커를 비활성화해도 이름이 `<release>-worker`로 바뀌지 않습니다.

설치 후 웹 콘솔의 **클러스터** 및 **워커 노드** 페이지에서 GPU 클러스터와 워커 노드를 추가할 수도 있습니다.

### 외부 데이터베이스 사용 { #using-an-external-database }

TokenFlash는 기본적으로 내장 PostgreSQL 데이터베이스를 사용합니다. 외부 PostgreSQL 또는 MySQL 데이터베이스를 사용하려면 `server.externalDatabaseURL`을 설정합니다.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set-file server.externalDatabaseURL="${TOKENFLASH_DB_URL_FILE:?}"
```

### 사용자 지정 인증서로 HTTPS 활성화 { #enabling-https-with-a-custom-certificate }

`server.ingress.hostname`을 설정하고 `server.ingress.tls`에 PEM 형식의 인증서와 개인 키를 함께 지정합니다. 호스트 이름을 입력하지 않거나 인증서와 개인 키 중 하나만 지정하면 Helm이 설치를 거부합니다. 개인 키가 담긴 설정 파일은 저장소 밖에서 읽기 권한을 제한해 보관합니다.

```yaml
# values.yaml
server:
  ingress:
    hostname: tokenflash.example.com
    tls:
      cert: |-
        -----BEGIN CERTIFICATE-----
        MIID...
        -----END CERTIFICATE-----
      key: |-
        -----BEGIN PRIVATE KEY-----
        MIIE...
        -----END PRIVATE KEY-----
```

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f values.yaml
```

### Higress 게이트웨이 리소스 산정 { #sizing-the-higress-gateway }

Higress 게이트웨이(Envoy)는 클라이언트의 모든 추론 트래픽을 처리합니다. 라우트 및 설정 변경이 잦거나 동시 연결이 많아지면 메모리 사용량이 증가합니다. 언어 모델의 스트리밍 응답은 연결을 오래 유지하므로 부하가 지속되면 메모리 사용량이 계속 늘어날 수 있습니다. 기본 제공 `higress-core` 하위 차트는 요청량과 상한이 모두 CPU `2`코어, 메모리 `2Gi`입니다. 지속적인 부하에 대비해 TokenFlash 차트는 게이트웨이 **상한**을 CPU `4`코어, 메모리 `4096Mi`로 높이고 요청량은 CPU `2`코어, 메모리 `2048Mi`로 유지합니다.

!!! warning

    메모리 부족으로 게이트웨이가 종료되면(OOMKilled) 해당 게이트웨이가 처리 중인 모든 추론 요청이 끊깁니다. 워커가 게이트웨이를 통해 서버에 연결한 경우 워커 연결도 함께 끊겨 클러스터 전체에서 재연결이 발생하고 모델 서비스를 일시적으로 사용할 수 없게 될 수 있습니다. 아래 [워커를 서버에 직접 연결](#connecting-workers-directly-to-the-server)을 참고하세요.

리소스 조정 원칙

- **메모리가 상한에 도달하기 전에 감시합니다.** 기본 제공 Prometheus는 게이트웨이의 Envoy 통계를 수집합니다. `envoy_server_memory_allocated`와 `envoy_server_memory_heap_size`에 알림을 설정하세요. Higress가 별도 네임스페이스에서 실행된다면 `gateway.namespace`를 참고합니다. `container_memory_working_set_bytes`는 kubelet/cAdvisor 메트릭으로 클러스터 수준 Prometheus에서 수집합니다. 정상적인 운영 중에도 메모리 사용량이 상한에 계속 가까워진다면 OOMKill이 발생하기 전에 `higress-core.gateway.resources.limits.memory`를 높이세요.
- **게이트웨이 가용성** — 기본 복제본 수는 `2`개(`higress-core.gateway.replicas`)입니다. 각 복제본은 전체 라우트 설정을 유지하면서 동시 요청을 분산 처리합니다. `higress-core.gateway.service.externalTrafficPolicy`가 `Local`이면 준비된 로컬 게이트웨이 엔드포인트가 있는 노드에만 요청을 보냅니다. LoadBalancer 서비스에서는 `healthCheckNodePort`로 확인할 수 있습니다. NodePort 서비스를 사용하면 외부 로드 밸런서에 상태 확인을 별도로 설정합니다.
- **메모리 상한에 여유를 둡니다.** 하위 차트에는 CPU 사용률을 기준으로 동작하는 HPA가 포함됩니다. 요청 부하를 분산할 수 있지만 게이트웨이의 메모리 사용량은 연결 수와 요청 크기에 따라 증가하므로 **메모리 부족을 방지하지는 못합니다**. 자동 확장을 사용해도 메모리 상한에 여유를 두세요.
- **HPA가 `replicas` 설정보다 우선합니다.** `higress-core.gateway.autoscaling.enabled=true`이면 Deployment에서 `replicas`를 사용하지 않습니다. 하위 차트의 `autoscaling.minReplicas` 기본값은 `1`이므로 HPA만 켜면 게이트웨이가 Pod 하나까지 축소될 수 있습니다. HPA를 사용할 때는 `autoscaling.minReplicas`를 `2` 이상으로 설정하세요.

```yaml
# values.yaml
higress-core:
  gateway:
    replicas: 2
    resources:
      requests:
        cpu: 2000m
        memory: 4096Mi
      limits:
        cpu: 4000m
        memory: 8192Mi   # raise further if memory keeps climbing
    autoscaling:
      enabled: true
      minReplicas: 2    # the HPA ignores `replicas`; keep this >= 2
      maxReplicas: 5
      targetCPUUtilizationPercentage: 80
```

#### 이미지 요청에 필요한 리소스 산정 { #sizing-for-image-requests }

라우트와 연결은 평상시 메모리 사용량에 영향을 줍니다. 메모리 사용량이 급증하는 주요 원인은 요청 크기입니다. 요청을 검사하거나 수정하는 게이트웨이 플러그인이 각각 요청 본문 전체를 버퍼에 저장하므로 메모리 사용량은 처리 중인 전체 요청 크기(동시 요청 수 × 본문 크기)에 따라 증가합니다. 대표적인 예는 Base64로 인코딩한 이미지를 포함한 요청입니다. JSON에서 각 이미지는 파일 크기의 약 1.33배를 차지합니다.

아래 수치는 게이트웨이 Pod 하나(CPU 2코어, 메모리 4Gi)에 TokenFlash 기본 플러그인과 모의 업스트림을 연결해 측정한 결과입니다. 각 조건에서 새 Pod를 시작해 60초 동안 스트리밍 부하를 가했습니다. 실제 리소스 산정 시 대략적인 규모를 파악하는 용도로 사용하세요.

| 이미지 수 | 요청 본문 | 동시 요청 수 | 처리 중인 데이터 | 유휴 상태 대비 메모리 증가량 |
|---|---|---|---|---|
| 1 | 1.3 MB | 64 | 85 MB | 약 0.1GiB |
| 8 | 10.7 MB | 4 | 43 MB | 약 0.2GiB |
| 32 | 42.7 MB | 4 | 171 MB | 약 1.8GiB |
| 32 | 42.7 MB | 16 | 683 MB | **OOMKilled** |

요청 본문 크기보다 요청당 메모리 사용량이 더 빠르게 증가하며 부하가 끝나도 메모리가 즉시 반환되지 않습니다. 처리 중인 요청의 총바이트 수를 기준으로 산정하세요. 메모리가 4Gi인 Pod에서는 처리 중인 요청 본문의 합계를 약 200MB 미만으로 유지하거나 `higress-core.gateway.resources.limits.memory`를 높입니다. 여러 이미지를 포함하는 요청이 많다면 8Gi부터 테스트해 보세요. 복제본을 추가해 요청을 분산하는 방법도 있습니다.

Higress 세부 설정은 [Higress Helm 문서](https://higress.cn/en/docs/latest/ops/deploy-by-helm)를 참고하세요.

### 워커를 서버에 직접 연결 { #connecting-workers-directly-to-the-server }

워커는 등록, 하트비트 전송, 모델 및 인스턴스 변경 감지를 위해 서버와 통신합니다. 프록시 모드가 `tunnel`이면 WebSocket 연결도 유지합니다. 이 제어 트래픽은 클라이언트의 추론 트래픽과 분리해 **Higress 게이트웨이를 거치지 않도록** 구성하세요. 게이트웨이를 거치면 재시작이나 메모리 부족으로 인한 종료 시 모든 워커 연결이 동시에 끊깁니다.

차트에서 관리하는 워커는 `worker.enabled=true`로 설정하고 `worker.serverURL`을 지정하지 않으면 게이트웨이를 거치지 않고 클러스터 내부의 서버 서비스(`http://<release>-server.<namespace>.svc:<server.apiPort>`)에 등록합니다. 주소를 직접 설정할 때는 ClusterIP 서비스(`<release>-server-cluster-ip`)를 권장합니다. 헤드리스 서비스 이름은 Pod IP로 확인되므로 서버 장애 조치 후 예전 주소를 계속 사용할 수 있습니다.

**클러스터 등록**으로 등록한 클러스터나 `--server-url` 옵션으로 실행한 워커는 연결 경로를 확인해야 합니다. 등록 매니페스트의 `worker.serverURL` 값은 서버에서 받아 옵니다. 서버는 클러스터별 **서버 URL**, `server_external_url`, 요청 호스트 순서로 주소를 결정합니다. 클러스터별 설정이 없으면 일반적으로 서버의 외부 URL이 사용됩니다. Helm 배포에서는 주로 Higress 게이트웨이의 인그레스 주소입니다. 이 구성에서 게이트웨이 메모리가 부족해지면 다음 문제가 발생할 수 있습니다.

- 모든 워커와 서버의 연결이 동시에 끊깁니다. `tunnel` 모드에서는 터널을 거쳐 전달 중이던 추론 스트림이 모두 중단됩니다. 터널 클라이언트는 임의 지연을 추가하고 재시도 간격을 1초에서 최대 60초까지 지수적으로 늘리며 재연결합니다. `direct` 및 `worker` 모드에서는 터널을 사용하지 않지만 모델과 인스턴스의 변경을 감지하는 장기 HTTP 스트림은 끊깁니다. 그 결과 여러 워커가 동시에 재연결하고 목록을 다시 조회합니다. 주기적으로 전송되는 하트비트는 다음 주기에 재시도합니다.
- 장애가 하트비트 유예 시간(`TOKENFLASH_WORKER_HEARTBEAT_GRACE_PERIOD`, 기본 150초)을 넘으면 워커가 오프라인으로 표시되고 모델 라우트에서 제외됩니다. 추론 프로세스가 실행 중이어도 모델 서비스가 중단될 수 있습니다.

제어 경로를 게이트웨이와 분리하려면 워커가 서버에 직접 연결할 수 있는 주소를 지정합니다.

- **클러스터 등록으로 추가한 경우** — 해당 클러스터의 **서버 URL**에 직접 연결 주소를 지정합니다. 워커와 서버가 같은 클러스터에 있으면 내부 서비스 주소를 사용하고, 다르면 서버 서비스 전용 NodePort 또는 LoadBalancer 주소를 사용합니다. 등록 매니페스트를 다시 받아 적용합니다. `helm upgrade --set worker.serverURL=…`만 실행하면 다음 매니페스트 적용 시 초기화 Job이 서버에서 렌더링한 값으로 워커를 재설치해 게이트웨이 주소가 복원됩니다. 매니페스트로 관리하는 릴리스가 있을 때 워커 전용 릴리스를 추가하면 DaemonSet과 오퍼레이터가 중복됩니다. `hostNetwork` 포트 충돌을 방지하는 안티어피니티 규칙으로 인해 Pod가 대기 상태에 머물 수 있습니다.
- **Kubernetes 외부의 워커** — 실행 시 `--server-url`에 서버의 직접 연결 주소를 지정합니다.
- **워커 전용 Helm 릴리스** — 같은 네임스페이스에 직접 설치할 때 이미지 가져오기용 Secret이 이미 있으면 `imagePullSecret.create: false`로 설정합니다. `registrationTokenSecretName`에는 대상 클러스터용 Secret 이름(예: `registration-token`)을 지정합니다. 이 Secret에는 `TOKENFLASH_TOKEN` 키가 있어야 합니다. 서버만 설치하면 해당 Secret은 생성되지 않습니다. 워커 릴리스에서 서버와 게이트웨이는 비활성화합니다. 등록 매니페스트로 관리하는 클러스터는 이 단계를 건너뜁니다.

```yaml
# values.yaml for a worker-only release in the server's cluster
server:
  enabled: false
higress-core:
  enabled: false
imagePullSecret:
  create: false
registrationTokenSecretName: registration-token
worker:
  enabled: true
  serverURL: http://tokenflash-server-server-cluster-ip.tokenflash-system.svc:30080
```

이제 게이트웨이는 클라이언트의 추론 트래픽만 처리하므로 재시작해도 워커 등록, 하트비트 및 변경 감지에 영향을 주지 않습니다. 프록시 모드는 [워커 연결 모드](../user-guide/cluster-management.md#worker-connection-modes)를 참고하세요.

### Higress에서 Watch 요청 분리 { #isolating-watch-requests-in-higress }

기존에는 서버의 `/v2` API에 대한 장기 Watch 스트림이 게이트웨이의 `/` 라우트를 사용했습니다. 이 경로에서는 요청마다 각 추론 Wasm 필터에 컨텍스트가 생성됩니다. 컨텍스트가 생성 시점의 Wasm VM을 계속 참조하므로 스트림이 열려 있는 동안 Higress가 이전 VM을 해제할 수 없었습니다. 현재 서버는 기본적으로 `GET` 요청 중 경로가 `/v2`로 시작하는 요청을 이 필터에서 분리합니다. 기본 인그레스와 함께 `<release>-api` 인그레스(`/v2`, `pathType: Prefix`)를 만들고 해당 라우트에서 추론 Wasm 필터를 비활성화하는 EnvoyFilter를 생성합니다. 인증 및 요청 헤더 정리는 유지됩니다. 기존 스트림은 재연결할 때까지 원래 라우트를 사용합니다.

서버의 `gateway_watch_isolation` 설정(`--gateway-watch-isolation`, `TOKENFLASH_GATEWAY_WATCH_ISOLATION`)으로 이 동작을 제어합니다.

- `auto`(기본값) — Higress 버전이 2.2.8 이상이면 활성화합니다. 게이트웨이 네임스페이스에서 `app.kubernetes.io/version` 레이블을 `higress-config` ConfigMap, `higress-gateway` Deployment 순으로 확인합니다. 내장 게이트웨이는 포함된 버전을 사용합니다. 버전을 확인할 수 없으면 분리를 비활성화하고 서버 로그에 이유를 기록합니다.
- `on` — 게이트웨이 버전과 관계없이 활성화합니다. 라우트별 `FilterConfig.disabled` 설정을 지원하는 게이트웨이에서만 사용하세요. 이전 버전의 Envoy는 전체 라우트 설정을 거부할 수 있습니다.
- `off` — 관련 리소스를 생성하지 않으며 이전에 생성한 리소스도 삭제합니다.

이전 버전의 서버는 서버 릴리스에서 `gateway.watchIsolation.enabled=true`로 직접 활성화할 수 있습니다. `higress-core.global.enableIstioAPI=true` 설정이 필요합니다. `<release>-watch` 인그레스가 새 `GET` 요청 중 `watch=true` 조건과 정확히 일치하는 경로(`/v2/models`, `/v2/model-instances`, `/v2/model-files`, `/v2/inference-backends`, `/v2/benchmarks`, `/v2/cache-service-instances`)에만 적용됩니다. 또한 추론 Wasm 필터 10개를 건너뛰는 `<release>-watch-disable-ai-wasm` EnvoyFilter가 생성됩니다. 이 리소스를 수동으로 생성한 적이 있다면 활성화 전에 Helm 소유권을 확인하세요.

### 사설 레지스트리에서 이미지 가져오기 { #pulling-images-from-a-private-registry }

미러링한 사설 레지스트리에서 TokenFlash 서버 및 워커, higress-plugins와 기본 제공 higress-core 게이트웨이, 컨트롤러, 파일럿 이미지를 가져오려면 `global.hub` 값을 변경합니다.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

`global.hub` 값은 서버에 `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY`로도 전달되므로 vLLM이나 llama.cpp 같은 추론 엔진 이미지도 같은 레지스트리에서 가져옵니다.

Promtail이나 Higress 내장 플러그인 서버를 활성화했다면 [각각의 사설 이미지 저장소를 따로 설정](./air-gapped.md#optional-higress-images-for-helm)합니다.

TokenFlash 워크로드에 이미지 가져오기용 인증 정보를 제공하기 위해 차트에서 `tokenflash-image-pull-secret`라는 이름의 `docker-registry` Secret을 만들 수 있습니다.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f "${TOKENFLASH_PULL_VALUES:?}"
```

기존 Secret을 참조하려면 `global.imagePullSecrets` 값을 변경합니다.

```yaml
global:
  imagePullSecrets:
    - name: my-existing-secret
```

## 차트 매개변수 { #chart-parameters }

자주 사용하는 매개변수는 다음과 같습니다. 전체 목록과 정확한 기본값은 차트의 `charts/tokenflash-chart/values.yaml` 및 `charts/tokenflash-chart/README.md`를 참고하세요.

| 매개변수 | 기본값 | 설명 |
| -------------------------------------- | ------------------------ | -------------------------------------------------------------------------- |
| `debug` | `false` | 디버그 모드를 활성화합니다. |
| `registrationToken` | `null` | 워커 등록 토큰입니다. `null`이면 임의로 생성한 값을 재사용합니다. |
| `clusterDomain` | `cluster.local` | Kubernetes 클러스터의 서비스 도메인 접미사입니다. |
| `global.hub` | `docker.io` | 컨테이너 레지스트리 호스트입니다. 사설 레지스트리를 사용할 때 변경합니다. |
| `global.imagePullSecrets` | `[tokenflash-image-pull-secret]` | 모든 Pod에 연결되고 하위 차트에 전달되는 이미지 가져오기용 Secret 목록입니다. |
| `global.nodeSelector` | `{}` | 모든 구성 요소에 적용되는 기본 nodeSelector입니다. 구성 요소별로 값을 지정하면 해당 값이 우선합니다. |
| `image.repository` | `tokenflash/tokenflash` | 네임스페이스를 포함한 이미지 저장소입니다. 최종 참조는 `{global.hub}/{repository}:{tag}`입니다. |
| `image.tag` | `null` | 이미지 태그입니다. 기본값은 차트의 `appVersion`입니다. |
| `image.pullPolicy` | `IfNotPresent` | 이미지 가져오기 정책입니다. |
| `imagePullSecret.credentials.registry` | `docker.io` | 차트에서 이미지 가져오기용 Secret을 생성할 때 사용할 레지스트리 호스트입니다. |
| `imagePullSecret.credentials.username` | `null` | 레지스트리 사용자 이름입니다. 비밀번호와 함께 지정하면 Secret을 생성합니다. |
| `imagePullSecret.credentials.password` | `null` | 레지스트리 비밀번호입니다. 사용자 이름과 함께 지정하면 Secret을 생성합니다. |
| `server.ingress.hostname` | `null` | 서버 인그레스 호스트 이름입니다. |
| `server.ingress.tls.cert` | `null` | 인그레스 TLS 인증서(PEM)입니다. 개인 키와 함께 지정하면 HTTPS가 활성화됩니다. |
| `server.ingress.tls.key` | `null` | 인그레스 TLS 개인 키(PEM)입니다. |
| `server.externalDatabaseURL` | `null` | 외부 데이터베이스 연결 문자열(PostgreSQL 또는 MySQL)입니다. |
| `server.dataVolume.hostPath` | `null` | 서버 데이터 볼륨의 호스트 경로입니다. PVC 대신 hostPath를 사용합니다. |
| `server.dataVolume.size` | `100Gi` | 서버 데이터 볼륨의 크기(PVC)입니다. |
| `server.apiPort` | `30080` | API 서비스 포트입니다. |
| `server.metricsPort` | `10161` | 서버 메트릭 포트입니다. |
| `server.environmentConfig` | `{}` | TokenFlash 서버에 추가로 전달할 환경 변수입니다. |
| `server.nodeSelector` | `{}` | 서버 Pod의 nodeSelector입니다. 값이 있으면 `global.nodeSelector`를 대체합니다. |
| `gateway.ingressClassname` | `higress` | Higress IngressClass 이름입니다. 해당 클래스를 찾으면 클러스터 내부 게이트웨이 모드를 사용합니다. |
| `gateway.watchIsolation.enabled` | `false` | `/v2` 라우트를 자체적으로 분리하지 않는 서버의 Watch 요청을 수동으로 분리합니다. [Higress에서 Watch 요청 분리](#isolating-watch-requests-in-higress)를 참고하세요. |
| `higress-core.enabled` | `true` | 기본 제공 Higress 게이트웨이를 배포합니다. 이미 설치한 경우 비활성화합니다. |
| `higress-core.gateway.replicas` | `2` | Higress 게이트웨이 복제본 수입니다. 가용성을 위해 2개 이상 유지하세요. |
| `higress-core.gateway.resources` | 상한 CPU `4`코어 / 메모리 `4096Mi` | 게이트웨이 리소스입니다. 하위 차트의 기본값보다 상한을 높였습니다. [Higress 게이트웨이 리소스 산정](#sizing-the-higress-gateway)을 참고하세요. |
| `higress-core.gateway.autoscaling.enabled` | `false` | 게이트웨이의 CPU 기반 HPA입니다. 메모리 부족을 방지할 수 없으므로 메모리 상한을 별도로 산정하세요. |
| `higress-core.gateway.autoscaling.minReplicas` | `1` | HPA 사용 시 최소 복제본 수입니다. HPA가 `replicas` 설정보다 우선하므로 이 값은 2 이상으로 유지하세요. |
| `worker.serverURL` | `""` | 워커 등록 시 연결할 서버 주소입니다. 비워 두면 클러스터 내부의 서버 서비스를 사용합니다. 게이트웨이를 거치지 않는 주소를 권장합니다. |
| `worker.enabled` | `false` | 워커 DaemonSet을 생성합니다. |
| `worker.gpuVendors` | `[nvidia]` | GPU 공급자 목록입니다. 각 공급자에 대해 DaemonSet 하나를 생성하고 별도로 CPU DaemonSet을 생성합니다. |
| `worker.cpuEnabled` | `true` | CPU 워커 DaemonSet을 생성합니다. `false`로 지정하면 GPU 공급자를 하나 이상 지정해야 합니다. |
| `worker.nodeSelector` | `{}` | 워커의 기본 nodeSelector입니다. 값이 있으면 `global.nodeSelector`를 대체합니다. |
| `worker.port` | `10150` | 워커 서비스 포트입니다. |
| `worker.metricsPort` | `10151` | 워커 메트릭 포트입니다. |
| `worker.dataDir` | `/var/lib/tokenflash` | 각 워커 Pod의 `/var/lib/tokenflash`에 마운트할 호스트 경로입니다. |
| `worker.environmentConfig` | `{}` | TokenFlash 워커에 추가로 전달할 환경 변수입니다. |

## 설치 제거 { #uninstallation }

삭제 전에 현재 컨텍스트, 네임스페이스, 릴리스 이름, 소유자 및 백업을 확인합니다. 다음 명령은 리소스를 조회하기만 합니다. 설치하지 않은 리소스 유형은 건너뜁니다.

```bash
kubectl config current-context
helm list -A
kubectl get pvc -n tokenflash-system
kubectl get instances.worker.tokenflash.ai -A
kubectl get workloads.kueue.x-k8s.io -A
```

1. 컨트롤러가 실행 중일 때 새 작업 접수를 중지하고 해당 릴리스의 워크로드만 순차적으로 종료합니다. 각 테넌트의 네임스페이스에 이 릴리스에 속한 `Instance`와 `Workload`가 남아 있는지 확인합니다.

2. 오퍼레이터를 제거하는 경우 워크로드를 종료한 다음 해당 설치 전용 워커 및 장치 컨트롤러를 중지합니다. Kueue는 계속 실행합니다. 이 릴리스만 사용하는 리소스를 `LocalQueue`, `ClusterQueue`, `AdmissionCheck`, `ResourceFlavor` 순서로 정리합니다. 각 단계의 파이널라이저가 완료될 때까지 기다립니다. 삭제가 중단되면 담당 컨트롤러를 복구하고 이벤트를 확인합니다.

3. 각 릴리스를 따로 확인합니다. 워커 릴리스 `tokenflash`와 서버 릴리스 `tokenflash-server`의 네임스페이스가 다를 수 있습니다. 예제의 이름을 실제 값으로 바꾼 후 모의 실행으로 삭제 대상을 확인합니다. 확인한 릴리스에만 `helm uninstall`을 실행하세요.

```bash
helm uninstall tokenflash -n tokenflash-system --dry-run
helm uninstall tokenflash-server -n tokenflash-system --dry-run
```

공유 Kueue, NFD, Higress 리소스는 유지합니다. 다른 서비스가 웹훅과 APIService를 사용하는지도 확인합니다. CRD를 삭제하면 클러스터 전체에서 해당 유형의 모든 객체가 삭제됩니다. 재설치하려면 네임스페이스와 서버 PVC(예: `tokenflash-data-dir-tokenflash-server-server-0`)를 유지하세요. 회수 정책이 `Delete`인 경우 PVC를 삭제하면 저장된 데이터도 삭제될 수 있습니다.
