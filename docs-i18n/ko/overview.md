---
template: overview.html
---

# 개요 { #overview }

TokenFlash는 AI 모델을 서비스하고 GPU 인스턴스를 프로비저닝하는 오픈 소스 GPU 클러스터 관리 플랫폼입니다. vLLM, SGLang, TensorRT-LLM 또는 자체 추론 엔진을 구성하고 조율하며, 필요할 때 SSH로 접속할 수 있는 GPU 인스턴스를 시작할 수 있습니다.

<div class="grid cards" markdown>

-   :material-server-network:{ .lg .middle .icon-blue } __여러 GPU 클러스터 관리__

    ---

    온프레미스 서버와 Kubernetes, 클라우드에 분산된 GPU 클러스터를 관리합니다. 모델 배포와 GPU 인스턴스에 GPU 분할을 적용하고 VRAM과 연산 자원 할당량을 조정할 수 있습니다.

-   :material-engine-outline:{ .lg .middle .icon-green } __교체 가능한 추론 엔진__

    ---

    vLLM, SGLang, TensorRT-LLM 등 고성능 추론 엔진을 자동으로 구성합니다. 필요에 따라 사용자 지정 추론 엔진도 추가할 수 있습니다.

-   :material-speedometer:{ .lg .middle .icon-red } __추론 성능에 최적화된 구성__

    ---

    지연 시간을 줄이거나 처리량을 높이도록 미리 조정된 모드를 제공합니다. 프리필과 디코딩 분리, 플랫폼에서 관리하는 공유 KV 캐시, 투기적 디코딩을 지원합니다.

-   :material-chart-line:{ .lg .middle .icon-green } __기본 제공 벤치마크__

    ---

    Auto Tune은 동시 요청 수나 초당 요청 수를 자동으로 조정해 최대 처리량 또는 서비스 수준 목표(SLO)를 충족하는 최대 동시 요청 수를 찾습니다.

-   :material-server-outline:{ .lg .middle .icon-blue } __GPU 인스턴스__

    ---

    개발, 미세 조정, 대화형 작업을 위해 SSH로 접속할 수 있는 GPU 인스턴스를 필요할 때 시작합니다.

-   :material-shield-check-outline:{ .lg .middle .icon-purple } __기업 환경을 위한 운영 기능__

    ---

    자동 장애 복구, 부하 분산, 모니터링, 인증 및 접근 제어를 지원합니다.

</div>

## 아키텍처 { #architecture }

개발 팀, IT 조직, 서비스 제공업체는 TokenFlash를 사용해 대규모 모델 서비스(MaaS)를 제공할 수 있습니다. 대규모 언어 모델과 음성, 이미지, 동영상 모델을 위한 업계 표준 API를 지원합니다. 사용자 인증 및 접근 제어, GPU 성능과 사용률의 실시간 모니터링, 토큰 사용량과 API 요청 빈도의 상세 측정 기능을 제공합니다.

아래 그림은 TokenFlash 서버 한 대로 온프레미스와 클라우드의 여러 GPU 클러스터를 관리하는 구성을 보여 줍니다. TokenFlash 스케줄러는 자원 활용도를 높이도록 GPU를 할당하고 적합한 추론 엔진을 선택합니다. 관리자는 통합된 Grafana 및 Prometheus 대시보드에서 시스템 상태와 지표를 확인할 수 있습니다.

![TokenFlash v2 아키텍처](assets/platform-overview.svg)

## 클러스터 현황 한눈에 보기 { #cluster-visibility-at-a-glance }

[TokenFlash Enterprise](https://www.fanttec.com/)의 GPU 클러스터 토폴로지 화면에서는 모든 워커, GPU 및 모델 배포 현황을 한눈에 볼 수 있습니다. 사용률과 자원 할당 내역, 정상 작동 여부도 실시간으로 확인할 수 있습니다.

## 추론 성능 최적화 { #optimized-inference-performance }

TokenFlash는 엔진을 자동으로 선택하고 매개변수를 최적화해 초기 설정만으로도 높은 추론 성능을 냅니다. 아래 그림은 vLLM 기본 설정과 비교한 처리량 개선 효과를 보여 줍니다.

![DeepSeek-V3.2 · 8 × NVIDIA H200](assets/performance-lab/deepseek-v3.2-h200.svg)

자세한 벤치마크 방법과 결과는 [추론 성능 연구실](performance-lab/overview.md)에서 확인하세요.

TokenFlash의 기본 제공 벤치마크로 배포한 모델이 감당할 수 있는 부하를 확인하세요. **Auto Tune**은 부하를 조정하면서 최대 처리량이나 서비스 수준 목표(SLO)를 충족하는 최대 동시 요청 수를 찾습니다. 처리량 및 지연 시간 차트는 용량 계획에 활용할 수 있습니다.

![TokenFlash 벤치마크](assets/benchmark.png)

## 지원하는 가속기 { #supported-accelerators }

TokenFlash는 AI 추론에 다양한 가속기를 지원합니다.

<div class="logo-tile-grid">
    <div class="logo-tile" data-tooltip="NVIDIA GPU">
        <img src="../assets/logos/nvidia.png" alt="NVIDIA" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="AMD GPU">
        <img src="../assets/logos/amd.png" alt="AMD" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="Ascend NPU">
        <img src="../assets/logos/ascend.png" alt="Ascend" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="Hygon DCU">
        <img src="../assets/logos/hygon.png" alt="Hygon" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="T-Head PPU">
        <img src="../assets/logos/thead.png" alt="T-Head" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="MetaX GPU">
        <img src="../assets/logos/metax.png" alt="MetaX" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="MThreads GPU">
        <img src="../assets/logos/mthreads.png" alt="MThreads" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="Iluvatar GPU">
        <img src="../assets/logos/iluvatar.png" alt="Iluvatar" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="Cambricon MLU">
        <img src="../assets/logos/cambricon.png" alt="Cambricon" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="Intel GPU">
        <img src="../assets/logos/intel.png" alt="Intel" class="off-glb">
    </div>
    <div class="logo-tile" data-tooltip="Denglin GPU">
        <img src="../assets/logos/denglin.png" alt="Denglin" class="off-glb">
    </div>
</div>

자세한 요구 사항과 설정 방법은 [설치 요구 사항](installation/requirements.md)을 참조하세요.
