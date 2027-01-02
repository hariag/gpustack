# Kubernetes로 GPU 클러스터 추가 { #adding-a-gpu-cluster-using-kubernetes }

Kubernetes 클러스터를 TokenFlash에 GPU 클러스터로 등록할 수 있습니다.

## 사전 준비 { #preparation }

대상 노드마다 컨테이너 런타임을 구성하고 Kubernetes에 해당 RuntimeClass를 등록합니다. 이 예시에서는 K3s를 사용합니다.

## Kubernetes 클러스터 만들기 { #create-kubernetes-cluster }

[Kubernetes 클러스터 등록](../user-guide/cluster-management.md#register-kubernetes-cluster)의 절차를 참조하세요.

고급 옵션을 펼치고 저장하기 전에 다음 설정을 확인하세요.

| 설정 항목 | 확인 사항 |
| --- | --- |
| 네임스페이스 | 비워 두면 `tokenflash-system`을 사용합니다. |
| 데이터 볼륨 | 첫 번째 볼륨의 이름은 `tokenflash-data-dir`로 고정됩니다. 컨테이너 내부의 `/var/lib/tokenflash`에 읽기 및 쓰기 권한으로 마운트되며 이 경로는 변경할 수 없습니다. |
| 호스트 경로 | 각 워커의 기본 경로는 `/var/lib/tokenflash`입니다. 기존 데이터가 다른 위치에 있다면 실제 저장 경로를 입력하세요. 빈 디렉터리가 생성되어도 기존 파일은 이동하지 않습니다. |
| 이미지 레지스트리 | 비공개 이미지를 가져오려면 자격 증명을 추가합니다. 기본 레지스트리를 지정할 경우 각 노드에서 접근할 수 있는지 확인하세요. |
| 노드 선택기 | 워커를 배치할 노드의 레이블을 지정합니다. 조건에 맞는 노드가 없으면 워커가 스케줄링되지 않습니다. |

**저장**을 클릭해 클러스터를 만듭니다.

`Kubernetes` 클러스터를 만든 후 **하드웨어 유형 선택**에서 하나 이상의 하드웨어 유형을 선택합니다. CPU 전용 클러스터의 경우 `CPU Node`를 선택합니다.

![NVIDIA GPU 선택](../assets/tutorials/adding-gpucluster-using-kubernetes/nvidia-gpu-vendor.png)

**다음**을 클릭하면 클러스터를 등록할 준비가 되었는지 확인하는 환경 점검 스크립트가 표시됩니다. K3s가 설치된 호스트에서 스크립트를 실행합니다.

![환경 점검](../assets/tutorials/adding-gpucluster-using-kubernetes/check-environment.png)

Kubernetes에 `runtimeclass` 리소스가 있더라도 각 노드의 컨테이너 런타임이 올바르게 구성되었다고 단정할 수 없습니다. GPU 제조사에 맞는 런타임이 대상 노드에 설정되어 있지 않으면 워커가 시작되지 않습니다.

**명령 실행** 단계의 스크립트를 복사해 K3s가 설치된 호스트에서 실행합니다.

![등록 명령 실행](../assets/tutorials/adding-gpucluster-using-kubernetes/run-command.png)

## 워커 프로비저닝 진행 상황 확인 { #waiting-for-workers-to-be-provisioned }

Kubernetes 클러스터에 매니페스트를 적용한 후 **워커 노드** 페이지에 워커 노드가 표시될 때까지 기다립니다.

워커가 `Ready` 상태가 되면 모델을 배포할 수 있습니다.
