# DigitalOcean으로 GPU 클러스터 추가 { #adding-a-gpu-cluster-using-digitalocean }

TokenFlash에서 클러스터를 만들 때 DigitalOcean에 워커를 프로비저닝하고 해당 클러스터에 자동으로 등록할 수 있습니다.

## 사전 준비 { #preparation }

DigitalOcean에 가입하고 API 페이지에서 개인용 액세스 토큰을 생성합니다.

> 전용 토큰을 만들고 사용할 API에 필요한 권한만 부여하세요. 워커를 삭제하려면 연결된 리소스를 삭제할 권한도 필요합니다. 자동 프로비저닝을 사용하기 전에 [DigitalOcean API 문서](https://docs.digitalocean.com/products/droplets/reference/api/droplets/)를 확인하세요.

TokenFlash 서버를 시작할 때 `--server-external-url` 매개변수를 지정합니다. 이 값은 Droplet을 만든 후 워커를 시작할 때 `--server-url`로 사용됩니다. 서버가 프록시 뒤에 있다면 공용 네트워크의 Droplet에서 TokenFlash 서버 API에 접근할 수 있도록 프록시 주소를 지정하세요.

## DigitalOcean 클러스터 만들기 { #create-digitalocean-cluster }

[DigitalOcean 클러스터 만들기](../user-guide/cluster-management.md#creating-digitalocean-cluster)의 절차를 참조하세요.

### 클라우드 인증 정보 생성 { #create-cloud-credential }

**클라우드 자격 증명** 페이지에서 DigitalOcean 클라우드 자격 증명을 만듭니다.

### 클라우드 자격 증명으로 클러스터 만들기 { #create-cluster-with-cloud-credential }

클러스터 만들기 화면의 **클라우드 환경** 항목에서 `DigitalOcean`을 선택합니다.

![클라우드 공급자 선택](../assets/tutorials/adding-gpucluster-using-digitalocean/select-cloud-provider.png)

이름을 입력하고 방금 만든 클라우드 자격 증명을 선택한 다음 GPU Droplet을 지원하는 리전을 선택합니다.

![리전 선택](../assets/tutorials/adding-gpucluster-using-digitalocean/select-region.png)

**다음**을 클릭해 클러스터에 워커 풀을 만듭니다.

### 워커 풀 만들기 { #create-worker-pool }

필요에 맞게 **이름**, **복제본 수**, **배치 크기**를 입력합니다. 그런 다음 워커 풀의 **인스턴스 유형**(DigitalOcean의 Droplet 크기에 해당)을 선택합니다.

![인스턴스 유형 선택](../assets/tutorials/adding-gpucluster-using-digitalocean/select-instance-type.png)

이어서 **운영 체제 이미지**를 선택합니다.

![OS 이미지 선택](../assets/tutorials/adding-gpucluster-using-digitalocean/select-os-image.png)

현재 이 구성에서는 NVIDIA GPU Droplet과 Debian 계열 운영 체제만 지원합니다.

- Ubuntu 22.04 기반의 NVIDIA AI/ML Ready 이미지(**권장**)에는 드라이버, CUDA, NVIDIA Container Toolkit이 미리 설치되어 있어 패키지를 추가로 설치할 필요가 없습니다.
- Debian에서는 cloud-init으로 `nvidia-open` 드라이버, CUDA 12.8, nvidia-container-toolkit 1.17.8-1을 설치합니다.
- Ubuntu에서는 cloud-init으로 `nvidia-driver-570` 드라이버, CUDA 12.8, nvidia-container-toolkit 1.17.8-1을 설치합니다.

워커 풀에서 워커에 적용할 레이블과 볼륨을 설정할 수 있습니다. Droplet에 생성해 연결한 볼륨은 워커 컨테이너에 자동으로 마운트되지 않습니다. 필요한 경우 `/opt/tokenflash-run-worker.sh` 스크립트에 마운트 설정을 추가하세요.

설정을 마치면 **저장**을 클릭합니다.

## 워커 프로비저닝 진행 상황 확인 { #waiting-for-workers-to-be-provisioned }

클러스터를 저장한 후 **워커 노드** 페이지에서 DigitalOcean 워커의 프로비저닝 진행 상황을 확인합니다.

프로비저닝은 다음 순서로 진행됩니다.

1. SSH 키를 생성합니다.
2. 해당 SSH 키를 사용해 Droplet을 만듭니다.
3. Droplet이 시작될 때까지 기다립니다.
4. 공인 IP 주소가 할당될 때까지 기다립니다.
5. 볼륨을 만들어 Droplet에 연결합니다.
6. 워커가 `Initialized` 상태로 전환됩니다. 워커 컨테이너가 시작되고 서버에 연결될 때까지 기다립니다.

워커가 `Ready` 상태가 되면 모델을 배포할 수 있습니다.

## DigitalOcean 워커 수를 안전하게 줄이기 { #safely-scale-down-digitalocean-workers }

!!! warning

    관리 대상 워커를 삭제하면 해당 Droplet과 연결된 리소스의 영구 삭제가 요청됩니다. 먼저 DigitalOcean에서 연결된 볼륨, 스냅샷, 예약 IP를 확인하고 필요한 데이터를 삭제 대상이 아닌 위치로 옮기거나 백업하세요. 작업 후 DigitalOcean에서 삭제 결과를 확인하세요.

더 이상 필요하지 않은 워커의 Droplet을 삭제하려면 다음 절차를 따릅니다.

- 워커 풀의 복제본 수를 **남겨 둘 워커 수**로 설정합니다. 예를 들어 5대에서 3대로 줄이려면 3을 입력합니다. 이 단계에서 워커가 자동으로 삭제되지는 않습니다.
- 삭제할 워커에 배포된 모델 인스턴스가 없는지 확인합니다.
- 대상 워커를 삭제하면 연결된 Droplet도 삭제됩니다.
