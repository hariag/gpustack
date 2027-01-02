# GPU 서비스 인스턴스 { #gpu-service-instances }

GPU 서비스 인스턴스를 사용하면 몇 분 안에 SSH로 접속할 수 있는 GPU 인스턴스를 시작할 수 있습니다.

하나 이상의 디바이스를 갖춘 가상 머신과 유사한 환경에서 학습, 추론, 테스트, 미세 조정 등의 작업을 수행할 수 있습니다.

각 GPU 서비스 인스턴스는 Kubernetes Pod를 기반으로 합니다. GPU 인스턴스와 CPU 전용 인스턴스를 함께 사용하면 가상 머신이나 베어메탈 서버 전체의 자원 활용도를 높일 수 있습니다.

TokenFlash는 여러 Kubernetes 클러스터를 관리하며 한 화면에서 원하는 클러스터에 GPU 서비스 인스턴스를 시작할 수 있습니다.

!!! note "Kubernetes 클러스터 업그레이드"

    업그레이드 전에 클러스터 설정을 백업하고 각 큐를 사용하는 워크로드를 확인하세요. 워커가 정상적으로 실행되면 권한이 있는 관리 환경에서 스케줄링 리소스를 확인합니다. 다음 명령은 리소스 목록만 조회합니다.

    ```bash
    kubectl get localqueues.kueue.x-k8s.io --all-namespaces
    kubectl get clusterqueues.kueue.x-k8s.io,resourceflavors.kueue.x-k8s.io
    ```

    큐를 삭제하기 전에 리소스 소유자와 실행 중인 워크로드를 확인하세요. Kueue CRD가 `Terminating` 상태에 머물러 있거나 워커가 준비되지 않았다면 작업을 멈추고 업그레이드 기록을 확인하세요. 이름이 비슷하다는 이유만으로 리소스가 더 이상 사용되지 않는다고 판단할 수 없습니다.

## 사전 준비 { #prerequisites }

GPU 서비스 인스턴스를 사용하려면 Kubernetes 클러스터가 하나 이상 필요합니다.

클러스터가 없는 상태에서 **GPU 서비스** > **GPU 인스턴스** 페이지를 처음 열면 클러스터를 추가하라는 안내가 표시됩니다.

**Kubernetes 클러스터 추가**를 클릭하면 **리소스 관리** > **클러스터** 페이지로 이동합니다.

클러스터 만들기 마법사는 **환경 선택**(`Kubernetes` 선택) → **설정** → **완료** 순서로 진행됩니다. **설정** 단계에서 클러스터의 **이름**을 입력하고 필요한 경우 **설명**도 작성하세요. **클러스터 유형**에서 **GPU 서비스**를 선택한 후 **저장**을 클릭하세요.

!!! warning

    Kubernetes 클러스터는 **모델 서비스**와 **GPU 서비스** 중 한 용도로만 사용할 수 있습니다.

### 고급 옵션 { #advanced-options }

**GPU 서비스**용 클러스터를 추가할 때 **고급**을 펼치면 추가 설정을 지정할 수 있습니다.

#### 노드에서 인스턴스 유형 자동 생성 { #derive-instance-types-from-nodes }

기본적으로 활성화되어 있습니다. 오퍼레이터가 노드별 디바이스를 감지해 제품별 CPU와 RAM 사전 설정을 기준으로 가속기 모델별 유형과 CPU 전용 유형을 자동으로 만듭니다. 모든 인스턴스 유형을 직접 정의하려면 `Disabled`로 설정하세요. 오퍼레이터가 유형 생성을 중지하면 기존에 자동 생성한 유형을 영구적으로 삭제할 수 있습니다.

![기본적으로 활성화된 노드 기반 인스턴스 유형 자동 생성 설정](../assets/gpuservice/instances/cluster-instance-type-derived.png)

자동 생성 유형 관리 방법은 [GPU 서비스 인스턴스 유형](gpuservice-instance-types.md)을 참고하세요.

#### 노드별 혼합 인스턴스 유형 허용 { #allow-mixed-instance-types-on-a-node }

기본적으로 활성화되어 있어 한 노드에서 서로 다른 인스턴스 유형을 동시에 제공할 수 있습니다. 예를 들어 GPU 노드에서 GPU 인스턴스와 CPU 전용 인스턴스를 함께 실행할 수 있습니다. 각 노드에서 한 가지 인스턴스 유형만 제공하려면 `Disabled`로 설정하세요.

![기본적으로 활성화된 노드별 여러 인스턴스 유형 허용 설정](../assets/gpuservice/instances/cluster-instance-type-mixed.png)

#### GPU 서비스 인스턴스에 대한 접근 허용 { #allow-gpu-service-instances-to-be-accessed }

Kubernetes 노드는 일반적으로 NAT나 방화벽 뒤에 있어 클러스터 외부에서 노드 IP로 접근하지 못할 수 있습니다.

```bash
$ kubectl get nodes -o wide
NAME                                 STATUS   ROLES    AGE   VERSION   INTERNAL-IP   EXTERNAL-IP   OS-IMAGE              KERNEL-VERSION         CONTAINER-RUNTIME
computeinstance-e00agjsc8n3yhxqkh6   Ready    <none>   2h    v1.33.7   10.0.51.32    <none>        Ubuntu 24.04.4 LTS   6.11.0-1016-nvidia     containerd://1.7.34
computeinstance-e00bemd340vg9ypxrv   Ready    <none>   2h    v1.33.7   10.0.51.13    <none>        Ubuntu 24.04.4 LTS   6.11.0-1016-nvidia     containerd://1.7.34
computeinstance-e00g7g0y04ga384xj7   Ready    <none>   2h    v1.33.7   10.2.0.0      <none>        Ubuntu 24.04.4 LTS   6.11.0-1016-nvidia     containerd://1.7.34
computeinstance-e00prd70dh2mne0ajb   Ready    <none>   2h    v1.33.7   10.0.0.57     <none>        Ubuntu 24.04.4 LTS   6.11.0-1016-nvidia     containerd://1.7.34
```

이 경우 GPU 서비스 인스턴스에 접근할 수 있도록 **GPU 서비스 고정 접속 주소**에 LoadBalancer의 가상 IP 같은 주소를 지정하세요.

![GPU 서비스 고정 접근 주소 설정](../assets/gpuservice/instances/cluster-access-address-configure.png)

#### TokenFlash 워커 연결 확인 { #ensure-the-tokenflash-worker-is-reachable }

GPU 서비스에서 인스턴스를 생성, 삭제, 모니터링하려면 일반적으로 GPU 서비스 쪽에서 Kubernetes 클러스터에 접근할 수 있어야 합니다.

TokenFlash 서버가 Kubernetes 클러스터 외부에 있다면 **노드 설정**에서 `proxy_mode=tunnel`을 설정해 TokenFlash 워커의 **터널** 모드를 활성화하세요. 워커가 서버로 연결을 유지하므로 GPU 서비스는 이 터널을 통해 클러스터에 접근할 수 있습니다.

![워커 구성에서 proxy_mode를 tunnel로 설정한 화면](../assets/gpuservice/instances/cluster-worker-proxy-mode-configure.png)

**리소스 관리** > **워커 노드** 페이지의 `Status` 열에서 TokenFlash 서버와 워커의 연결 상태를 확인할 수 있습니다.

## 인스턴스 유형 자동 감지 { #automatic-discovery-of-instance-types }

**GPU 서비스**가 활성화된 Kubernetes 클러스터를 추가하면 TokenFlash Operator가 클러스터의 GPU 디바이스를 자동으로 감지하고 정보를 수집해 GPU 서비스에 사용할 인스턴스 유형을 만듭니다.

인스턴스 유형 관리 방법은 [GPU 서비스 인스턴스 유형](gpuservice-instance-types.md)을 참고하세요. 이 페이지에서는 이어서 인스턴스 배포와 관리 방법을 설명합니다.

## 인스턴스 추가 { #adding-an-instance }

**GPU 서비스** > **GPU 인스턴스** 페이지에서 **GPU 인스턴스 추가**를 클릭해 생성 양식을 여세요.

### 인스턴스 유형 선택 { #instance-type-selection }

맨 왼쪽의 **인스턴스 유형** 열에는 Kubernetes 클러스터에서 감지한 모든 인스턴스 유형이 표시됩니다.

각 인스턴스 유형 카드에서 다음 정보를 확인할 수 있습니다.

![인스턴스 유형 카드](../assets/gpuservice/instances/type-item.png)

- **이름**은 `NVIDIA-H100-80GB-HBM3`과 같은 인스턴스 유형의 제품명입니다. 특수 문자가 포함된 제품명은 Kubernetes 명명 규칙에 맞게 변환됩니다.
- **제조사 / 공급업체**는 오른쪽 위 라벨에 표시됩니다. 예를 들어 `NVIDIA`가 표시되며 CPU 전용인 경우 `GENERIC`이 표시됩니다.
- **RAM / VRAM / CPU**는 이 유형의 한 단위에 할당되는 호스트 RAM, 디바이스 메모리 용량, CPU 코어 수입니다.
- **아키텍처**는 `AMD64` 또는 `ARM64` 등 CPU 아키텍처를 나타냅니다. 호환되는 이미지를 선택할 때 참고하세요.
- **최대 수량**은 한 번에 선택할 수 있는 최대 디바이스 수입니다. 이 값이 0이면 해당 유형의 모든 디바이스가 할당된 상태로, 일부가 반환될 때까지 이 유형을 선택할 수 없습니다.
- **분할 가능** 항목은 해당 유형의 디바이스를 분할할 수 있는 범위입니다. 남은 논리적 분할 한도(%)와 하드웨어 분할을 지원하는 디바이스의 남은 파티션 수가 표시됩니다.

#### 인스턴스 유형의 단위 자원 { #unit-resources-of-an-instance-type }

단위 자원은 유형 한 단위에 할당할 호스트 CPU와 RAM입니다. 가속기 유형은 디바이스 한 대를 기준으로 합니다. 노드에서 자동 생성한 유형은 오퍼레이터가 관리하는 제품별 사전 설정을 따릅니다. 자세한 내용은 단위 자원 참조 문서를 확인하세요. 논리적 슬라이스와 물리적 파티션은 해당 VRAM 비율에 따라 사전 설정값에서 할당량이 정해집니다. 단위 자원을 별도로 지정해 [유형을 직접 만들](gpuservice-instance-types.md#adding-an-instance-type) 수도 있습니다.

#### 전체 디바이스, 논리적 슬라이스 또는 물리적 파티션 선택 { #selecting-a-whole-sliced-or-partitioned-device }

가속기 유형의 경우 **설정** 패널에서 최대 세 가지 할당 방식을 선택할 수 있습니다.

- **GPU 전체**를 선택하면 디바이스 한 대를 단독으로 사용합니다.
- **비율 기준**은 논리적 분할 방식입니다. `VRAM Percentage`와 `Compute Percentage`를 지정하세요. 하나의 물리적 디바이스에서 여러 슬라이스를 동시에 제공하며 실행 중에 각 슬라이스의 한도를 적용합니다.

- **프로필 기준**은 MIG가 활성화된 디바이스를 물리적으로 분할합니다. **분할 프로필**(예: H100의 `1g.10gb`)을 선택하면 오퍼레이터가 MIG 인스턴스를 만듭니다. 이 탭은 클러스터에 MIG가 활성화된 노드가 있을 때만 표시됩니다. 관리자가 노드별로 MIG를 활성화해야 합니다. [GPU 서비스 인스턴스 유형](gpuservice-instance-types.md#physical-partitioning-mig)을 참고하세요.

#### CPU 전용 인스턴스 유형 { #cpu-only-instance-type }

GPU 서비스는 전체 자원 활용도를 높이기 위해 CPU 전용 인스턴스 유형도 지원합니다.

TokenFlash Operator는 CPU 전용 인스턴스 유형에 초깃값으로 `1 CPU + 2 GB RAM`의 고정 사양을 제공합니다. 사양을 변경하려면 [GPU 서비스 인스턴스 유형](gpuservice-instance-types.md)을 참고하세요.

### 인스턴스 템플릿 선택 { #instance-template-selection }

가운데 **인스턴스 템플릿** 열에는 사용할 수 있는 템플릿이 표시됩니다. 인스턴스 유형을 변경하면 템플릿 목록도 갱신됩니다.

템플릿은 **GPU 서비스** > **인스턴스 템플릿** 페이지에서 관리합니다. [GPU 서비스 인스턴스 템플릿](gpuservice-instance-templates.md)을 참고하세요.

### 인스턴스 구성 { #instance-configuration }

맨 오른쪽의 **설정** 양식에서 새 인스턴스의 세부 정보를 설정합니다. 양식은 **기본 정보**, **인스턴스 유형**, **인스턴스 템플릿**, **스토리지**, **SSH 접속 정보**의 다섯 영역으로 나뉩니다.

- **기본 정보**에서 인스턴스 이름과 표시 이름을 지정합니다.
- **인스턴스 유형**에서 유형과 할당 방식(디바이스 전체, 논리적 슬라이스 또는 물리적 파티션)을 선택합니다.
- **인스턴스 템플릿**에서는 이미지, 명령, 환경 변수 등의 설정을 가져올 템플릿을 선택합니다. 템플릿 선택 후에도 설정을 조정할 수 있습니다.
- **스토리지**에서 `Ephemeral` 스토리지 또는 [`Persistent` 스토리지](gpuservice-storage.md)를 선택합니다.
- **SSH 접속**에서 인스턴스에 할당할 [SSH 공개 키](gpuservice-ssh-public-keys.md)를 선택하거나 SSH 접속을 비활성화합니다.

양식을 작성한 뒤 **저장**을 클릭해 인스턴스를 만드세요.

## 인스턴스 찾아보기 { #browse-instances }

생성이 완료되면 **GPU 서비스** > **GPU 인스턴스** 페이지로 돌아갑니다. 모든 인스턴스가 목록에 표시되며 **이름**(표시 이름이 있으면 해당 이름 사용), **연결**, `Status`, **인스턴스 유형**, `GPU`, `VRAM`, `CPU`, `RAM`, **스토리지**, **클러스터**, **생성자**, **생성 일시**, **작업** 등의 열을 확인할 수 있습니다.

**이름** 열에 표시되는 표시 이름이나 이름으로 인스턴스를 필터링할 수 있습니다. **이름** 열을 정렬하면 화면에 표시된 이름을 기준으로 정렬됩니다.

### 인스턴스 접속 { #accessing-an-instance }

**연결** 열에는 인스턴스의 포트 설정에 따라 복사해 사용할 수 있는 SSH 명령이나 클릭할 수 있는 웹 링크 또는 두 가지 모두가 표시됩니다.

예를 들어 SSH 명령을 터미널에 붙여 넣어 인스턴스에 직접 접속할 수 있습니다.

### 메트릭 { #metrics }

`GPU`, `VRAM`, `CPU`, `RAM`, **스토리지** 열에는 실행 중인 인스턴스별 실시간 사용률이 표시됩니다. 페이지가 보이는 동안 몇 초마다 갱신됩니다. 모든 할당 방식에서 **인스턴스별 할당량** 대비 **해당 인스턴스의 사용량**을 표시합니다. 전용 인스턴스는 디바이스 전체, 슬라이스는 할당된 몫, 물리적 파티션은 해당 파티션의 용량을 기준으로 합니다.

측정할 수 없는 값은 0과 구분해 빈 값으로 표시합니다. 예를 들어 MIG 파티션의 GPU 코어 사용률은 드라이버로 측정할 수 없어 `GPU`에는 `--`가 표시되지만 `VRAM`은 정상적으로 표시됩니다.

각 값은 오퍼레이터의 인스턴스 메트릭 하위 리소스와 노드 익스포터에서 가져옵니다. 항목별 데이터 출처와 제한 사항은 인스턴스 메트릭 참조 문서를 확인하세요.

!!! note "위 사용률 표시 예시"

    목록 화면에는 인위적으로 부하를 준 데모 인스턴스 세 개가 있습니다. 각각 Python/PyTorch 루프로 호스트 RAM을 할당하고 디바이스에서 8192×8192 행렬 곱셈(`a = a @ a`)을 반복했습니다. 이 때문에 전용 L40S와 50%로 분할한 H100에서 `GPU` 사용률은 100%입니다. 슬라이스에 할당된 연산량을 모두 사용하면 100%로 표시됩니다. MIG 인스턴스에서는 `GPU`에 `--`가 표시되지만 `CPU`는 100%입니다.

## 인스턴스 편집 { #editing-an-instance }

인스턴스에서 **편집**을 클릭해 설정을 여세요.

현재 표시 이름과 SSH 접속 설정만 변경할 수 있습니다. SSH 공개 키를 추가하거나 삭제할 수 있으며 SSH 접속을 비활성화할 수도 있습니다.

!!! note

    추후 릴리스에서 편집할 수 있는 인스턴스 설정 항목을 확대할 예정입니다.

## 인스턴스 관리 { #operating-an-instance }

GPU 서비스에서는 인스턴스 로그 및 이벤트 조회, 중지, 시작, 삭제 등의 작업을 수행할 수 있습니다.

### 로그 보기 { #view-logs }

**로그 보기**를 클릭하면 인스턴스의 로그가 표시됩니다. Jupyter Notebook이나 TensorBoard 같은 애플리케이션의 출력을 확인할 때 유용합니다.

![인스턴스 로그 조회 화면](../assets/gpuservice/instances/view-logs.png)

### 이벤트 보기 { #view-events }

**이벤트 보기**를 클릭하면 인스턴스의 이벤트가 표시됩니다. 인스턴스가 `Pending`, `Running` 또는 `Failed`에 머물러 있을 때 등 상태 변화를 추적하는 데 유용합니다.

### 중지, 시작, 삭제 { #stopstartdelete }

**중지**를 클릭해 인스턴스를 중지하고 **시작**을 클릭해 다시 시작할 수 있습니다. 일시적으로 자원을 반환한 뒤 나중에 작업을 재개할 때 유용합니다.

!!! warning

    인스턴스를 중지하면 연산 자원이 반환되고 다시 시작하면 인스턴스가 새로 생성됩니다. 이때 새 IP 주소가 할당되고 임시 스토리지에 있던 데이터는 모두 사라집니다.

**삭제**를 클릭하면 인스턴스가 삭제되고 할당된 자원이 모두 반환됩니다.
