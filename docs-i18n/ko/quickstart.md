# 빠른 시작 { #quickstart }

이 가이드는 자체 GPU 서버에서 TokenFlash를 실행하는 방법을 설명합니다. [클라우드 GPU](./tutorials/adding-gpucluster-using-digitalocean.md)를 사용하거나 [기존 Kubernetes 클러스터](./tutorials/adding-gpucluster-using-kubernetes.md)와 연동하려면 해당 튜토리얼을 참조하세요.

!!! info "사전 준비"

    1. NVIDIA GPU가 하나 이상 장착된 노드가 필요합니다. 다른 GPU를 사용한다면 TokenFlash에서 워커를 추가할 때 표시되는 안내나 [설치 문서](./installation/requirements.md)를 확인하세요.
    2. 워커 노드에 NVIDIA 드라이버와 [Docker](https://docs.docker.com/engine/install/), [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html)이 설치되어 있는지 확인하세요.
    3. **(선택 사항)** TokenFlash 서버를 실행할 CPU 노드를 준비합니다. TokenFlash 서버는 GPU가 필요하지 않아 CPU만 있는 시스템에서도 실행됩니다. [Docker](https://docs.docker.com/engine/install/)를 설치해야 하며 Windows와 macOS에서는 Docker Desktop도 지원합니다. 전용 CPU 노드가 없다면 GPU 워커와 같은 시스템에 서버를 설치할 수 있습니다.
    4. TokenFlash 워커 노드는 Linux만 지원합니다. Windows에서는 Docker Desktop 사용을 피하고 WSL2 사용을 권장합니다. macOS에서는 워커 노드를 실행할 수 없습니다.

## TokenFlash 설치 { #install-tokenflash }

다음 명령을 실행하면 [Docker](https://docs.docker.com/engine/install/)로 TokenFlash 서버를 설치하고 시작할 수 있습니다.

소스에서 설치하는 경우 직접 빌드했거나 레지스트리에서 검증한 버전 태그가 있는 서버 및 워커 이미지를 사용하세요. 예제를 실행하기 전에 각 호스트에서 `TOKENFLASH_IMAGE`에 태그를 포함한 전체 이미지 경로를 설정하세요.

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "$TOKENFLASH_IMAGE"
```

TokenFlash 시작 로그를 확인합니다.

```bash
sudo docker logs -f tokenflash
```

TokenFlash가 시작되면 다음 명령으로 기본 관리자 비밀번호를 확인합니다.

```bash
sudo docker exec tokenflash cat /var/lib/tokenflash/initial_admin_password
```

브라우저에서 `http://your_host_ip`을 열어 TokenFlash에 접속합니다. 기본 사용자 이름 `admin`과 앞에서 확인한 비밀번호로 로그인합니다.

## GPU 클러스터 설정 { #set-up-a-gpu-cluster }

1. TokenFlash에서 **클러스터** 페이지로 이동합니다.

2. **클러스터 추가** 버튼을 클릭합니다.

3. 클러스터 제공업체로 `Docker`을 선택합니다.

4. 새 클러스터의 **이름** 및 **설명** 필드를 입력하고 **저장** 버튼을 클릭합니다.

5. **노드 추가**의 안내에 따릅니다. **시작 명령**에 표시되는 Docker 명령에는 워커 등록에 필요한 클러스터 등록 토큰이 포함되어 있습니다. 아래 예제에서는 실제 토큰 대신 `your_cluster_registration_token`을 사용합니다.

```bash
sudo docker run -d --name tokenflash-worker \
      --restart=unless-stopped \
      --privileged \
      --network=host \
      --volume /var/run/docker.sock:/var/run/docker.sock \
      --volume tokenflash-data:/var/lib/tokenflash \
      --runtime nvidia \
      "$TOKENFLASH_IMAGE" \
      --server-url http://your_tokenflash_server_url \
      --token your_cluster_registration_token \
      --advertise-address 192.168.1.2
```

6. 워커 노드에서 이 명령을 실행해 TokenFlash 서버에 연결합니다.

7. 연결에 성공하면 TokenFlash의 **워커 노드** 페이지에 워커 노드가 표시됩니다.

## 모델 배포 { #deploy-a-model }

1. TokenFlash에서 **모델 카탈로그** 페이지로 이동합니다.

2. 사용 가능한 모델 목록에서 `Qwen3.5-0.8B` 모델을 선택합니다.

3. 배포 호환성 검사를 통과하면 **저장** 버튼을 클릭해 모델을 배포합니다.

![카탈로그에서 Qwen3 배포](assets/quick-start/quick-start-qwen3.png)

4. TokenFlash가 모델 파일을 다운로드하고 모델 배포를 시작합니다. 배포 상태가 `Running`으로 표시되면 배포가 완료된 것입니다.

!!! note

    TokenFlash는 컨테이너에서 모델을 실행합니다. 처음 배포할 때는 모델 파일과 컨테이너 이미지를 다운로드하는 데 시간이 걸릴 수 있습니다. 화면에서 **로그 보기**를 클릭하면 배포 진행 상황을 확인할 수 있습니다.

5. 탐색 메뉴에서 `Playground - Chat`을 클릭합니다. `qwen3.5-0.8b` 모델이 오른쪽 위의 **모델** 드롭다운에서 선택되어 있는지 확인합니다. 이제 체험 센터에서 모델과 대화할 수 있습니다.

![빠른 대화](assets/quick-start/quick-chat.png)

## API로 모델 사용 { #use-the-model-via-api }

1. **접근 제어** > **API 키** 페이지로 이동한 다음 **API 키 추가** 버튼을 클릭합니다.

2. **이름**을 입력하고 **저장** 버튼을 클릭합니다.

3. 생성된 API 키를 복사해 안전한 곳에 보관하세요. 키는 생성할 때 한 번만 표시됩니다.

4. 이제 API 키를 사용해 TokenFlash에서 제공하는 OpenAI 호환 API 엔드포인트에 접근할 수 있습니다. 다음은 curl 사용 예시입니다.

`your_api_key`와 `your_tokenflash_server_url`을 실제 API 키와 서버 URL로 바꾸세요.

```bash
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3.5-0.8b",
    "messages": [
      {
        "role": "system",
        "content": "You are a helpful assistant."
      },
      {
        "role": "user",
        "content": "Tell me a joke."
      }
    ],
    "stream": true
  }'
```

## 리소스 정리 { #cleanup }

배포한 모델을 더 이상 사용하지 않으면 TokenFlash의 **모델 배포** 페이지에서 모델을 삭제해 리소스를 반환할 수 있습니다.
