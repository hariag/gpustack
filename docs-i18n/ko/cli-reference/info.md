---
hide:
  - toc
---

# tokenflash info { #tokenflash-info }

진단할 컴퓨터 또는 컨테이너에서 이 명령을 실행합니다. TokenFlash 빌드, Python 버전, 운영 체제, CPU 수, 메모리 및 인식된 가속기 정보가 포함된 JSON 보고서를 출력합니다.

```bash
tokenflash info
```

`accelerators` 목록이 비어 있으면 프로세스가 감지한 장치가 없다는 뜻입니다. 감지 도중 예외가 발생하면 `accelerator_detection_error`에 예외 유형이 표시됩니다. 이슈에 첨부하기 전에 보고서 내용을 검토하세요.
