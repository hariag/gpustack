# 개발 가이드 { #development-guide }

## 사전 준비 { #prerequisites }

Python 3.11 또는 3.12, Bash, Make, Helm과 개발 전용 PostgreSQL 또는 MySQL 데이터베이스를 준비하세요. 시크릿 관리 도구로 현재 셸의 환경 변수 `TOKENFLASH_DATABASE_URL`에 데이터베이스 연결 URL을 주입하세요. 소스 코드나 이슈에 연결 URL을 남기지 마세요.

## 환경 설정 { #set-up-environment }

백엔드 저장소의 루트 디렉터리에서 다음 명령을 실행합니다. `TOKENFLASH_UI_DIST`에 해당 버전의 프런트엔드 빌드 결과물 중 `index.html`이 들어 있는 디렉터리를 지정합니다. 백엔드만 개발하려면 `UI_DOWNLOAD=false`로 설정하고 프런트엔드 경로를 생략합니다.

```bash
export TOKENFLASH_UI_DIST="$PWD/../tokenflash-ui/dist"
make install
```

## 실행 { #run }

격리된 개발 환경에서 게이트웨이 모드를 `disabled`로 설정하고 실행합니다. 데이터베이스 URL은 `TOKENFLASH_DATABASE_URL`에서 읽습니다. 다른 네트워크에 개발용 API를 노출하지 마세요.

```bash
uv run tokenflash start --gateway-mode disabled --api-port 30080 --data-dir "$HOME/.local/share/tokenflash-dev"
```

## 빌드 { #build }

오프라인 도움말을 먼저 빌드하고 패키지를 만든 뒤 `dist/`에서 결과물을 확인합니다.

```bash
bash hack/build-docs.sh --offline
make build
```

## 테스트 { #test }

```bash
make test
```

## 패키징 { #package }

Linux에 Docker와 [Buildx](https://docs.docker.com/build/install-buildx/) 플러그인을 설치합니다. 이미지를 빌드할 계정으로 플러그인을 사용할 수 있는지 확인하세요.

```bash
docker buildx version
make package
```

## 종속성 업데이트 { #update-dependencies }

필요에 따라 런타임 종속성이나 개발용 종속성을 추가합니다.

```bash
uv add <package>
uv add --dev <development-package>
```
