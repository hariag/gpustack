# Ascend MindIE로 DeepSeek R1 671B 분산 추론 실행 { #running-deepseek-r1-671b-with-distributed-ascend-mindie }

이 튜토리얼에서는 TokenFlash 클러스터에서 **Ascend MindIE 분산 추론**을 구성하고 **DeepSeek R1 671B** 모델을 실행하는 방법을 설명합니다.

이 모델은 크기가 매우 커서 보통 여러 워커에 걸쳐 분산 추론을 실행해야 합니다.

TokenFlash는 Ascend MindIE의 분산 추론 구성과 워커 간 실행을 조율해 DeepSeek R1과 같은 대규모 모델을 배포할 때 필요한 수동 설정을 줄여 줍니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 요구 사항을 확인하세요.

- 필요한 Ascend Atlas AI 프로세서가 장착된 Linux 노드를 충분히 확보합니다. 구성 예시는 다음과 같습니다.

<div class="center-table" markdown>

| **서버(NPU)** | **노드 수** |
| ------------------------- | ------------------- |
| Atlas 800T A2(910B3 × 8) | 4 |

</div>

- 모든 노드에서 HCCP를 지원해야 하며 Huawei Collective Communication Library(HCCL)를 설치하고 Huawei Cache Coherence System(HCCS)을 활성화해야 합니다.
- 각 노드의 동일한 경로에 모델 파일을 다운로드합니다. TokenFlash에서 배포 시점에 모델을 다운로드할 수도 있지만 네트워크 속도에 따라 시간이 오래 걸릴 수 있으므로 미리 받아 두는 것이 좋습니다.

!!! note

    - 이 예시에서는 노드 4대를 사용합니다. 각 노드에는 910B3 NPU가 8개씩 장착되어 있으며 노드는 200G HCCN으로 연결되어 있습니다.
    - 이 예시의 Atlas NPU는 원본 DeepSeek R1 모델의 FP8 정밀도를 지원하지 않으므로 [Unsloth](https://huggingface.co/unsloth/DeepSeek-R1-BF16)의 BF16 버전을 사용합니다.

## 1단계. TokenFlash 서버 설치 { #step-1-install-tokenflash-server }

[설치 가이드](../installation/installation.md)에 따라 다음 명령으로 TokenFlash 서버를 시작합니다.

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    --volume /path/to/your/model:/path/to/your/model \
    tokenflash/tokenflash
```

!!! note

    - `/path/to/your/model`을 시스템에 DeepSeek R1 모델 파일이 저장된 실제 경로로 바꾸세요.

TokenFlash 서버가 시작되면 다음 명령으로 관리자의 초기 비밀번호를 확인합니다.

```bash
sudo docker exec tokenflash \
    cat /var/lib/tokenflash/initial_admin_password

```

## 2단계. TokenFlash UI 접속 { #step-2-access-tokenflash-ui }

`admin` 계정과 앞에서 확인한 비밀번호로 TokenFlash UI에 로그인합니다.

```
http://your_tokenflash_server_ip_or_hostname
```

## 3단계. TokenFlash 워커 설치 { #step-3-install-tokenflash-workers }

TokenFlash UI의 **워커 노드** 페이지에서 **노드 추가**를 클릭해 워커 추가 명령을 확인합니다.

**각 워커 노드**에서 워커 추가 명령을 실행해 TokenFlash 워커를 시작합니다.

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --privileged \
    --env "ASCEND_VISIBLE_DEVICES=$(sudo ls /dev/davinci* | head -1 | grep -o '[0-9]\+' || echo "0")" \
    --network host \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume tokenflash-data:/var/lib/tokenflash \
    --volume /path/to/your/model:/path/to/your/model \
    --runtime ascend \
    tokenflash/tokenflash \
    --server-url http://your_tokenflash_server_ip_or_hostname \
    --token your_tokenflash_cluster_token

```

!!! note

    - 예시의 경로, IP 주소 또는 호스트 이름, 클러스터 토큰을 실제 값으로 바꾸세요.
    - `/path/to/your/model`을 시스템에 DeepSeek R1 모델 파일이 저장된 실제 경로로 바꾸세요.
    - HCCN 네트워크 연결을 감지하려면 시스템에 `hccn_tool`이 올바르게 설치되고 구성되어 있어야 합니다.

모든 워커를 추가한 후 TokenFlash UI로 돌아갑니다.

**워커 노드** 페이지에서 모든 워커가 Ready 상태이며 할당할 가속기가 목록에 표시되는지 확인합니다.

## 4단계. DeepSeek R1 모델 배포 { #step-4-deploy-the-deepseek-r1-model }

1. **모델 배포** 페이지로 이동합니다.
2. **모델 배포**를 클릭합니다.
3. 모델 소스로 **로컬 경로**를 선택합니다.
4. **이름** 필드에 `DeepSeek-R1` 등 모델 이름을 입력합니다.
5. **모델 경로**에 각 워커 노드에서 DeepSeek R1 모델 파일을 저장한 디렉터리 경로를 지정합니다.
6. `Backend`가 `Ascend MindIE`로 설정되어 있는지 확인합니다.
7. **고급**을 펼치고 **백엔드 매개변수**에 다음 매개변수를 추가합니다.
   - `--data-parallel-size=4`
   - `--tensor-parallel-size=8`
   - `--moe-tensor-parallel-size=1`
   - `--moe-expert-parallel-size=32`
   - 이 데이터 병렬 구성에서는 `--npu-memory-fraction=0.95`로 NPU 메모리 사용 비율을 0.95로 설정합니다. 워크로드와 메모리 여유 공간에 맞게 조정하세요.
8. 호환성 검사를 통과하면 **저장**을 클릭해 배포합니다.

## 5단계. 배포 모니터링 { #step-5-monitor-deployment }

**모델 배포** 페이지에서 배포 상태를 확인합니다. `distributed across workers`에 마우스 포인터를 올리면 가속기와 워커 사용 현황이 표시됩니다. **로그 보기**를 클릭하면 실시간 로그에서 모델 로드 진행 상황을 확인할 수 있습니다. 모델을 불러오는 데 몇 분이 걸릴 수 있습니다.

모델이 실행되면 **워커 노드** 페이지에서 NPU 사용률을 확인합니다. 위 예시에서 Ascend MindIE에 설정한 NPU 메모리 사용 비율은 95%입니다.

## 6단계. 체험 센터에서 추론 실행 { #step-6-run-inference-via-playground }

모델이 배포되어 실행 중이면 TokenFlash 체험 센터에서 테스트할 수 있습니다.

1. **체험 센터** → **텍스트 대화** 메뉴로 이동합니다.
2. 사용 가능한 모델이 하나이면 자동으로 선택됩니다. 여러 개이면 드롭다운에서 `DeepSeek-R1`을 선택합니다.
3. 프롬프트를 입력하고 모델과 대화합니다.

**다중 모델 비교** 탭에서 여러 추론 요청을 동시에 실행해 볼 수도 있습니다.

이제 TokenFlash 클러스터에서 Ascend MindIE를 사용해 DeepSeek R1 671B 분산 추론을 실행할 수 있습니다. 실제 애플리케이션에서 모델의 성능과 기능을 확인해 보세요.

추가 지원이 필요하면 TokenFlash 지원팀에 문의하세요.
