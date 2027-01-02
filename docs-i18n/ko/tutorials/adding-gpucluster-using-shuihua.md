# Shuihua로 GPU 클러스터 추가 { #adding-a-gpu-cluster-using-shuihua }

TokenFlash에서 클러스터를 만들 때 SHUIHUA FUTURE에 워커를 프로비저닝하고 해당 클러스터에 자동으로 등록할 수 있습니다.

## 사전 준비 { #preparation }

SHUIHUA FUTURE 계정과 [Shuihua 콘솔](https://hub.do.top/cn/signin)에서 생성한 API 키가 필요합니다. 키는 `amp_live_`로 시작합니다.

![Shuihua API 키](../assets/tutorials/adding-gpucluster-using-shuihua/shuihua-api-key.png)

TokenFlash 서버를 시작할 때 `--server-external-url` 매개변수를 지정합니다. Shuihua 인스턴스가 이 주소를 통해 서버에 등록하고 터널 연결을 유지하므로 인스턴스에서 접근할 수 있는 주소여야 합니다. 서버가 프록시 뒤에 있다면 프록시 주소를 지정하세요.

## Shuihua 클러스터 만들기 { #create-shuihua-cluster }

### 클라우드 인증 정보 생성 { #create-cloud-credential }

**클라우드 자격 증명** 페이지에서 `SHUIHUA FUTURE` 자격 증명을 만듭니다. **API 키**만 입력하면 됩니다.

### 클라우드 자격 증명으로 클러스터 만들기 { #create-cluster-with-cloud-credential }

클러스터 만들기 화면의 **클라우드 환경** 항목에서 `SHUIHUA FUTURE`을 선택합니다.

이름을 입력하고 방금 만든 클라우드 자격 증명을 선택한 다음 **TokenFlash 서버 URL**을 설정합니다. Shuihua에서는 리전을 선택할 필요가 없습니다.

**기본 컨테이너 레지스트리** 항목은 필수입니다. Shuihua 인스턴스에서 Docker Hub에 접근할 수 없으므로 다른 레지스트리에서 TokenFlash 워커 이미지를 가져와야 합니다. 제안된 `quay.io` 또는 `swr.cn-south-1.myhuaweicloud.com`를 선택하거나 자체 Harbor, 미러 등의 주소를 입력하세요. Docker Hub 호스트를 가리키는 주소는 허용되지 않습니다.

> 서버의 `--image-name-override` 옵션이 이 필드보다 우선합니다. 이 옵션을 지정하면 레지스트리 설정과 관계없이 이미지 이름이 그대로 사용됩니다. 따라서 인스턴스에서 접근할 수 있는 레지스트리 주소를 이미지 이름에 포함해야 합니다.

**다음**을 클릭해 클러스터에 워커 풀을 만듭니다.

### 워커 풀 만들기 { #create-worker-pool }

필요에 맞게 **이름**, **복제본 수**, **배치 크기**를 입력합니다.

![워커 풀 구성](../assets/tutorials/adding-gpucluster-using-shuihua/worker-pool-configuration.png)

**인스턴스 유형**(Shuihua의 사양 템플릿)을 선택합니다. 각 항목에 GPU 모델, 시간당 요금, 남은 수량이 표시됩니다. 재고가 소진된 템플릿도 목록에 표시되지만 선택할 수 없습니다.

![인스턴스 유형 선택](../assets/tutorials/adding-gpucluster-using-shuihua/select-instance-type.png)

이어서 **운영 체제 이미지**를 선택합니다.

이 구성에서는 NVIDIA GPU를 사용하며 이미지에 드라이버와 NVIDIA Container Toolkit이 미리 설치되어 있습니다. cloud-init은 Docker가 NVIDIA 런타임을 사용하도록 설정하고 워커를 시작합니다. 추가 설치나 재부팅이 없어 드라이버를 빌드해야 하는 환경보다 빠르게 시작됩니다.

Shuihua 연동에서는 블록 스토리지 API를 사용할 수 없어 볼륨 설정을 지원하지 않습니다. 레이블은 사용할 수 있습니다.

설정을 마치면 **저장**을 클릭합니다.

## 워커 프로비저닝 진행 상황 확인 { #waiting-for-workers-to-be-provisioned }

클러스터를 저장한 후 **워커 노드** 페이지에서 Shuihua 워커의 프로비저닝 진행 상황을 확인합니다.

프로비저닝은 다음 순서로 진행됩니다.

1. SSH 키를 생성합니다. Shuihua에서는 SSH 키 등록 API를 제공하지 않으므로 공급자에 키를 등록하는 대신 인스턴스의 cloud-init에 공개 키를 기록합니다.
2. 인스턴스를 생성합니다. 생성은 비동기 방식으로 진행되며 요청을 수락한 후 상태가 `creating`, `processing`, `active` 순으로 바뀝니다.
3. 인스턴스가 시작될 때까지 기다립니다.
4. 주소가 할당될 때까지 기다립니다.
5. 워커가 `Initialized` 상태로 전환됩니다. 워커 컨테이너가 시작되고 서버에 연결될 때까지 기다립니다.

워커가 `Ready` 상태가 되면 모델을 배포할 수 있습니다.

## SSH로 워커에 연결 { #connecting-to-a-worker-over-ssh }

Shuihua에서는 여러 인스턴스가 공인 IP 주소 하나를 공유합니다. 포트 22과 80만 인스턴스별 외부 포트에 매핑됩니다. 워커에 표시되는 IP는 인스턴스의 사설 주소이므로 식별용으로만 사용하며 외부에서 직접 연결할 수 없습니다.

워커의 작업 메뉴에서 **SSH 접속 정보 보기**를 선택합니다. 실제 접속에 사용할 `Host`, `Port`, **접속 명령**을 확인하고 **개인 키**를 다운로드할 수 있습니다. 저장되는 파일 이름은 `worker-<id>-private_key.pem`입니다.

워커 서비스 포트는 외부 포트에 매핑되지 않으므로 게이트웨이가 워커에 직접 연결할 수 없습니다. Shuihua 클러스터는 기본적으로 `tunnel` 프록시 모드에서 서버의 WebSocket 터널을 통해 추론 요청을 처리합니다. 인스턴스에 직접 연결할 수 있는 네트워크가 아니라면 이 설정을 유지하세요.

## Shuihua 워커 수를 안전하게 줄이기 { #safely-scale-down-shuihua-workers }

더 이상 필요하지 않은 워커의 인스턴스를 종료하려면 다음 절차를 따릅니다.

- 워커 풀의 복제본 수를 **남겨 둘 워커 수**로 설정합니다. 예를 들어 5대에서 3대로 줄이려면 3을 입력합니다. 이 단계에서 워커가 자동으로 삭제되지는 않습니다.
- 삭제할 워커에 배포된 모델 인스턴스가 없는지 확인합니다.
- 대상 워커를 삭제하면 해당 인스턴스도 종료됩니다.

## 문제 해결 { #troubleshooting }

**워커가 `Initialized` 상태에 머물고 `Ready` 상태로 전환되지 않는 경우** 인스턴스는 시작됐지만 워커 컨테이너는 시작되지 않은 상태입니다. 주로 이미지 다운로드 실패가 원인입니다. SSH로 연결해 다음 항목을 확인하세요.

```bash
sudo cloud-init status --long
sudo grep -iE "pull|denied|manifest" /var/log/cloud-init-output.log
docker ps -a
```

**워커가 `Ready` 상태인데 GPU가 표시되지 않는 경우** Docker가 NVIDIA 런타임을 사용하고 있는지 확인합니다.

```bash
nvidia-smi
which nvidia-ctk
docker info | grep -i runtime
```

**워커 프로비저닝에 실패하고 같은 워커에서 다시 시도할 수 없는 경우** 해당 워커를 삭제하고 워커 풀에서 대체 워커를 생성하도록 합니다. 생성 요청에는 워커 레코드를 기반으로 한 중복 요청 방지 키가 포함되므로 새 인스턴스를 만들려면 새 워커가 필요합니다.
