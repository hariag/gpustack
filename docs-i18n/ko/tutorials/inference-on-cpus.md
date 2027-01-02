# CPU에서 추론 실행 { #running-inference-on-cpus }

TokenFlash는 GPU 리소스가 부족하거나 모델 크기가 할당 가능한 GPU 메모리를 초과할 때 다음 방식으로 CPU를 활용할 수 있습니다.

- **CPU와 GPU를 함께 사용** VRAM이 부족하면 대규모 모델의 일부를 CPU로 오프로드하고 나머지는 GPU로 가속합니다.
- **CPU만 사용** GPU를 사용할 수 없을 때는 CPU에서 모든 추론을 수행합니다.

!!! note

    사용자 지정 백엔드에서만 사용할 수 있습니다.

    CPU 오프로드를 활성화하면 GPU 리소스가 부족할 때 TokenFlash가 CPU 메모리를 할당합니다. CPU와 GPU를 함께 사용하거나 CPU만 사용해 추론할 수 있도록 백엔드를 설정해야 합니다.

    CPU 전용 추론은 CPU 워커에서만 사용하는 것이 좋습니다.

예를 들어 [Text Embeddings Inference](https://huggingface.co/docs/text-embeddings-inference/index)를 사용하여 CPU에서 추론할 모델을 배포하려면 다음과 같이 설정합니다.

모델 소스는 `HuggingFace`입니다.

저장소 ID는 `BAAI/bge-large-en-v1.5`입니다.

백엔드는 **직접 설정**입니다.

이미지 이름 `ghcr.io/huggingface/text-embeddings-inference:cpu-1.8`

실행 명령 `--model-id BAAI/bge-large-en-v1.5 --huggingface-hub-cache /var/lib/tokenflash/cache/huggingface --port {{port}}`

!!! note

    이 예시에서 `TEI (Text Embeddings Inference)`로 배포할 때는 `HuggingFace`를 모델 소스로 사용합니다.

    `ghcr.io/huggingface/text-embeddings-inference:cpu-1.8`은 TEI의 CPU 추론용 이미지입니다. 자세한 내용은 [TEI 지원 하드웨어](https://huggingface.co/docs/text-embeddings-inference/supported_models#supported-hardware)를 참조하세요.

    `--huggingface-hub-cache /var/lib/tokenflash/cache/huggingface` 옵션은 TEI의 Hugging Face Hub 캐시 경로를 TokenFlash가 Hugging Face에서 다운로드한 모델을 저장하는 경로로 맞춥니다. 기본 경로는 `/var/lib/tokenflash/cache/huggingface`입니다. 자세한 내용은 [TEI CLI 인수](https://huggingface.co/docs/text-embeddings-inference/cli_arguments)를 참조하세요.

    `{{port}}`는 TokenFlash가 자동으로 할당하는 포트를 나타내는 자리표시자입니다.

고급 설정에서 **CPU 오프로드 허용** 옵션을 선택합니다.

![CPU 오프로드 허용](../assets/tutorials/inference-on-cpus/allow-cpu-offloading.png)

OpenAI와 호환되지 않는 API에도 접근하려면 `Enable Generic Proxy` 옵션을 선택할 수 있습니다.

자세한 내용은 [범용 프록시 활성화](../user-guide/model-deployment-management.md#enable-generic-proxy)를 참조하세요.
