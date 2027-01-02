# 클라우드 인증 정보 관리 { #cloud-credential-management }

TokenFlash는 외부 클라우드 공급자와 안전하게 연결할 수 있도록 클라우드 인증 정보를 관리합니다. 여기에는 공급자 정보, 키, API 접근에 필요한 옵션이 포함됩니다.

## 지원 공급자 { #supported-providers }

`DigitalOcean` 및 `SHUIHUA FUTURE`를 지원합니다.

## 클라우드 인증 정보 생성 { #create-cloud-credential }

1. **클라우드 자격 증명** 페이지로 이동합니다.
2. `Add Cloud Credential` 드롭다운 목록을 클릭하고 공급자를 선택합니다.
3. 다음 정보를 입력합니다.

   - **이름**에는 다른 인증 정보와 중복되지 않는 이름을 입력합니다.
   - 두 공급자 모두 인증에는 아래에 안내한 시크릿 값 하나만 필요합니다.
     - `DigitalOcean`의 `Access Token`에는 DigitalOcean의 `Applications & API` 페이지에서 생성한 API 토큰을 입력합니다. 전용 토큰을 만들고 사용할 API에 필요한 권한만 부여하세요. 워커를 삭제하려면 연결된 리소스를 삭제할 권한도 필요합니다. 자동 프로비저닝을 사용하기 전에 [DigitalOcean API 문서](https://docs.digitalocean.com/products/droplets/reference/api/droplets/)를 확인하세요.
     - `SHUIHUA FUTURE`의 **API 키**에는 [Shuihua 콘솔](https://hub.do.top/cn/signin)에서 생성한 `amp_live_` 접두사의 키를 입력합니다.
   - **설명**에는 클라우드 인증 정보에 대한 추가 설명을 입력합니다.

4. **저장** 버튼을 클릭합니다.

## 클라우드 인증 정보 업데이트 { #update-cloud-credential }

1. **클라우드 자격 증명** 페이지로 이동합니다.
2. 편집할 인증 정보를 찾습니다.
3. **편집** 버튼을 클릭합니다.
4. 필요에 따라 **이름**, `Access Token`, **설명** 값을 변경합니다.
5. **저장** 버튼을 클릭합니다.

## 클라우드 인증 정보 삭제 { #delete-cloud-credential }

1. **클라우드 자격 증명** 페이지로 이동합니다.
2. 삭제할 인증 정보를 찾습니다.
3. 작업 열에서 더 보기(…) 버튼을 클릭한 후 **삭제**를 선택합니다.
4. 삭제를 확인합니다.
