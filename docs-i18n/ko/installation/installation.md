# Docker로 설치 { #installation-via-docker }

## 사전 준비 { #prerequisites }

**TokenFlash 서버**

- [Docker](https://docs.docker.com/engine/install/)를 설치해야 합니다. Windows와 macOS에서는 Docker Desktop도 지원합니다.

**TokenFlash 워커**

- [Docker](https://docs.docker.com/engine/install/)를 설치해야 합니다. 워커에서는 Docker Desktop을 **지원하지 않습니다**.
- TokenFlash 워커 노드는 Linux만 지원합니다. Windows에서는 Docker Desktop 사용을 피하고 WSL2 사용을 권장합니다. macOS에서는 워커 노드를 실행할 수 없습니다.
- 하드웨어에 맞는 GPU 드라이버와 컨테이너 툴킷을 설치했는지 확인합니다. 자세한 내용은 [설치 요구 사항](./requirements.md)을 참고하세요.

## TokenFlash 서버 설치 { #install-tokenflash-server }

다음 명령으로 Docker에서 TokenFlash 서버를 설치하고 시작합니다.

소스에서 설치하는 경우 직접 빌드했거나 레지스트리에서 검증한 버전 태그가 있는 서버 및 워커 이미지를 사용하세요. 예제를 실행하기 전에 각 호스트에서 `TOKENFLASH_IMAGE`에 태그를 포함한 전체 이미지 경로를 설정하세요.

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "${TOKENFLASH_IMAGE:?}"
```

!!! note

    TokenFlash v2는 모든 GPU 유형에 공통 컨테이너 이미지를 사용합니다.

## 시작 { #startup }

TokenFlash 컨테이너 로그를 확인합니다.

```bash
sudo docker logs -f tokenflash
```

서버가 시작되면 브라우저에서 `http://your_host_ip`를 열어 TokenFlash 웹 콘솔에 접속합니다.

최초 로그인 안내의 명령은 Docker Compose 컨테이너 이름인 `tokenflash-server`를 사용합니다. 위 `docker run` 예제를 사용했다면 이 이름을 `tokenflash`로 바꾸세요. 다른 이름을 지정했다면 `docker ps`에 표시되는 서버 컨테이너 이름이나 ID를 사용합니다.

다음 명령으로 초기 비밀번호를 확인한 후 사용자 이름 `admin`과 초기 비밀번호로 로그인합니다.

```bash
sudo docker exec -it tokenflash \
    cat /var/lib/tokenflash/initial_admin_password
```

## GPU 클러스터와 워커 노드 추가 { #add-gpu-clusters-and-worker-nodes }

`Clusters` 및 `Workers` 페이지의 안내에 따라 GPU 클러스터와 워커 노드를 추가합니다.

## 사용자 지정 설정 { #custom-configuration }

다음은 TokenFlash 서버 컨테이너를 시작할 때 지정할 수 있는 설정 예입니다. 전체 옵션은 [CLI 참조](../cli-reference/start.md)에서 확인하세요.

### 사용자 지정 인증서로 HTTPS 활성화 { #enable-https-with-custom-certificate }


```diff
 sudo docker run -d --name tokenflash \
     ...
     -p 80:80 \
+    -p 443:443 \
     --volume tokenflash-data:/var/lib/tokenflash \
+    --volume /path/to/cert_files:/path/to/cert_files:ro \
+    -e TOKENFLASH_SSL_KEYFILE=/path/to/cert_files/your_domain.key \
+    -e TOKENFLASH_SSL_CERTFILE=/path/to/cert_files/your_domain.crt \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

`TOKENFLASH_SSL_CERTFILE`에는 서버 인증서를 먼저 넣고 그 뒤에 중간 인증서를 순서대로 넣습니다. 사설 CA에서 서명한 서버 인증서를 사용한다면 PEM 형식의 CA 번들도 추가합니다. 그러면 워커와 벤치마크 컨테이너가 서버 인증서를 자동으로 검증할 수 있습니다.

```diff
 sudo docker run -d --name tokenflash \
     ...
+    -e TOKENFLASH_SSL_CA_CERTFILE=/path/to/cert_files/ca-bundle.crt \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

자체 서명한 서버 인증서를 사용하고 별도의 CA 번들을 지정하지 않았다면 서버 인증서 파일 자체를 사용합니다. 공개 CA에서 발급한 인증서는 별도의 CA 설정이 필요 없습니다.

등록 명령에는 초기 설정용 CA 번들의 SHA-256 체크섬이 포함됩니다. 워커는 TLS 검증 없이 내려받은 번들을 설치하기 전에 체크섬을 확인합니다. 이 검사는 인증서 고정과 다릅니다. 일반 TLS 검증에 성공하면 워커는 기존 신뢰 저장소를 사용하며 초기 설정용 번들을 내려받거나 확인하지 않습니다.

워커는 먼저 검증한 CA를 시스템 신뢰 저장소에 설치합니다. 저장소를 갱신할 수 없거나 워커의 TLS 클라이언트가 다른 번들을 사용하는 경우 `SSL_CERT_FILE`로 임시 통합 번들을 지정해 워커와 하위 프로세스에서 사용합니다. 관리자가 제공한 기존 인증서는 유지됩니다. 초기 설정 과정에서 주입된 CA를 교체하면 이전에 주입한 번들은 유지되지 않습니다.

워커에서 서버 인증서를 검증할 방법이 없을 때만 최후의 수단으로 `--insecure-tls` 또는 `TOKENFLASH_INSECURE_TLS=true`을 지정해 워커를 시작할 수 있습니다. 서버에 연결할 때 인증서 검증을 생략하므로 통신이 암호화되어도 중간자 공격을 차단할 수 없습니다. 신뢰할 수 있는 네트워크에서만 일시적으로 사용하세요. [CLI 참조](../cli-reference/start.md)를 참고하세요.

### 외부 데이터베이스 사용 { #using-an-external-database }

TokenFlash는 기본적으로 내장 PostgreSQL 데이터베이스를 사용합니다. 외부 PostgreSQL 또는 MySQL 데이터베이스를 사용하려면 TokenFlash 컨테이너를 시작할 때 `TOKENFLASH_DATABASE_URL` 환경 변수 또는 `--database-url` 인수를 지정합니다. 호환되는 데이터베이스와 검증한 버전은 [데이터베이스 요구 사항](requirements.md#database-requirements)에서 확인하세요.

```diff
 sudo docker run -d --name tokenflash \
     ...
     --volume tokenflash-data:/var/lib/tokenflash \
+    -e TOKENFLASH_DATABASE_URL="postgresql://username:password@host:port/dbname" \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

### 서버의 외부 URL 설정 { #configure-external-server-url }

클라우드 공급자를 통해 워커를 프로비저닝한다면 워커가 서버에 연결될 수 있도록 등록용 외부 서버 URL을 설정합니다.

```diff
sudo docker run -d --name tokenflash \
    ...
+   -e TOKENFLASH_SERVER_EXTERNAL_URL="https://your_external_server_url" \
    "${TOKENFLASH_IMAGE:?}"
    ...
```

### 신뢰할 수 있는 CA 추가 { #additional-trusted-cas }

TokenFlash가 사설 CA 또는 사내 CA에서 발급한 인증서를 사용하는 서비스(예: 자체 호스팅 ID 공급자, Hugging Face 미러, 내부 API 엔드포인트)와 통신하는 경우 컨테이너의 `/usr/local/share/ca-certificates/` 아래에 CA 인증서를 마운트합니다. TokenFlash는 시작할 때 마운트한 CA 인증서를 자동으로 가져와 시스템 신뢰 저장소에 추가합니다.

```diff
 sudo docker run -d --name tokenflash \
     ...
     --volume tokenflash-data:/var/lib/tokenflash \
+    --volume /path/to/custom-root-ca.crt:/usr/local/share/ca-certificates/custom-root-ca.crt:ro \
     "${TOKENFLASH_IMAGE:?}"
     ...
```

!!! note

    CA 인증서는 확장자가 `.crt`인 PEM 형식의 파일이어야 합니다. `--volume` 옵션을 여러 번 사용해 여러 CA 인증서를 마운트할 수 있습니다.

## Docker Compose로 설치 { #installation-via-docker-compose }

### 사전 준비 { #prerequisites_1 }

- [Docker Compose](https://docs.docker.com/compose/install/)를 설치해야 합니다.
- [필수 포트](./requirements.md#port-requirements)를 사용할 수 있어야 합니다.

### 배포 { #deployment }

Docker Compose 파일과 설정 파일은 TokenFlash 저장소의 `docker-compose/`에서 관리합니다.

`TOKENFLASH_REPOSITORY`에 저장소 URL을, `TOKENFLASH_REF`에 현재 버전에서 검증한 릴리스 태그나 브랜치를 지정하세요.

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/docker-compose
```

TokenFlash 서버를 시작합니다.

```bash
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml config --images
sudo env TOKENFLASH_IMAGE="${TOKENFLASH_IMAGE:?}" docker compose -f docker-compose.server.yaml up -d
```

서버가 시작되면 브라우저에서 `http://your_host_ip`를 열어 TokenFlash 웹 콘솔에 접속합니다.

다음 명령으로 초기 비밀번호를 확인한 후 사용자 이름 `admin`과 초기 비밀번호로 로그인합니다.

```bash
sudo docker exec -it tokenflash-server cat /var/lib/tokenflash/initial_admin_password
```

내장 및 외부 모니터링 설정은 [관측 가능성](../user-guide/observability.md)을 참고하세요.
