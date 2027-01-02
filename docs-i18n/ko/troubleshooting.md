# 문제 해결 { #troubleshooting }

## TokenFlash 로그 확인 { #view-tokenflash-logs }

기본 구성에서는 다음 명령으로 TokenFlash 로그를 확인할 수 있습니다.

```bash
docker logs -f tokenflash
```

## 디버그 모드 활성화 { #enable-debug-mode }

TokenFlash를 시작할 때 `--debug` 플래그를 지정하면 `DEBUG` 모드가 활성화됩니다.

```bash
export TOKENFLASH_DEBUG=true
# tokenflash start --debug
```

실행 중인 TokenFlash에서도 **서버 컨테이너** 안에서 다음 명령을 실행해 디버그 모드를 활성화할 수 있습니다.

```bash
tokenflash reload-config --set debug=true
```

`--debug`를 사용하면 상세 로그를 남깁니다. Python 메모리 할당을 추적하려면 TokenFlash를 시작하기 전에 `TOKENFLASH_DEBUG_ENABLE_TRACEMALLOC=true`를 설정하세요. 기본값은 `false`이며 `--debug`와 별개로 적용됩니다. 설정 변경 후에는 다시 시작해야 합니다. 추적 시 CPU와 메모리 사용량이 증가하므로 메모리 사용량을 조사할 때만 활성화하세요.

## 로그 수준 설정 { #configure-log-level }

로그 수준을 제어하는 엔드포인트에는 인증이 필요합니다.

실행 중인 TokenFlash 서버의 로그 수준을 변경하려면 **서버 컨테이너**에서 다음 명령을 실행합니다. 관리자 API 키로 인증하세요.

`TOKENFLASH_API_KEY`로 관리자 키를 전달하세요. 시스템 설정에서 로그 수준을 지정한 경우에는 해당 설정 화면에서 변경합니다. 이 경우 임시 변경 요청에는 HTTP 409가 반환됩니다.

```bash
curl -fsS -X PUT http://localhost/debug/log_level \
    -H "Authorization: Bearer ${TOKENFLASH_API_KEY:?}" \
    -d "debug"
```

TokenFlash 워커의 로그 수준도 같은 방법으로 변경합니다. 로컬 워커 토큰으로 인증하세요. 기본 토큰 파일 경로는 `/var/lib/tokenflash/worker_token`입니다.

```bash
curl -fsS -X PUT http://localhost:10150/debug/log_level \
    -H "Authorization: Bearer $(cat /var/lib/tokenflash/worker_token)" \
    -d "debug"
```

사용 가능한 로그 수준은 `trace`, `debug`, `info`, `warning`, `error`, `critical`입니다.

## 관리자 비밀번호 재설정 { #reset-admin-password }

관리자 비밀번호를 잊어버린 경우 **서버 컨테이너**에서 다음 명령을 실행해 재설정할 수 있습니다.

```bash
tokenflash reset-admin-password
```

TokenFlash를 시작할 때 `--port`로 기본 포트를 변경했다면 `--server-url`에 TokenFlash URL을 지정하세요. 서버에서 직접 명령을 실행하고 `localhost`를 통해 접속해야 합니다.

```bash
tokenflash reset-admin-password --server-url http://localhost:9090
```

## 가속기 인식 문제 진단 { #assist-in-accelerators-detection-diagnosis }

[설치](./installation/requirements.md) 후에 워커가 장치를 감지하지 못하면 해당 워커 컨테이너에서 다음 명령을 실행합니다.

```bash
TOKENFLASH_RUNTIME_LOG_LEVEL=debug TOKENFLASH_RUNTIME_LOG_EXCEPTION=1 tokenflash-runtime detect --format json
```

[范特科技](https://www.fanttec.com/)에 문의하기 전에 진단 결과에서 자격 증명과 민감한 데이터를 삭제하세요.

## 모델 배포 문제 진단 { #assist-in-model-deployment-diagnosis }

워커 컨테이너에서 `MODEL_INSTANCE_NAME`에 문제가 발생한 모델 인스턴스의 이름을 지정한 후 상태를 확인하세요.

```bash
tokenflash-runtime inspect "$MODEL_INSTANCE_NAME"
```

[范特科技](https://www.fanttec.com/)에 문의하기 전에 진단 결과에서 자격 증명과 민감한 데이터를 삭제하세요.

## 같은 주소로 재등록한 터널 모드 워커에 연결할 수 없는 경우 { #tunnel-worker-stays-unreachable-after-re-registering-on-the-same-address }

[터널 프록시 모드](user-guide/cluster-management.md#tunnel-mode-worker-behind-a-firewall-or-nat)를 사용하는 워커를 삭제한 후 같은 머신에서 동일한 `--worker-ip` 값으로 다시 등록하면 상태가 `Not Ready`로 표시되고 다음 메시지가 나타납니다.

```text
Server cannot access the worker's health check endpoint at http://<advertise_address>:<port>/healthz.
Please verify the port requirements in the documentation
```

하트비트는 정상적으로 전송되지만 서버를 다시 시작할 때까지 이 상태가 지속됩니다.

서버 로그의 `tokenflash.websocket_proxy.message_server` 로거에 몇 초 간격으로 원인이 기록됩니다.

```text
[Server] Rejecting client <worker-uuid> claiming CIDRs owned by another client: <ip>/32 (owner <other-worker-uuid>)
```

하나의 주소에는 한 번에 터널 하나만 연결할 수 있습니다. 이전 워커가 여전히 `<ip>` 주소를 점유하고 있습니다. 워커 레코드를 삭제한 뒤에도 프로세스가 실행 중이거나, NAT 뒤에서 연결이 끊어졌지만 서버에서 이를 감지하지 못해 터널이 반개방 상태로 남았을 수 있습니다. `owner` 값은 해당 주소를 점유한 워커의 `worker_uuid`입니다. 서버가 여러 대인 클러스터에서는 그 워커가 연결된 서버에서 다음 단계를 진행하세요.

1. `worker_uuid`로 해당 주소를 점유한 워커를 찾습니다. 목록에 남아 있으면 이전 워커인지 확인한 후 콘솔에서 삭제합니다. 워커를 삭제하면 모든 서버에서 해당 워커의 터널이 해제되며 프로세스가 여전히 실행 중인 경우 그 프로세스의 터널도 닫힙니다.
2. 기존 워커가 목록에 없으면 터널이 반개방 상태입니다. 터널 연결 상태를 확인하는 서버는 읽기 제한 시간 동안 데이터가 수신되지 않으면 해당 터널을 자동으로 정리합니다. 이 기능이 없는 경우 서버를 다시 시작하세요.
3. 연결이 거절되었던 워커가 자동으로 다시 연결되면서 `Ready` 상태로 전환됩니다. 워커를 다시 시작할 필요는 없습니다.

다른 원인으로 연결이 거절되면 다음과 같이 별도의 메시지가 기록됩니다.

```text
[Server] Rejecting client <worker-uuid> with invalid claims: [...]
[Server] Rejecting client <worker-uuid> claiming CIDRs outside its addresses: [...]
[Server] Rejecting client <worker-uuid>: its worker is no longer registered
```

처음 두 메시지는 워커가 사용할 수 없는 주소나 소켓 경로를 알렸다는 뜻입니다. `--worker-ip` 설정이나 클라이언트 변경 여부를 확인하세요. 세 번째는 워커 레코드가 삭제된 경우입니다. 프로세스가 연결을 계속 시도하지만 워커를 다시 등록할 때까지 거부됩니다.

이 메시지가 도입되기 전 버전은 모든 경우에 `Rejecting client <worker-uuid> with out-of-policy claims: [...]`만 기록하고 주소를 점유한 워커를 표시하지 않습니다. 서버를 다시 시작해 이전 할당을 해제하거나 `--worker-ip`에 다른 주소를 지정해 워커를 다시 등록하세요.

## Kubernetes 클러스터 설정을 저장할 수 없는 경우 { #kubernetes-cluster-settings-cannot-be-saved }

이전 버전에서 생성한 `Kubernetes` 클러스터에는 예약 볼륨 정보가 없을 수 있습니다. 빈 볼륨 설정을 전송하면 다음 오류가 표시됩니다.

```text
The first k8s_options.volumeMounts entry is reserved for the tokenflash data dir (/var/lib/tokenflash) and is required. Send back the entry the cluster already carries, or omit k8s_options entirely to leave the stored options unchanged.
```

1. 클러스터 편집 화면에서 **고급 → 볼륨 마운트**를 열고 `tokenflash-data-dir`을 펼칩니다. 컨테이너 경로는 `/var/lib/tokenflash`로 유지합니다.
2. 각 워커에서 실제로 사용하는 데이터 디렉터리를 확인한 후 호스트 경로를 입력합니다. 사용자 지정 경로가 있으면 그대로 유지하세요. 노드별로 경로가 다르면 저장하기 전에 차이를 해결하세요. 설정을 저장해도 데이터는 이동하지 않습니다.
3. 저장 후 편집 화면을 다시 열어 네임스페이스, 다른 볼륨 마운트와 장치 설정이 유지되는지 확인합니다. 워커를 업데이트해야 하는 경우 재등록 안내를 확인하세요.

API에서 `k8s_options`를 전송할 때는 `volumeMounts`의 첫 번째 항목으로 예약 볼륨을 지정하세요. `PUT`은 설정 객체 전체를 교체하므로 먼저 클러스터를 조회하여 다른 설정을 유지하세요. 변경할 필요가 없으면 이 필드를 생략합니다. [볼륨 마운트](user-guide/cluster-management.md#kubernetes-cluster-options)를 참고하세요.
