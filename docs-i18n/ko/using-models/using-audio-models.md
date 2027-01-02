# 음성 모델 사용 { #using-audio-models }

TokenFlash는 음성 인식(STT)과 음성 합성(TTS) 모델을 모두 지원합니다. 음성 인식 모델은 여러 언어로 된 음성을 텍스트로 변환하고, 음성 합성 모델은 텍스트를 자연스럽고 풍부한 음성으로 변환합니다.

이 가이드에서는 TokenFlash에서 음성 인식 및 음성 합성 모델을 배포하고 사용하는 방법을 설명합니다.

## 사전 준비 { #prerequisites }

시작하기 전에 다음 조건을 확인하세요.

- TokenFlash가 설치되어 실행 중이어야 합니다. 아직 설치하지 않았다면 [빠른 시작 가이드](../quickstart.md)를 참고하세요.
- 모델 파일을 다운로드하려면 Hugging Face 또는 ModelScope에 접근할 수 있어야 합니다.

## 음성 인식 모델 실행 { #running-speech-to-text-model }

### 1단계. 음성 인식 모델 배포 { #step-1-deploy-speech-to-text-model }

모델 카탈로그에서 다음 절차에 따라 모델을 배포합니다.

1. TokenFlash에서 **모델 카탈로그** 페이지로 이동합니다.
2. 카테고리 필터에서 `Speech-to-Text`를 선택한 다음 `Whisper-Large-V3-Turbo` 모델을 선택합니다.
3. 기본 설정을 그대로 두고 **저장** 버튼을 클릭해 모델을 배포합니다.

**모델 배포** 페이지에서 배포 상태를 확인할 수 있습니다. 배포가 완료되면 해당 행에서 더 보기(…) 아이콘을 클릭하고 **체험 센터에서 열기**를 선택해 체험 센터에서 모델을 사용합니다.

### 2단계. 음성 인식 모델 사용 { #step-2-interact-with-speech-to-text-model }

체험 센터의 **음성을 텍스트로** 탭에서 다음 단계를 따릅니다.

1. **업로드** 버튼을 클릭해 오디오 파일을 업로드하거나 `Microphone` 버튼을 클릭해 음성을 녹음합니다.
2. **텍스트 생성** 버튼을 클릭해 음성을 텍스트로 변환합니다.

### 3단계. API로 스트리밍 출력 받기 { #step-3-streaming-output-via-api }

API로 음성 인식 결과를 스트리밍 방식으로 받을 수도 있습니다. 다음은 curl을 사용하는 예시입니다.

```bash
# Replace ${SERVER_URL} with your TokenFlash server URL and ${YOUR_TOKENFLASH_API_KEY} with your API key.
curl ${SERVER_URL}/v1/audio/transcriptions \
  -H "Content-Type: multipart/form-data" \
  -H "Authorization: Bearer ${YOUR_TOKENFLASH_API_KEY}" \
  -F model="whisper-large-v3-turbo" \
  -F file="@/path/to/audio-file;type=audio/mpeg" \
  -F language="en" \
  -F stream="true"
```

변환된 텍스트가 준비되는 대로 순차적으로 반환됩니다.

!!! note

    음성 인식 결과 스트리밍은 모델을 `vLLM` 백엔드에 배포한 경우에만 사용할 수 있습니다. `VoxBox` 백엔드는 스트리밍을 지원하지 않습니다.

## 음성 합성 모델 실행 { #running-text-to-speech-model }

### 1단계. 음성 합성 모델 배포 { #step-1-deploy-text-to-speech-model }

모델 카탈로그에서 다음 절차에 따라 모델을 배포합니다.

1. TokenFlash에서 **모델 카탈로그** 페이지로 이동합니다.
2. 카테고리 필터에서 `Text-to-Speech`를 선택한 다음 `Qwen3-TTS-12Hz-1.7B-CustomVoice` 모델을 선택합니다.
3. 기본 설정을 그대로 두고 **저장** 버튼을 클릭해 모델을 배포합니다.

**모델 배포** 페이지에서 배포 상태를 확인할 수 있습니다. 배포가 완료되면 해당 행에서 더 보기(…) 아이콘을 클릭하고 **체험 센터에서 열기**를 선택해 체험 센터에서 모델을 사용합니다.

### 2단계. 음성 합성 모델 사용 { #step-2-interact-with-text-to-speech-model }

체험 센터의 **텍스트를 음성으로** 탭에서 다음 단계를 따릅니다.

1. **목소리** 드롭다운 목록에서 원하는 목소리를 선택합니다.
2. 필요한 경우 **지시 사항**에 원하는 말투와 발화 스타일을 입력합니다.
3. 음성으로 변환할 텍스트를 입력합니다.
4. **제출** 버튼을 클릭해 음성을 생성합니다.

### 3단계. API로 스트리밍 출력 받기 { #step-3-streaming-output-via-api_1 }

API로 합성 음성을 스트리밍 방식으로 받을 수도 있습니다. 다음은 curl을 사용하는 예시입니다.

```bash
# Replace ${SERVER_URL} with your TokenFlash server URL and ${YOUR_TOKENFLASH_API_KEY} with your API key.
curl ${SERVER_URL}/v1/audio/speech \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer ${YOUR_TOKENFLASH_API_KEY}" \
  -d '{
    "model": "qwen3-tts-12hz-1.7b-customvoice",
    "voice": "Vivian",
    "task_type": "CustomVoice",
    "language": "Auto",
    "input": "Good one. Okay, fine, I'm just gonna leave this sock monkey here. Goodbye.",
    "stream": true,
    "response_format": "pcm"
  }' --no-buffer | play -t raw -r 24000 -e signed -b 16 -c 1 -
```

오디오 스트림을 받아 `play` 명령으로 바로 재생합니다. 오디오는 24kHz 샘플링 레이트, 부호 있는 16비트, 모노 채널의 PCM 형식입니다.

!!! note

    합성 음성 스트리밍은 모델을 `vLLM` 백엔드에 배포한 경우에만 사용할 수 있습니다. `VoxBox` 백엔드는 스트리밍을 지원하지 않습니다.

## Qwen3-TTS를 사용한 음성 복제 { #voice-cloning-using-qwen3-tts }

TokenFlash는 음성 합성 모델을 이용한 음성 복제도 지원합니다. 다음 절차에 따라 사용하세요.

### 1단계. 음성 복제 모델 배포 { #step-1-deploy-voice-cloning-model }

1. TokenFlash에서 **모델 카탈로그** 페이지로 이동합니다.
2. 카테고리 필터에서 `Text-to-Speech`를 선택한 다음 `Qwen3-TTS-12Hz-1.7B-Base` 모델을 선택합니다.
3. 기본 설정을 그대로 두고 **저장** 버튼을 클릭해 모델을 배포합니다.

### 2단계. 체험 센터에서 음성 복제 사용 { #step-2-use-voice-cloning-in-playground }

배포가 완료되면 해당 행에서 더 보기(…) 아이콘을 클릭하고 **체험 센터에서 열기**를 선택합니다. 체험 센터에서 다음 단계를 따르세요.

1. **참조 오디오**에 오디오 파일을 업로드하거나 URL을 입력해 복제할 목소리의 참조 음성을 제공합니다. 예를 들어 `https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/APS-en_33.wav`을 입력할 수 있습니다.
2. **화자 임베딩만 사용(인컨텍스트 학습 사용 안 함)** 옵션을 선택합니다.
3. 합성할 텍스트를 입력합니다. 예를 들어 `Good one. Okay, fine, I'm just gonna leave this sock monkey here. Goodbye.`를 입력합니다.
4. **제출** 버튼을 클릭해 복제한 목소리로 음성을 생성합니다.
