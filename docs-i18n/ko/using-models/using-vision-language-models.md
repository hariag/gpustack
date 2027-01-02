# 비전 언어 모델 사용 { #using-vision-language-models }

**비전 언어 모델(VLM)**은 이미지와 텍스트를 함께 처리할 수 있어 이미지 설명 생성, 이미지 기반 질의응답 등 다양한 작업에 사용할 수 있습니다. 이 가이드에서는 TokenFlash에서 비전 언어 모델을 배포하고 사용하는 방법을 설명합니다.

각 모델의 배포 및 사용 절차는 비슷합니다. 주된 차이점은 배포 시 지정할 매개변수입니다. 설정 가능한 항목은 [백엔드 매개변수](../user-guide/built-in-inference-backends.md#parameters-reference_1)를 참고하세요.

이 가이드에서는 다음 모델의 배포 방법을 다룹니다.

- **Qwen3-VL**
- **Llama3.2-Vision**
- **Pixtral**
- **Phi3.5-Vision**

## 사전 준비 { #prerequisites }

시작하기 전에 다음 조건을 확인하세요.

- GPU가 하나 이상이고 총 VRAM이 30GB 이상인 Linux 시스템을 준비하세요. 이 예시에서는 Linux에서 실행되는 vLLM 백엔드를 사용합니다.
- 모델 파일을 다운로드하려면 Hugging Face에 접근할 수 있어야 하며 [Hugging Face API 키](https://huggingface.co/settings/tokens)가 필요합니다.
- Hugging Face에서 위 모델의 접근 권한을 확보하세요. [Llama3.2-Vision](https://huggingface.co/meta-llama/Llama-3.2-11B-Vision-Instruct)과 [Pixtral](https://huggingface.co/mistralai/Pixtral-12B-2409)은 접근이 제한된 모델이므로 사용 권한을 신청해야 합니다.

!!! note

    이 가이드에서는 H100(80GB) GPU 한 개를 장착한 Ubuntu 노드를 사용합니다.

## 1단계. TokenFlash 설치 { #step-1-install-tokenflash }

[설치 가이드](../installation/requirements.md)에 따라 TokenFlash를 설치합니다.

## 2단계. TokenFlash UI 로그인 { #step-2-log-in-to-tokenflash-ui }

서버가 시작되면 다음 명령으로 기본 관리자 비밀번호를 확인합니다.

```bash
docker exec tokenflash cat /var/lib/tokenflash/initial_admin_password
```

브라우저에서 `http://your_host_ip`을 열어 TokenFlash에 접속합니다. 기본 사용자 이름 `admin`과 앞에서 확인한 비밀번호로 로그인합니다.

## 3단계. vLLM으로 비전 언어 모델 배포 { #step-3-deploy-vision-language-models-with-vllm }

### Qwen3-VL 배포 { #deploy-qwen3-vl }

1. TokenFlash에서 **모델 배포** 페이지로 이동합니다.
2. **모델 배포** 버튼을 클릭한 다음 드롭다운 목록에서 `Hugging Face`를 선택합니다.
3. 검색창에 `Qwen/Qwen3-VL-4B-Instruct`을 입력해 검색합니다.
4. **저장** 버튼을 클릭합니다. GPU 리소스가 충분하면 기본 설정으로 실행할 수 있습니다.

### Llama3.2-Vision 배포 { #deploy-llama32-vision }

1. TokenFlash에서 **모델 배포** 페이지로 이동합니다.
2. **모델 배포** 버튼을 클릭한 다음 드롭다운 목록에서 `Hugging Face`를 선택합니다.
3. 검색창에 `meta-llama/Llama-3.2-11B-Vision-Instruct`을 입력해 검색합니다.
4. 설정에서 **고급** 영역을 펼친 뒤 **백엔드 매개변수** 항목까지 아래로 스크롤합니다.
5. **매개변수 추가** 버튼을 여러 번 클릭해 다음 매개변수를 추가합니다.

- `--enforce-eager`
- `--max-num-seqs=16`
- `--max-model-len=8192`

6. **저장** 버튼을 클릭합니다.

### Pixtral 배포 { #deploy-pixtral }

1. TokenFlash에서 **모델 배포** 페이지로 이동합니다.
2. **모델 배포** 버튼을 클릭한 다음 드롭다운 목록에서 `Hugging Face`를 선택합니다.
3. 검색창에 `mistralai/Pixtral-12B-2409`을 입력해 검색합니다.
4. 설정에서 **고급** 영역을 펼친 뒤 **백엔드 매개변수** 항목까지 아래로 스크롤합니다.
5. **매개변수 추가** 버튼을 여러 번 클릭해 다음 매개변수를 추가합니다.

- `--tokenizer-mode=mistral`
- `--limit-mm-per-prompt=image=4`

6. **저장** 버튼을 클릭합니다.

### Phi3.5-Vision 배포 { #deploy-phi35-vision }

1. TokenFlash에서 **모델 배포** 페이지로 이동합니다.
2. **모델 배포** 버튼을 클릭한 다음 드롭다운 목록에서 `Hugging Face`를 선택합니다.
3. 검색창에 `microsoft/Phi-3.5-vision-instruct`을 입력해 검색합니다.
4. 설정에서 **고급** 영역을 펼친 뒤 **백엔드 매개변수** 항목까지 아래로 스크롤합니다.
5. **매개변수 추가** 버튼을 클릭해 다음 매개변수를 추가합니다.

- `--trust-remote-code`

6. **저장** 버튼을 클릭합니다.

## 4단계. 비전 언어 모델 사용 { #step-4-interact-with-vision-language-models }

1. TokenFlash에서 **텍스트 대화** 페이지로 이동합니다.
2. 오른쪽 위의 드롭다운 목록에서 배포한 모델을 선택합니다.
3. 텍스트 입력란 위의 **이미지 업로드** 버튼을 클릭해 이미지를 업로드합니다.
4. 텍스트 입력란에 “이미지를 설명해 주세요.”와 같은 프롬프트를 입력합니다.
5. **제출** 버튼을 클릭해 결과를 생성합니다.
