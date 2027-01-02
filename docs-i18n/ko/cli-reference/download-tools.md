---
hide:
  - toc
---

# tokenflash download-tools

대상 플랫폼에 맞는 `gguf-parser`와 `fastfetch`를 준비합니다. 기본적으로 패키지에 포함된 바이너리를 사용합니다. 내보낸 아카이브는 지정한 운영 체제와 아키텍처에서만 사용할 수 있습니다. `--load-archive`는 `--save-archive` 또는 `--tools-download-base-url`과 함께 사용할 수 없습니다.

```bash
tokenflash download-tools [OPTIONS]
```

## 설정 { #configurations }

| <div style="width:180px">옵션</div> | <div style="width:100px">기본값</div> | 설명 |
| ----------------------------------- | -------------------------------------- | ----------------------------------------------------------------------------- |
| `--tools-download-base-url` 값 | (비어 있음) | 도구 미러의 기본 URL입니다. 생략하면 패키지에 포함된 도구를 사용합니다. |
| `--save-archive` 값 | (비어 있음) | 선택한 도구를 압축된 tar 아카이브로 내보냅니다. |
| `--load-archive` 값 | (비어 있음) | 이 명령으로 만든 아카이브에서 도구를 설치합니다. |
| `--system` 값 | 기본값은 현재 운영 체제입니다. | 도구를 사용할 운영 체제입니다. `linux`, `windows`, `darwin` 중 하나를 선택합니다. |
| `--arch` 값 | 기본값은 현재 아키텍처입니다. | 도구를 사용할 아키텍처입니다. `amd64` 또는 `arm64`를 선택합니다. |
