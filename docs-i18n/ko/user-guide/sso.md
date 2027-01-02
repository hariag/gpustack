# 통합 인증(SSO) { #single-sign-on-sso-authentication }

TokenFlash는 OIDC, SAML, CAS 등의 통합 인증(SSO)을 지원합니다. 사용자는 외부 ID 공급자의 기존 인증 정보로 로그인할 수 있습니다.

한 번에 한 가지 SSO 방식만 활성화할 수 있습니다. 로그인 페이지의 SSO 버튼에는 `Log in with OIDC`처럼 사용하는 프로토콜이 표시됩니다. `Log in with Okta`처럼 ID 공급자 이름을 표시하려면 `--external-auth-provider-name`을 설정하세요.

플랫폼 관리자는 **설정 > 인증 및 SSO**에서 OIDC, SAML 또는 CAS와 속성 매핑을 설정합니다. ID 공급자에 등록한 HTTPS 콜백 URL을 사용하세요. SSH 터널을 통해 콘솔에 접속한 경우에도 루프백 주소 대신 등록된 도메인을 입력하세요. CAS에서는 서비스 URL의 동적 `tokenflash_cas_state` 매개변수를 허용하세요. 클라이언트 시크릿이나 개인 키를 저장하려면 [설정 암호화 키(자동 생성 또는 `TOKENFLASH_SYSTEM_SETTINGS_KEY`로 지정)](../environment-variables.md#authentication-security)가 필요합니다.

SSO를 활성화하거나 방식을 전환하기 전에 별도의 브라우저 세션에서 로컬 관리자 로그인이 가능한지 확인하세요. 연결을 테스트하고 설정을 저장한 후 로그인과 로그아웃을 직접 확인합니다. 연결 테스트만으로는 사용자 신원이나 권한이 검증되지 않습니다. 기존 계정 때문에 ID 공급자나 사용자 이름 매핑을 변경할 수 없는 경우도 있습니다. 배포 시 SSO 옵션을 지정했다면 SSO 설정 전체가 읽기 전용입니다. 배포 옵션을 제거해도 그동안 사용이 중지된 화면 설정이 자동으로 다시 활성화되지 않습니다.

## 배포 옵션의 SSO 설정을 설정 화면으로 이전 { #move-sso-from-deployment-options-to-settings }

그룹 동기화, TLS 인증서 검증 생략(`--external-auth-insecure-skip-tls-verify`), 사용자 지정 SAML 보안 설정(`--saml-security`), 로그아웃 후 리디렉션에 사용하는 사용자 지정 매개변수 이름(`--external-auth-post-logout-redirect-key`)이 필요하다면 배포 옵션으로 SSO를 계속 관리하세요. 설정 화면으로는 이 옵션들을 이전할 수 없습니다. 이전하기 전에 공급자 URL에 HTTPS를 사용하고 쿼리 문자열이 없는지도 확인하세요.

읽기 전용 모드에서 업그레이드하는 동안에는 ID 공급자, 사용자 이름 매핑, OIDC 클라이언트 ID(`--oidc-client-id`), UserInfo 조회 방식(`--oidc-skip-userinfo`), SAML SP 엔터티 ID(`--saml-sp-entity-id`)를 유지하세요. 하나라도 기록된 인증 정보와 일치하지 않으면 서버가 시작되지 않습니다. 기존 옵션을 복원하고 서버를 다시 시작한 후 업그레이드를 계속하세요. 해당 설정을 변경해야 한다면 먼저 업그레이드를 완료하고 읽기 전용 모드를 해제하세요.

1. 기존 SSO 옵션을 **제거하기 전에** 해당 옵션을 그대로 둔 상태에서 새 버전의 TokenFlash를 한 번 이상 시작하세요. 순차 업그레이드에서는 기존 옵션을 유지한 채 모든 서버의 업그레이드를 마치고 `TOKENFLASH_SYSTEM_SETTINGS_READ_ONLY`를 해제합니다. TokenFlash는 활성 공급자와 사용자 이름 매핑을 기록하며 배포 시크릿은 복사하지 않습니다.
2. 로컬 관리자로 로그인합니다. 배포에서 모든 SSO 옵션을 제거하고 서버를 다시 시작하세요. 설정에서 SSO를 활성화할 때까지 새로 SSO 로그인을 할 수 없습니다.
3. **설정 > 인증 및 SSO**에서 기존 설정을 입력하거나 확인합니다. 누락된 인증 정보를 입력하고 SSO를 활성화한 뒤 저장하세요. 기존 계정으로 로그인할 수 있는지 확인합니다.

이 프로토콜로 생성된 기존 계정이 있는데 인증 주체 정보가 다르거나 기록이 없다면 TokenFlash는 HTTP 409 응답과 함께 변경을 거부합니다. 1단계를 건너뛴 경우 기존 옵션을 복원하고 서버를 다시 시작한 후 절차를 반복하세요. 배포 옵션이 설정 화면의 구성을 일시적으로 대체했던 경우에는 인증 주체 정보가 배포에서 마지막으로 사용한 정보와 일치할 때만 기존 구성을 다시 활성화할 수 있습니다.

## OIDC { #oidc }

OIDC를 지원하는 모든 인증 공급자를 설정할 수 있습니다. `email`, `name`, `picture` 클레임이 제공되면 해당 값을 사용합니다. 허용된 리디렉션 URI 목록에 `<server-url>/auth/oidc/callback`을 포함하세요.

OIDC 공급자가 사설 CA 또는 사내 CA가 발급한 인증서를 사용한다면 [신뢰할 수 있는 CA 추가](../installation/installation.md#additional-trusted-cas)에서 TokenFlash 컨테이너에 CA 인증서를 마운트하는 방법을 확인하세요.

OIDC 설정에 사용할 수 있는 CLI 옵션은 다음과 같습니다.

| <div style="width:180px">옵션</div> | 설명 |
|-------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--oidc-issuer` | 테넌트별 OIDC 발급자 URL입니다. Microsoft Entra ID의 예는 `https://login.microsoftonline.com/<tenant-id>/v2.0`입니다. `<issuer>/.well-known/openid-configuration`에서 OIDC 검색을 통해 공급자 메타데이터를 가져옵니다. `{tenantid}`를 포함하는 다중 테넌트 발급자 템플릿(예: `/common/`)은 허용되지 않습니다. |
| `--oidc-client-id` | OIDC 클라이언트 ID |
| `--oidc-client-secret` | OIDC 클라이언트 시크릿 |
| `--oidc-redirect-uri` | OIDC 애플리케이션에 등록한 리디렉션 URI입니다. `<server-url>/auth/oidc/callback`로 설정해야 합니다. |
| `--oidc-pkce`(선택 사항) | 공급자가 요구하는 경우 `S256` 방식으로 PKCE를 활성화하세요. 호환성을 위해 기본적으로 비활성화되어 있습니다. 클라이언트 시크릿 설정은 유지하세요. |
| `--external-auth-provider-name`(선택 사항) | 로그인 페이지의 SSO 버튼에 표시할 ID 공급자 이름(예: `Okta`)입니다. 지정하지 않으면 `OIDC`가 표시됩니다. |
| `--external-auth-name`(선택 사항) | OIDC 사용자 정보를 사용자 이름에 매핑하는 방법입니다(예: `preferred_username`). 기본적으로 `email` 클레임이 있으면 해당 값을 사용하고 없으면 `sub`를 사용합니다. `email`을 사용자 이름으로 사용할 때 공급자가 `email_verified` 또는 `xms_edov` 클레임을 통해 확인되지 않은 이메일임을 알리면 로그인이 거부됩니다. |
| `--external-auth-full-name`(선택 사항) | OIDC 사용자 정보를 사용자의 전체 이름에 매핑합니다. `name` 또는 `firstName+lastName`처럼 여러 항목을 조합할 수 있습니다. 기본값은 `name` 클레임입니다. |
| `--external-auth-avatar-url`(선택 사항) | OIDC 사용자 정보를 프로필 이미지 URL에 매핑합니다. 기본적으로 `picture` 클레임이 제공되면 해당 값을 사용합니다. |
| `--external-auth-default-inactive`(선택 사항) | 새 SSO 사용자 계정의 자동 활성화를 방지합니다. |
| `--external-auth-post-logout-redirect-key`(선택 사항) | 로그아웃 후 리디렉션에 사용할 ID 공급자별 매개변수 이름입니다. 예를 들어 Auth0에서는 `returnTo`를 사용합니다. OIDC와 SAML에 모두 적용됩니다. |

CLI 옵션 대신 환경 변수로도 설정할 수 있습니다.

```bash
TOKENFLASH_OIDC_ISSUER="your-oidc-issuer-url"
TOKENFLASH_OIDC_CLIENT_ID="your-client-id"
TOKENFLASH_OIDC_CLIENT_SECRET="your-client-secret"
TOKENFLASH_OIDC_REDIRECT_URI="{your-server-url}/auth/oidc/callback"
# Optional
TOKENFLASH_OIDC_PKCE=true
TOKENFLASH_EXTERNAL_AUTH_PROVIDER_NAME="Okta"
TOKENFLASH_EXTERNAL_AUTH_NAME="email"
TOKENFLASH_EXTERNAL_AUTH_FULL_NAME="name"
TOKENFLASH_EXTERNAL_AUTH_AVATAR_URL="picture"
TOKENFLASH_EXTERNAL_AUTH_DEFAULT_INACTIVE="true"
TOKENFLASH_EXTERNAL_AUTH_POST_LOGOUT_REDIRECT_KEY="returnTo"  # e.g., for Auth0
```

### Auth0 OIDC 연동 예시 { #example-integrate-with-auth0-oidc }

다음 절차에 따라 TokenFlash의 OIDC 공급자를 Auth0로 설정합니다.

1. [Auth0](https://auth0.com)에서 `Regular Web Applications` 유형의 새 애플리케이션을 만듭니다.

![OIDC 애플리케이션 만들기](../assets/sso/create-oidc-app.png)

2. 애플리케이션 설정에서 `Domain`, `Client ID`, `Client Secret`을 확인합니다.

![Auth0 애플리케이션 설정](../assets/sso/auth0-app.png)

3. Allowed Callback URLs에 `<your-server-url>/auth/oidc/callback`을 추가합니다. 서버 주소에 맞게 URL을 변경하세요.

4. Allowed Logout URLs에 `<your-server-url>/` 또는 로그아웃 후 이동할 URL을 추가하세요.

OIDC 설정을 지정하고 TokenFlash를 실행합니다. 다음은 CUDA를 지원하는 Docker 환경에서의 예입니다.

```bash
sudo docker run -d --name tokenflash \
    --restart=unless-stopped \
    --privileged \
    --network=host \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume tokenflash-data:/var/lib/tokenflash \
    --volume /path/to/custom-root-ca.crt:/usr/local/share/ca-certificates/custom-root-ca.crt:ro \
    --runtime nvidia \
    -e TOKENFLASH_OIDC_ISSUER="https://<your-auth0-domain>" \
    -e TOKENFLASH_OIDC_CLIENT_ID="<your-client-id>" \
    -e TOKENFLASH_OIDC_CLIENT_SECRET="<your-client-secret>" \
    -e TOKENFLASH_OIDC_REDIRECT_URI="<your-server-url>/auth/oidc/callback" \
    tokenflash/tokenflash
```

!!! note

    사용자 지정 CA 인증서는 OIDC 공급자의 인증서가 사설 CA에서 발급된 경우에만 마운트해야 합니다. 일반적으로 Auth0 같은 공개 OIDC 공급자에는 이 설정이 필요하지 않습니다.

## SAML { #saml }

TokenFlash는 SAML 기반 SSO를 지원합니다. 사용자는 SAML을 지원하는 외부 ID 공급자의 기존 인증 정보로 로그인할 수 있습니다.

SAML 설정에 사용할 수 있는 CLI 옵션은 다음과 같습니다.

| <div style="width:180px">옵션</div> | 설명 |
|-----------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--saml-idp-server-url` | SAML ID 공급자(IdP) 서버 URL |
| `--saml-idp-entity-id` | SAML ID 공급자의 엔터티 ID |
| `--saml-idp-x509-cert` | SAML ID 공급자의 X.509 인증서 |
| `--saml-sp-entity-id` | SAML 서비스 공급자(SP)의 엔터티 ID |
| `--saml-sp-acs-url` | SAML 서비스 공급자의 어설션 소비 서비스(ACS) URL입니다. `<tokenflash-server-url>/auth/saml/callback`로 설정하세요. |
| `--saml-sp-x509-cert` | SAML 서비스 공급자의 X.509 인증서 |
| `--saml-sp-private-key` | SAML 서비스 공급자의 개인 키 |
| `--saml-idp-logout-url`(선택 사항) | SAML ID 공급자의 통합 로그아웃 엔드포인트 URL |
| `--saml-sp-slo-url`(선택 사항) | SAML 서비스 공급자의 통합 로그아웃 서비스 콜백 URL(예: `<server-url>/auth/saml/logout/callback`) |
| `--saml-sp-attribute-prefix`(선택 사항) | --external-auth-\*로 지정한 속성을 가져올 때 사용하는 SAML 서비스 공급자의 속성 접두사입니다. 예: 'http://schemas.auth0.com/'. |
| `--saml-security`(선택 사항) | JSON 형식의 SAML 보안 설정 |
| `--external-auth-provider-name`(선택 사항) | 로그인 페이지의 SSO 버튼에 표시할 ID 공급자 이름(예: `Okta`)입니다. 지정하지 않으면 `SAML`가 표시됩니다. |
| `--external-auth-name`(선택 사항) | SAML 사용자 정보를 사용자 이름에 매핑합니다. 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress'처럼 전체 속성 이름을 입력하거나 '--saml-sp-attribute-prefix'를 지정하고 'emailaddress'처럼 짧은 이름을 사용하세요. |
| `--external-auth-full-name`(선택 사항) | SAML 사용자 정보를 사용자의 전체 이름에 매핑합니다. 여러 항목을 조합할 수 있습니다. 'http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name'처럼 전체 속성 이름을 입력하거나 '--saml-sp-attribute-prefix'를 지정하고 'name'을 사용하세요. |
| `--external-auth-avatar-url`(선택 사항) | SAML 사용자 정보를 프로필 이미지 URL에 매핑합니다. 'http://schemas.auth0.com/picture'처럼 전체 속성 이름을 입력하거나 '--saml-sp-attribute-prefix'를 지정하고 'picture'를 사용하세요. |
| `--external-auth-default-inactive`(선택 사항) | 새 SSO 사용자 계정의 자동 활성화를 방지합니다. |

CLI 옵션 대신 환경 변수로도 설정할 수 있습니다.

```bash
TOKENFLASH_SAML_IDP_SERVER_URL="https://idp.example.com"
TOKENFLASH_SAML_IDP_ENTITY_ID="your-idp-entity-id"
TOKENFLASH_SAML_IDP_X509_CERT="your-idp-x509-cert"
TOKENFLASH_SAML_SP_ENTITY_ID="your-sp-entity-id"
TOKENFLASH_SAML_SP_ACS_URL="{your-server-url}/auth/saml/callback"
TOKENFLASH_SAML_SP_X509_CERT="your-sp-x509-cert"
TOKENFLASH_SAML_SP_PRIVATE_KEY="your-sp-private-key"
# Optional
TOKENFLASH_SAML_SP_ATTRIBUTE_PREFIX="http://schemas.auth0.com/"
TOKENFLASH_SAML_SECURITY="{}"
TOKENFLASH_EXTERNAL_AUTH_PROVIDER_NAME="Okta"
TOKENFLASH_EXTERNAL_AUTH_NAME="emailaddress"
TOKENFLASH_EXTERNAL_AUTH_FULL_NAME="name"
TOKENFLASH_EXTERNAL_AUTH_AVATAR_URL="picture"
TOKENFLASH_EXTERNAL_AUTH_DEFAULT_INACTIVE="true"
TOKENFLASH_SAML_IDP_LOGOUT_URL="https://idp.example.com/saml/slo"  # if IdP supports SLO
TOKENFLASH_SAML_SP_SLO_URL="{your-server-url}/auth/saml/logout/callback"
TOKENFLASH_EXTERNAL_AUTH_POST_LOGOUT_REDIRECT_KEY="returnTo"  # optional, adds a post-logout parameter for compatible IdPs
```

### Auth0 SAML 연동 예시 { #example-integrate-with-auth0-saml }

다음 절차에 따라 TokenFlash의 SAML 공급자를 Auth0로 설정합니다.

1. [Auth0](https://auth0.com)에서 `Regular Web Applications` 유형의 새 애플리케이션을 만듭니다.

![SAML 애플리케이션 만들기](../assets/sso/create-saml-app.png)

2. 애플리케이션 설정에서 `Domain`을 확인하고 Allowed Callback URLs에 `<your-server-url>/auth/saml/callback`을 추가합니다. 서버 주소에 맞게 URL을 변경하세요.

3. **Advanced Settings → Certificates**에서 IdP의 `X.509 Certificate`를 복사합니다.

![Auth0 SAML 인증서](../assets/sso/auth0-saml-cert.png)

4. **Endpoints** 탭에서 IdP 서버 주소인 `SAML Protocol URL`을 찾습니다.

![Auth0 SAML URL](../assets/sso/auth0-saml-url.png)

5. SP 인증서와 개인 키를 생성합니다.

```bash
openssl req -x509 -newkey rsa:2048 -keyout myservice.key -out myservice.cert -days 365 -nodes -subj "/CN=myservice.example.com"
```

!!! note

    SP 설정에는 myservice.cert와 myservice.key를 사용합니다.

6. SAML 설정을 지정하고 TokenFlash를 실행합니다. 다음은 CUDA를 지원하는 Docker 환경에서의 예입니다.

```bash
SP_CERT="$(cat myservice.cert)"
SP_PRIVATE_KEY="$(cat myservice.key)"
SP_ATTRIBUTE_PREFIX="http://schemas.auth0.com/"

sudo docker run -d --name tokenflash \
    --restart=unless-stopped \
    --privileged \
    --network=host \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume tokenflash-data:/var/lib/tokenflash \
    --runtime nvidia \
    -e TOKENFLASH_SAML_IDP_SERVER_URL="<auth0-saml-protocol-url>" \
    -e TOKENFLASH_SAML_IDP_ENTITY_ID="urn:<auth0-domain>" \
    -e TOKENFLASH_SAML_IDP_X509_CERT="<auth0-x509-cert>" \
    -e TOKENFLASH_SAML_SP_ENTITY_ID="urn:tokenflash:sp" \
    -e TOKENFLASH_SAML_SP_ACS_URL="<your-tokenflash-server-url>/auth/saml/callback" \
    -e TOKENFLASH_SAML_SP_X509_CERT="$SP_CERT" \
    -e TOKENFLASH_SAML_SP_PRIVATE_KEY="$SP_PRIVATE_KEY" \
    -e TOKENFLASH_SAML_SP_ATTRIBUTE_PREFIX="$SP_ATTRIBUTE_PREFIX" \
    -e TOKENFLASH_SAML_IDP_LOGOUT_URL="<idp-slo-url-if-available>" \
    -e TOKENFLASH_SAML_SP_SLO_URL="<your-tokenflash-server-url>/auth/saml/logout/callback" \
    -e TOKENFLASH_EXTERNAL_AUTH_POST_LOGOUT_REDIRECT_KEY="returnTo" \
    tokenflash/tokenflash
```

!!! note

    일부 IdP는 표준 SAML 통합 로그아웃(SLO)을 제공하지 않습니다. Auth0 SAML 연결에서는 일반적으로 `singleLogoutService`를 제공하지 않습니다. 이 기능이 없어도 TokenFlash는 로그아웃할 때 로컬 세션을 삭제합니다. Auth0의 브라우저 세션까지 종료하려면 OIDC의 `v2/logout`에서 `client_id`와 `returnTo`를 허용하는 방식을 검토하세요.

## CAS { #cas }

설정 화면에서 CAS를 설정한 경우 콜백을 수신할 HTTPS 호스트에서 로그인을 시작하세요. 서버의 외부 URL을 HTTPS로 설정한 경우에만 콜백 URL을 비워 둘 수 있습니다. 그 외에는 제안된 HTTPS 콜백 URL을 확인하고 저장하거나 CAS 서버에 등록한 URL을 입력하세요.

!!! note

    최근 Apereo CAS 서버는 기본 CAS 프로토콜 외에도 OIDC 및 SAML2 모듈을 제공합니다. 해당 모듈이 활성화되어 있다면 위 [OIDC](#oidc) 또는 [SAML](#saml) 절차로 연동할 수 있습니다. 서버에서 실제로 제공하는 방식에 맞춰 선택하세요. 기존 교육 기관이나 공공 기관의 시스템처럼 CAS만 사용 가능하거나 연동 범위를 최소화하려면 아래 기본 CAS 프로토콜을 사용하세요.

TokenFlash는 CAS(Central Authentication Service) 프로토콜 2.0 및 3.0을 지원합니다. 로그인 시 브라우저를 `<cas-server-url>/login?service=<tokenflash-callback>`으로 리디렉션합니다. 인증에 성공하면 반환된 서비스 티켓을 설정된 엔드포인트(CAS 3.0의 기본값은 `/p3/serviceValidate`, 이전 버전은 `/serviceValidate`)에서 검증한 후 XML 응답을 바탕으로 사용자 계정을 생성합니다. CAS 서버에 등록하는 콜백 URL은 `<server-url>/auth/cas/callback`을 가리켜야 합니다.

TokenFlash는 `cas:` XML 네임스페이스가 없어도 CAS 응답을 해석하므로 대부분의 서버에서 추가 설정 없이 사용할 수 있습니다. CAS 통합 로그아웃은 `/auth/logout`과 연동되며, 현재 세션이 CAS 로그인으로 생성된 경우 브라우저를 `<cas-server-url>/logout?service=<server-external-url>`으로 보냅니다.

CAS 설정에 사용할 수 있는 CLI 옵션은 다음과 같습니다.

| <div style="width:200px">옵션</div> | 설명 |
|-----------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--cas-server-url` | CAS 서버의 기본 URL(예: `https://cas.example.com/cas`)입니다. 이 값을 지정하면 CAS 로그인이 활성화되며 `--cas-callback-url` 또는 `--server-external-url`을 설정해야 합니다. |
| `--cas-callback-url`(조건부 필수) | CAS 서버에 등록한 콜백 URL입니다. CAS를 활성화하면 필수입니다. 단, `--server-external-url`이 설정되어 있으면 기본값으로 `<server-external-url>/auth/cas/callback`을 사용합니다. |
| `--cas-validate-endpoint`(선택 사항) | `--cas-server-url`을 기준으로 한 CAS 티켓 검증 엔드포인트입니다. 기본값은 `/p3/serviceValidate`이며 CAS 3.0의 사용자 속성을 반환합니다. `/serviceValidate`는 CAS 3.0 이전 버전의 서버에만 사용하세요. |
| `--cas-username-attribute`(선택 사항) | TokenFlash 사용자 이름으로 사용할 CAS XML 속성 이름입니다. 지정하지 않으면 CAS의 `cas:user` 요소를 사용합니다. |
| `--cas-full-name-attribute`(선택 사항) | 사용자의 전체 이름으로 사용할 CAS XML 속성 이름(예: `displayName`)입니다. 지정한 속성이 없으면 `displayName` 속성을 사용하고 이 값도 없으면 사용자 이름을 사용합니다. |
| `--cas-avatar-attribute`(선택 사항) | 사용자의 프로필 이미지 URL로 사용할 CAS XML 속성 이름 |
| `--external-auth-provider-name`(선택 사항) | 로그인 페이지의 SSO 버튼에 표시할 ID 공급자 이름(예: `Campus SSO`)입니다. 지정하지 않으면 `CAS`가 표시됩니다. |
| `--external-auth-default-inactive`(선택 사항) | 새 SSO 사용자 계정의 자동 활성화를 방지합니다. |

CLI 옵션 대신 환경 변수로도 설정할 수 있습니다.

```bash
TOKENFLASH_CAS_SERVER_URL="https://cas.example.com/cas"
# Required: set either TOKENFLASH_SERVER_EXTERNAL_URL or TOKENFLASH_CAS_CALLBACK_URL
TOKENFLASH_SERVER_EXTERNAL_URL="https://tokenflash.example.com"
# Optional
TOKENFLASH_CAS_CALLBACK_URL="{your-server-url}/auth/cas/callback"
TOKENFLASH_CAS_VALIDATE_ENDPOINT="/p3/serviceValidate"
TOKENFLASH_CAS_USERNAME_ATTRIBUTE="uid"
TOKENFLASH_CAS_FULL_NAME_ATTRIBUTE="displayName"
TOKENFLASH_CAS_AVATAR_ATTRIBUTE=""
TOKENFLASH_EXTERNAL_AUTH_PROVIDER_NAME="Campus SSO"
TOKENFLASH_EXTERNAL_AUTH_DEFAULT_INACTIVE="true"
```

### Apereo CAS 서버 연동 예시 { #example-integrate-with-an-apereo-cas-server }

1. CAS 서버에 TokenFlash를 서비스로 등록하고 `serviceId`가 `<your-server-url>/auth/cas/callback`과 일치하도록 설정합니다. 매핑할 속성(예: `uid`, `displayName`)을 허용하세요.

2. CAS 설정을 지정하고 TokenFlash를 실행합니다. 다음은 CUDA를 지원하는 Docker 환경에서의 예입니다.

```bash
sudo docker run -d --name tokenflash \
    --restart=unless-stopped \
    --privileged \
    --network=host \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume tokenflash-data:/var/lib/tokenflash \
    --runtime nvidia \
    -e TOKENFLASH_SERVER_EXTERNAL_URL="https://tokenflash.example.com" \
    -e TOKENFLASH_CAS_SERVER_URL="https://cas.example.com/cas" \
    -e TOKENFLASH_CAS_USERNAME_ATTRIBUTE="uid" \
    -e TOKENFLASH_CAS_FULL_NAME_ATTRIBUTE="displayName" \
    tokenflash/tokenflash
```

!!! note

    CAS 서버가 사설 CA 또는 사내 CA에서 발급한 인증서를 사용한다면 [신뢰할 수 있는 CA 추가](../installation/installation.md#additional-trusted-cas)에서 TokenFlash 컨테이너에 CA 인증서를 마운트하는 방법을 확인하세요.
