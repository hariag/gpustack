# クラウド認証情報の管理 { #cloud-credential-management }

TokenFlash はクラウド認証情報を管理し、外部クラウドプロバイダーに安全に接続できます。クラウド認証情報には、API アクセスに必要なプロバイダー情報、キー、オプションが含まれます。

## 対応プロバイダー { #supported-providers }

`DigitalOcean` と `SHUIHUA FUTURE` に対応しています。

## クラウド認証情報の作成 { #create-cloud-credential }

1. **クラウド認証情報** ページに移動します。
2. `Add Cloud Credential` ドロップダウンをクリックし、プロバイダーを選択します。
3. 次の情報を入力します。

   - **名前**：一意の認証情報名。
   - プロバイダーのシークレット。どちらのプロバイダーでも、必要な認証情報フィールドはこれだけです。
     - `DigitalOcean` — `Access Token`：DigitalOcean の `Applications & API` ページで生成した API トークン。専用のトークンを用意し、利用する API に必要な権限だけを付与します。ワーカーの削除には関連リソースの削除権限も必要です。自動プロビジョニングを有効にする前に [DigitalOcean の API リファレンス](https://docs.digitalocean.com/products/droplets/reference/api/droplets/) を確認してください。
     - `SHUIHUA FUTURE` — **API キー**：[Shuihua コンソール](https://hub.do.top/cn/signin)で作成する、`amp_live_` で始まるキー。
   - **説明**：クラウド認証情報の補足説明。

4. **保存** ボタンをクリックします。

## クラウド認証情報の更新 { #update-cloud-credential }

1. **クラウド認証情報** ページに移動します。
2. 編集する認証情報を探します。
3. **編集** ボタンをクリックします。
4. 必要に応じて **名前**、`Access Token`、**説明** を更新します。
5. **保存** ボタンをクリックします。

## クラウド認証情報の削除 { #delete-cloud-credential }

1. **クラウド認証情報** ページに移動します。
2. 削除する認証情報を探します。
3. 操作列の省略記号ボタンをクリックし、**削除** を選択します。
4. 削除を確認します。
