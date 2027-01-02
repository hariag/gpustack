# v0.7 이하에서 v2로 마이그레이션 { #migrating-from-v07-and-earlier-versions-to-v2 }

!!! note

    이 문서는 v0.7 이하 버전에 적용됩니다. `rc1`에서 PostgreSQL을 사용 중이면 릴리스 소스의 `pack/UPGRADE.md`를 따르세요. 백업을 격리된 데이터베이스에 복원하고 복제본의 연결 주소를 `TOKENFLASH_DATABASE_URL`에 설정합니다. `SOURCE_NAMESPACE`에 이전 제품의 접두사를 소문자로 지정한 다음 아래 읽기 전용 명령을 실행하세요. 종료 코드가 1이고 JSON 보고서가 출력되면 일치하는 항목이 남아 있습니다. 오류가 발생하면 먼저 원인을 확인하세요.

```bash
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
```

Kubernetes에서는 볼륨 이름 `tokenflash-data-dir`, 컨테이너 경로 `/var/lib/tokenflash` 및 각 노드의 실제 호스트 마운트를 확인하세요. 이전 기본 디렉터리에서 데이터를 복사하고 모든 노드에서 검증한 후에만 마이그레이션 명령에 `--k8s-data-ready`를 추가합니다. 이 옵션은 데이터를 복사하지 않습니다. 사용자가 지정한 호스트 경로는 유지하세요.

## 마이그레이션 전 준비 { #before-migration }

### 호환성에 영향을 주는 변경 사항 { #breaking-changes }

#### 1. Ollama 모델 소스 지원 종료(v0.7.x부터) { #1-removal-of-ollama-model-source-since-v07x }

- 버전 0.7부터 TokenFlash는 `ollama`를 모델 소스로 지원하지 않습니다.
- 소스가 `ollama`인 모델, 모델 파일, 모델 인스턴스는 업그레이드 과정에서 유지되지 않습니다.
- v0.7 이전 버전에서 업그레이드하며 `ollama` 소스로 배포한 모델이 있으면 업그레이드 전에 해당 모델을 수동으로 이전해야 합니다.
  영향을 받는 모델은 다음과 같이 지원되는 소스 중 하나를 사용해 다시 배포하세요.
    - Hugging Face
    - ModelScope
    - 로컬 경로

    업그레이드를 시작하기 전에 **TokenFlash 화면**에서 모델을 다시 배포해 이전할 수 있습니다.

### 데이터 백업 { #backup-your-data }

쓰기를 중지하고 데이터베이스, 데이터 볼륨, 설정, 모델 파일을 백업합니다. 업그레이드 전에 복원을 시험하고 롤백에 필요한 기존 데이터베이스, 이미지, 볼륨을 함께 보관하세요. [설치 요구 사항](./installation/requirements.md)을 검토하고 각 호스트에 필요한 Docker와 가속기 런타임이 있는지 확인하세요.

## 마이그레이션 절차 { #migration-steps }

### 기존 데이터 디렉터리 확인 { #identify-your-legacy-data-directory }

기존 볼륨 마운트와 시작 설정을 확인하세요. [데이터 저장 위치](faq.md#where-are-tokenflashs-data-stored)도 참고하세요. `MIGRATION_COPY`에는 호스트에 만든 쓰기 가능한 테스트용 복제본의 절대 경로를 지정합니다. 필요한 서비스 계정에만 복제본 접근 권한을 부여하고 상위 디렉터리의 권한은 확대하지 마세요.

### Docker로 서버 마이그레이션 { #migrate-server-using-docker }

`TOKENFLASH_IMAGE`에 고정 태그나 다이제스트를 포함한 검증된 로컬 이미지의 전체 주소를 지정합니다. 서버와 워커는 같은 릴리스를 사용하세요.

#### 내장 데이터베이스 마이그레이션(SQLite → PostgreSQL) { #embedded-database-migration-sqlite-postgresql }

아래 절차는 쓰기를 중지한 SQLite 스냅샷에만 적용합니다. `database.db`와 해당 WAL 파일을 함께 보관하세요. 다음 명령은 격리된 환경에서 서버를 시작하고 새 PostgreSQL 대상 데이터베이스를 초기화합니다. 테스트용 복제본에 기존 PostgreSQL 데이터 디렉터리나 마이그레이션 완료 표시 파일이 없어야 합니다.

```bash
(
  set -eu
  test -s "$MIGRATION_COPY/database.db"
  for path in postgresql/data postgres/data run/state_migration_done run/migration_done; do
    test ! -e "$MIGRATION_COPY/$path" || exit 1
  done
  docker run -d --name tokenflash-migration-preview --network none --pull=never \
    --mount "type=bind,src=$MIGRATION_COPY,dst=/var/lib/tokenflash" \
    --env TOKENFLASH_DATA_MIGRATION=true \
    "$TOKENFLASH_IMAGE" --disable-worker --gateway-mode disabled \
    --disable-builtin-observability
)
```

컨테이너 로그와 복제본의 `run/state_migration_done` 파일을 확인하고 계정, 배포, 사용량 기록을 원본과 대조합니다. 다음 시작부터는 `TOKENFLASH_DATA_MIGRATION`을 제거하세요. 실패하면 원인을 파악한 후 새 복제본에서 다시 시도합니다. 재시도를 위해 기존 데이터베이스나 완료 표시 파일을 지우지 마세요.

#### 외부 데이터베이스 마이그레이션 { #external-database-migration }

백업을 별도 데이터베이스에 복원하고 `TOKENFLASH_DATABASE_URL`로 복제본의 연결 주소를 전달합니다. `TOKENFLASH_DATA_MIGRATION`은 설정하지 않습니다. 격리된 서버는 테스트 데이터베이스에만 연결할 수 있도록 합니다. 스키마 리비전과 테이블별 행 수를 확인한 후 전환 일정을 정하세요.

### Docker로 워커 마이그레이션 { #migrate-workers-using-docker }

Linux 테스트 워커 한 대부터 마이그레이션합니다. 업그레이드한 콘솔에서 대상 클러스터의 등록 명령을 생성한 다음 서버 주소, 등록 자격 증명, 마운트, 런타임을 확인하세요. 워커 데이터는 별도의 복제본을 사용합니다. 워커가 온라인 상태가 되고 테스트 모델을 불러올 수 있으면 나머지 워커를 옮깁니다.

### 기타 GPU 아키텍처 { #other-gpu-architectures }

호스트별로 [가속기 런타임 요구 사항](./installation/requirements.md#accelerator-runtime-requirements)을 확인하고 설치한 가속기와 드라이버에 맞는 장치 매핑 및 컨테이너 런타임을 사용하세요.

### 모델 인스턴스 다시 만들기 { #recreating-model-instances }

인스턴스가 계속 `Starting` 상태이면 워커 로그, 모델 경로, 이미지 가용성, 여유 메모리를 확인하세요. 원인을 해결한 후 문제가 발생한 인스턴스 하나를 다시 만들고 테스트 요청을 보내 동작을 확인한 다음 나머지 작업을 진행합니다.

### llama-box에서 마이그레이션 { #migration-from-llama-box }

v2.0.0부터 llama-box 백엔드 지원이 종료되었습니다. 기존에 이 백엔드를 사용했다면 사용자 지정 추론 백엔드로 llama.cpp를 구성하세요.

1. 추론 백엔드 화면에서 `llama.cpp` 사용자 지정 백엔드를 만듭니다. 설정 방법은 [가이드](./user-guide/inference-backend-management.md#enable-community-inference-backend)를 참고하세요.
2. 배포 화면에서 기존에 llama-box로 실행한 모델을 수정하고 백엔드를 llama.cpp로 변경합니다.
3. 저장한 뒤 모델 인스턴스를 다시 만듭니다.

!!! Note

    사용자 지정 추론 백엔드는 현재 여러 워커에 걸친 분산 추론을 지원하지 않습니다.

### 사용자 지정 백엔드 버전에서 마이그레이션 { #migration-from-custom-backend-versions }

v2.0.0 이전에 만든 사용자 지정 백엔드 버전은 Python 가상 환경에 의존합니다. v2.0.0부터는 이 방식이 지원되지 않으며 모든 추론 백엔드가 컨테이너에서 실행됩니다.

모델을 계속 사용하려면 다음 방법 중 하나로 배포를 다시 만드세요.

**방법 1. 내장 백엔드 버전 사용**

TokenFlash v2.0.0 이상에는 미리 구성된 내장 추론 백엔드 버전이 여러 개 있습니다. 모델의 요구 사항에 맞는 버전을 선택해 모델을 다시 배포하세요.

**방법 2. 내장 백엔드에 사용자 지정 버전 추가**

적합한 내장 버전이 없으면 내장 추론 백엔드에 사용자 지정 버전을 추가할 수 있습니다. 자세한 절차는 [내장 vLLM 추론 백엔드에 사용자 지정 버전 추가](user-guide/inference-backend-management.md#example-add-a-custom-version-to-the-built-in-vllm-inference-backend)를 참고하세요.
