# 멀티프로세싱 백엔드로 분산 vLLM 실행 { #running-distributed-vllm-with-the-multiprocessing-backend }

워커 한 대의 GPU 메모리나 연산 성능이 부족하면 vLLM을 통해 모델 인스턴스 하나를 여러 워커에 분산해 추론할 수 있습니다. TokenFlash는 여러 노드에 걸친 프로세스를 **하나의 모델 인스턴스**로 관리하고 OpenAI 호환 엔드포인트 하나를 제공합니다.

vLLM의 `--distributed-executor-backend` 매개변수로 `ray` 또는 `mp`(멀티프로세싱)를 선택할 수 있습니다. 여기서는 **MP 백엔드**로 텐서 병렬 처리(TP)와 데이터 병렬 처리(DP)를 조합해 여러 워커에서 분산 추론을 실행합니다.

이 튜토리얼에서는 TokenFlash에서 워커 간 분산 추론을 활성화하고 MP 백엔드를 명시적으로 선택한 다음 텐서 병렬 처리와 데이터 병렬 처리를 조합해 모델 인스턴스 하나를 두 노드에 배포합니다.

!!! note

    - **백엔드 매개변수**에 `--distributed-executor-backend=mp`를 명시적으로 지정하거나 백엔드 버전이 `-custom`로 끝나는 사용자 지정 이미지에서 vLLM `0.18.0` 이상을 사용하면 MP 백엔드가 적용됩니다. vLLM은 `0.18.0`부터 기본적으로 Ray에 의존하지 않으므로 TokenFlash는 시작 실패를 방지하기 위해 자동으로 `mp`로 전환합니다.
    - Ray와 MP의 차이, 헤드리스 팔로워, `dp_only`, `mp_only`, `nested` 토폴로지에 대한 설명은 [내장 추론 백엔드](../user-guide/built-in-inference-backends.md)의 `Distributed Inference Across Workers` 섹션을 참조하세요.
    - 이 기능은 현재 실험 단계입니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 조건을 확인하세요.

- TokenFlash가 설치되어 실행 중이어야 합니다.
- **Linux 노드 2대 이상**이 필요합니다. 모든 노드에 **동일한 모델의 GPU가 같은 수량**으로 장착되어 있어야 합니다. 이 예시에서는 **노드 2대 × GPU 8개**(총 16개)를 사용합니다. NVIDIA, AMD, Ascend 등 각 제조사의 가속기에 맞는 구성을 선택합니다.
- 성능을 높이려면 노드 간 고속 연결을 사용하는 것이 좋습니다. 예를 들면 NVLink나 InfiniBand를 사용할 수 있습니다.
- **참여하는 모든 노드에서 동일한 경로**로 모델 파일에 접근할 수 있어야 합니다. 공유 파일 시스템을 사용하거나 각 노드의 동일한 경로에 미리 다운로드하세요.
- `tensor-parallel-size=8` 및 `data-parallel-size=2` 구성에 맞는 모델을 선택합니다. 데이터 병렬 복제본 하나가 GPU 8개를 장착한 노드 한 대를 모두 사용하는 구성입니다.

!!! note

    이 예시에서는 데이터 병렬 복제본 하나(`tensor-parallel-size=8`)가 GPU 8개를 장착한 노드 한 대를 전부 사용합니다. 모델과 하드웨어에 맞게 `--tensor-parallel-size` 및 `--data-parallel-size` 값을 조정하세요.

## 1단계. TokenFlash 워커 추가 { #step-1-add-tokenflash-workers }

[설치 가이드](../installation/installation.md)에 따라 각 노드에서 참여 명령을 실행해 동일한 TokenFlash 클러스터에 추가합니다.

참여가 완료되면 TokenFlash UI의 **워커 노드** 페이지에서 두 노드 모두 Ready 상태이며 GPU가 목록에 표시되는지 확인합니다.

![워커 페이지에서 두 노드가 Ready 상태로 표시된 화면](../assets/tutorials/running-distributed-vllm-with-multiprocessing/1-workers-ready.png)

## 2단계. MP 백엔드로 모델 배포 { #step-2-deploy-the-model-with-the-mp-backend }

1. **모델 배포** 페이지로 이동합니다.
2. **모델 배포**를 클릭하고 모델 소스(예를 들어 **로컬 경로**)를 선택한 다음 모든 노드에서 동일한 모델 경로를 입력합니다.
3. `Backend`가 `vLLM`으로 설정되어 있는지 확인합니다.
4. 고급 설정에서 **노드 간 분산 추론 허용** 옵션을 선택해 워커 간 분산 추론을 활성화합니다.
5. **백엔드 매개변수**에 다음 매개변수를 추가합니다.

    ```bash
    --distributed-executor-backend=mp
    --tensor-parallel-size=8
    --data-parallel-size=2
    --enable-expert-parallel
    ```

6. 호환성 검사를 통과하면 **저장**을 클릭해 배포합니다.


!!! tip "분산 인스턴스 전체를 하나의 배포로 구성"

    여러 노드에 걸친 분산 인스턴스는 **하나의 배포**로 구성하는 것이 좋습니다. 앞서 설명한 대로 배포를 하나만 만들면 TokenFlash가 다음 작업을 수행합니다.

    - 두 워커의 GPU(이 예시에서는 16개)를 선택하고 노드별 `--data-parallel-size-local` 값을 계산합니다. 따라서 `--data-parallel-size-local` 값을 **직접 설정할 필요가 없습니다**.
    - 다중 노드 토폴로지 매개변수 `--nnodes`, `--node-rank`, `--master-addr`, `--master-port`를 추가합니다.
    - 팔로워 인스턴스에 `--headless` 옵션을 자동으로 추가합니다. 팔로워는 별도 API 엔드포인트를 열지 않고 분산 연산에만 참여합니다. 팔로워 로그에 `--headless`가 표시되는 것은 정상입니다.

!!! note "자동 스케줄링 조건을 충족하지 못하는 경우"

    GPU 메모리가 `gpu_memory_utilization` 요건을 충족하지 못하는 등 자동으로 리소스를 할당할 수 없는 경우 **스케줄링 방식**을 **수동** 또는 **GPU 지정**으로 바꿉니다. 그런 다음 **GPU 선택기**에서 두 워커의 GPU를 각각 8개씩 총 16개 선택합니다. 자동 스케줄링 조건은 [내장 추론 백엔드](../user-guide/built-in-inference-backends.md)를 참조하세요.


!!! note "여러 배포를 사용한 수동 데이터 병렬 구성"

    TokenFlash 2.3.1 이후에 추가된 `TOKENFLASH_MANUAL_DP`를 사용하면 최신 vLLM MP 버전에서도 여러 배포를 하나의 DP 그룹으로 직접 묶을 수 있습니다. 각 배포의 **환경 변수**에 다음 설정을 추가합니다.

    ```bash
    TOKENFLASH_MANUAL_DP=1
    ```

    예를 들어 각 노드에 GPU가 8개씩 장착된 노드 두 대가 있다면 배포를 두 개 만듭니다. 각 배포에서 해당 노드의 GPU 8개를 직접 선택하고 **백엔드 매개변수**를 다음과 같이 설정합니다.

    ```bash
    --distributed-executor-backend=mp
    --tensor-parallel-size=8
    --data-parallel-size=2
    --data-parallel-size-local=1
    --data-parallel-external-lb
    --data-parallel-rank=0
    --data-parallel-address=<your-dp-coordinator-ip>
    --data-parallel-rpc-port=13345
    ```

    `<your-dp-coordinator-ip>`를 첫 번째 노드의 IP 주소로 바꾸세요. 두 번째 배포에서는 같은 매개변수를 사용하되 `--data-parallel-rank` 값만 `1`로 바꿉니다. `TOKENFLASH_SKIP_GPU_COUNT_CHECK`를 따로 설정할 필요는 없습니다.

## 3단계. 배포 모니터링 { #step-3-monitor-deployment }

**모델 배포** 페이지에서 배포 상태를 확인합니다. **다중 노드 추론**에 마우스 포인터를 올리면 각 워커에서 해당 인스턴스가 사용하는 GPU를 확인할 수 있습니다. **로그 보기**를 클릭하면 실시간 로그가 표시됩니다.

- **리더** 인스턴스는 모델을 불러오고 OpenAI 호환 엔드포인트를 제공합니다.
- **팔로워** 인스턴스의 로그에 `--headless`가 표시되는 것은 정상입니다. 이는 팔로워가 분산 연산에만 참여하고 API 포트를 사용하지 않는다는 뜻입니다.

모델을 불러오는 데 몇 분이 걸릴 수 있습니다.

![배포 상세 화면에서 워커별 분산 상태 확인](../assets/tutorials/running-distributed-vllm-with-multiprocessing/3-distributed-across-workers.png)

## 4단계. 체험 센터에서 확인 { #step-4-verify-via-the-playground }

배포가 실행 상태가 되면 TokenFlash 체험 센터에서 직접 확인합니다. 모든 외부 요청은 리더가 받아 팔로워에 분배하므로 워커 한 대에 배포했을 때와 같은 방법으로 사용할 수 있습니다.

1. **체험 센터** > **텍스트 대화** 메뉴로 이동합니다.
2. 사용 가능한 모델이 하나이면 자동으로 선택됩니다. 여러 개이면 오른쪽 위의 드롭다운에서 사용할 모델을 선택합니다.
3. 프롬프트를 입력하고 모델과 대화합니다.

![체험 센터에서 분산 모델과 대화하는 화면](../assets/tutorials/running-distributed-vllm-with-multiprocessing/4-playground-chat.png)

이제 TokenFlash 클러스터에서 vLLM의 MP 백엔드로 여러 노드에 걸쳐 분산 추론을 실행할 수 있습니다.

추가 지원이 필요하면 TokenFlash 지원팀에 문의하세요.
