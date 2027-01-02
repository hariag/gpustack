# Docker로 업그레이드 { #upgrade-via-docker }

Docker로 설치한 TokenFlash는 새 이미지를 가져와 컨테이너를 다시 생성하는 방식으로 업그레이드할 수 있습니다.

다음 절차는 TokenFlash v2.0 이상에만 적용됩니다.

v0.7 이전 버전은 [마이그레이션 가이드](../migration.md)를 참고하세요.

!!! note

    1. 먼저 TokenFlash 서버를 업그레이드한 다음 워커를 업그레이드합니다.

    2. 개발 버전(main) 또는 릴리스 후보(RC) 버전은 호환성이 깨질 수 있으므로 해당 버전으로 또는 해당 버전에서 **직접 업그레이드하지 마세요**. 테스트하려면 별도 환경에 새로 설치하세요.

!!! warning

    **먼저 백업하세요.** 업그레이드하기 전에 데이터베이스를 백업하는 것이 좋습니다.

    기본 설치에 포함된 PostgreSQL을 사용한다면 TokenFlash 서버를 중지하고 컨테이너 내부의 다음 경로에 해당하는 PostgreSQL 데이터 디렉터리를 백업합니다.

    ```
    /var/lib/tokenflash/postgresql/data
    ```

    외부 데이터베이스를 사용한다면 해당 공급자의 백업 절차를 따릅니다.

`TOKENFLASH_IMAGE`에 직접 빌드하거나 검증한 이미지의 전체 참조를 지정합니다. 고정된 태그 또는 다이제스트를 포함하세요. 로컬에 이미지가 있는지 먼저 확인하고 없을 때만 가져옵니다. 서버와 워커에는 같은 버전을 사용합니다.

!!! note

    데이터베이스와 별도로 배포 설정 및 `TOKENFLASH_SYSTEM_SETTINGS_KEY`를 백업합니다. Docker에서 키를 생성했다면 데이터 볼륨의 `<data_dir>/system_settings_key` 파일을 보존합니다.

    순차 업그레이드 중에는 설정 기능을 지원하는 모든 서버에 [`TOKENFLASH_SYSTEM_SETTINGS_READ_ONLY=true`](../environment-variables.md#authentication-security)를 적용합니다. 복제본마다 같은 키와 배포 옵션을 유지합니다. 배포 옵션이 활성 상태인 설정 그룹의 값을 덮어쓰는 경우 새 복제본은 준비 상태에 도달하기 전에 중단됩니다. 충돌하는 옵션을 되돌리고 다시 시도하세요. 모든 서버를 업그레이드한 후 웹 콘솔을 업데이트하고 읽기 전용 모드를 해제합니다.

    Loki 쿼리 URL만 지원하는 버전으로 롤백하려면 쓰기가 허용된 상태에서 현재 웹 콘솔의 쿼리 인증 정보를 먼저 지웁니다. 설정 기능이 없는 버전으로 롤백하려면 배포 설정에서 필요한 연동을 복원합니다.

## 서버 업그레이드 { #upgrade-the-server }

내장 게이트웨이 및 Tempo를 사용하는 경우 서버는 워커의 추적 데이터 업로드를 위해 루프백 인터페이스의 TCP `30082` 포트를 사용합니다. 이미 다른 프로세스가 이 포트를 사용하면 워커 인증 정보를 보호하기 위해 서버가 시작되지 않습니다. 이 경우 `TOKENFLASH_TRACE_INGEST_PORT`에 빈 포트를 지정하거나 `TOKENFLASH_DISABLE_TRACING=true`로 관리형 추적을 비활성화합니다. 수신 포트는 외부에 공개하지 마세요.

백업, 마운트 및 시작 옵션을 확인한 다음 대상 컨테이너를 중지합니다. 저장한 설정과 데이터 볼륨을 유지하고 `--stop-timeout 60`을 지정해 서버를 다시 생성합니다. 아래 명령은 실행 중인 서버를 중지하지 않고 이미지를 확인합니다.

```bash
docker image inspect "${TOKENFLASH_IMAGE:?}" --format "{{.Id}}" || docker pull "${TOKENFLASH_IMAGE:?}"
```

`--stop-timeout 60` 없이 생성한 기존 컨테이너에는 60초 종료 제한 시간이 자동으로 적용되지 않습니다. 중지할 때는 `docker stop -t 60`을 사용하고 다시 생성할 때는 `--stop-timeout 60`을 지정합니다.

## 워커 업그레이드 { #upgrade-the-workers }

새 버전의 서버가 정상적으로 실행되면 각 클러스터의 워커를 업그레이드합니다. Docker, Kubernetes 및 클라우드 클러스터별 절차는 [클러스터 배포 업그레이드](cluster.md)를 참고하세요.

이전 버전의 SGLang 배포에서 DP Attention을 사용했다면 일부 포트가 예약되지 않았을 수 있습니다. 관련 워커를 모두 업그레이드한 후 해당 배포에서 **모델 재시작**을 선택하거나 모델을 다시 배포해 필요한 포트를 모두 예약한 인스턴스를 새로 만드세요. 엔진 프로세스나 워커만 재시작하면 기존 인스턴스의 포트가 유지됩니다.

사용자 지정 `run_command` 템플릿은 시작 전 필요한 포트 범위를 예약하도록 모델이나 역할의 `backend_parameters`에 DP Attention 옵션을 명시합니다. 워커는 렌더링된 명령을 확인해 예약한 포트가 부족하면 이를 알리고 기존에 공개한 포트는 유지합니다.

## Docker Compose로 업그레이드 { #upgrade-via-docker-compose }

복제한 저장소에서 Docker Compose로 배포한 경우 새 릴리스 태그를 체크아웃한 후 새 이미지로 컨테이너를 다시 생성합니다.

검증한 버전의 Compose 프로젝트 사본을 사용합니다. 기존 프로젝트 이름, 데이터 볼륨 이름과 배포 설정을 유지합니다. 서비스를 다시 생성하기 전에 이미지와 마운트를 확인합니다.

```bash
cd docker-compose
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml config --images
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml up -d
```

!!! note

    기본 제공 `docker-compose.server.yaml`에서는 내장 서비스를 정상적으로 종료할 수 있도록 TokenFlash 서버 서비스에 `stop_grace_period: 60s`를 설정합니다. 사용자 지정 Docker Compose 파일에도 `stop_grace_period: 60s`를 지정하고 단독 `docker run` 명령에는 `--stop-timeout 60`을 추가하세요. 컨테이너 내부의 PostgreSQL에는 s6의 `timeout-kill` 제한 시간(`40s`)이 적용됩니다. `--stop-timeout`, `docker stop -t` 또는 `stop_grace_period`만 늘려도 PostgreSQL의 40초 종료 제한 시간은 연장되지 않습니다.
