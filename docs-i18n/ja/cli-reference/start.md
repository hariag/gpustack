---
translation_status: translated
hide:
  - toc
---

# tokenflash start { #tokenflash-start }

TokenFlashのサーバーまたはワーカーを起動します。

```bash
tokenflash start [OPTIONS]
```

!!! note "コンテナーの起動引数"

    `TOKENFLASH_IMAGE` には使用するイメージの完全な参照を設定します。イメージ名の前に Docker のオプションを、後に `tokenflash start` の引数を指定します。Kubernetes では、後者をコンテナーの `args` フィールドに指定します。

        docker run [docker options] "$TOKENFLASH_IMAGE" <start-args>

## 設定 { #configurations }

### 共通オプション { #common-options }

| <div style="width:180px">フラグ</div>         | <div style="width:100px">デフォルト</div> | 説明 |
|---------------------------------------------|----------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `--advertise-address` 値                 | （空）                                | 外部アクセス向けに公開するIPアドレス。<br/>未設定の場合、適切なローカルIPアドレスを自動検出します。 |
| `--config-file` 値                       | （空）                                | YAML設定ファイルのパス。 |
| `-d` 値, `--debug` 値                 | `False`                                | デバッグモードを有効にします。短いフラグ-dはPowerShellのCommonParameters用に予約されているため、Windowsでは使用できません。 |
| `--data-dir` 値                          | （空）                                | データを保存するディレクトリー。デフォルトはOSによって異なります。 |
| `--cache-dir` 値                         | （空）                                | キャッシュ（モデルファイルなど）を保存するディレクトリー。デフォルトは`<data-dir>/cache`です。 |
| `--huggingface-token` 値                 | （空）                                | Hugging Face Hubへの認証に使用するユーザーアクセストークン。`HF_TOKEN`環境変数でも設定できます。 |
| `--insecure-tls`                            | `False`                                | TokenFlash自身のHTTPS接続（ワーカーからサーバー、サーバーから外部認証IdP）のTLS検証を省略します。他の方法でサーバー証明書を検証できない、信頼済みネットワーク向けです。 |
| `--bin-dir` 値                           | （空）                                | 追加バイナリー（バージョン別のバックエンド実行ファイルなど）を保存するディレクトリー。 |
| `--pipx-path` 値                         | （空）                                | バージョン別のバックエンドをインストールするためのpipx実行ファイルのパス。 |
| `--system-default-container-registry` 値 | `docker.io`                            | TokenFlashがシステム用および推論用イメージを取得するデフォルトのコンテナーレジストリー。<br/>TokenFlashの業務用イメージはすべて`tokenflash`名前空間に配置してください。多階層の名前空間が必要な場合も、`awesome.com/amazing-group/amazing-subgroup/tokenflash`のように最終階層を`tokenflash`にします。このフラグ（またはサーバー/ワーカーの設定キー`system_default_container_registry`、環境変数`TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY`）には、`awesome.com/amazing-group/amazing-subgroup`のように親のパスを指定してください。<br/>デフォルトのTokenFlashワーカー、ランナー、ランタイムイメージを別の名前空間に移すには、サーバー/ワーカーの設定キー`container_namespace`を設定してください。`--image-repo`と`--benchmark-image-repo`は、リポジトリー個別の上書きに使用します。 |
| `--container-namespace` 値               | （空）                                | TokenFlash のワーカー、ランナー、ランタイム、ベンチマーク、キャッシュサービスイメージのデフォルト名前空間。`container_namespace` 設定キーまたは `TOKENFLASH_CONTAINER_NAMESPACE` 環境変数でも設定できます。 |
| `--image-repo` 値                        | `tokenflash/tokenflash`                    | TokenFlashコンテナーのデフォルトのイメージリポジトリーを上書きします。値にタグを含めないでください。TokenFlashがバージョンタグを自動で付加します。<br/>イメージ`tokenflash/tokenflash:<tag>`が`tokenflash`名前空間の外（例：`awesome.com/amazing-group/amazing-subgroup/tokenflash-ai/tokenflash:<tag>`）にある場合、まず`--system-default-container-registry=awesome.com/amazing-group/amazing-subgroup`で親の名前空間を含むレジストリーを指定し、次にこのフラグ（またはサーバー/ワーカーの設定キー`image_repo`、環境変数`TOKENFLASH_IMAGE_REPO`）を`tokenflash-ai/tokenflash`に設定してください。 |
| `--image-name-override` 値 | （空） | タグまたはダイジェストを含むコンテナーイメージの完全な参照です。同じ設定階層のリポジトリ名より優先されます。 |
| `--gateway-mode` 値                      | `auto`                                 | ゲートウェイの動作モード。選択肢はembedded、in-cluster、external、disabled、auto（デフォルト）です。 |
| `--gateway-kubeconfig` 値                | （空）                                | ゲートウェイ用kubeconfigファイルのパス。gateway-modeがexternalの場合のみ有効です。 |
| `--gateway-namespace` 値                 | `higress-system`                       | ゲートウェイコンポーネントをデプロイする名前空間。 |
| `--trusted-proxy-cidrs` 値               | (empty)                                | ゲートウェイ前方にデプロイされたプロキシの CIDR ネットワーク(複数回指定可)。クライアント IP の解決では、これらのプロキシを通じて `X-Forwarded-For` を右からたどります。未設定の場合はゲートウェイ自身が観測したアドレスのみが使用され、クライアントが送る転送ヘッダーで送信元アドレスを偽装することはできません。前方のプロキシが自身で `X-Forwarded-For` を追加する場合にのみ設定してください。 |
| `--service-discovery-name` 値            | （空）                                | DNS上のサービスディスカバリーサービス名。サービスディスカバリーを使用してKubernetesにデプロイする場合のみ有効です。 |
| `--namespace` 値                         | （空）                                | TokenFlashがゲートウェイのルーティングルールとモデルインスタンスをデプロイするKubernetes名前空間。 |
| `--disable-tracing` | `False` | TokenFlash が管理するトレースのエクスポートと組み込み Tempo を無効にします。 |
| `--trace-otlp-endpoint` value | (空) | トレースを外部レシーバーにエクスポートするための OTLP/gRPC の `host:port`。設定すると組み込み Tempo に代わって使用されます。 |
| `--log-otlp-endpoint` value | (空) | 構造化ログの収集とエクスポートを有効にする完全な OTLP/HTTP ログ URL。例は `http://<collector-host>:4318/v1/logs` です。 |

### サーバーオプション { #server-options }

| <div style="width:180px">フラグ</div>              | <div style="width:100px">デフォルト</div>           | 説明 |
|--------------------------------------------------|--------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `--port` 値                                   | `80`                                             | サーバーがバインドするポート。 |
| `-t` 値, `--token` 値                          | （空）                                              | サーバーのみの新規インストールでは、トークンを指定すると組み込みの `Default Cluster` が作成されます。`--enable-worker` 使用時にトークンを省略すると、サーバーが生成し、組み込みワーカーも同じトークンを使います。既存のトークンは保持され、有効な値が `<data-dir>/token` に書き込まれます。 |
| `--tls-port` 値                               | `443`                                            | TLSサーバーがバインドするポート。 |
| `--api-port` 値                               | `30080`                                          | TokenFlash APIサーバーがバインドするポート。 |
| `--proxy-port` 値                             | `30079`                                          | TokenFlashプロキシサーバーがバインドするポート。 |
| `--database-port` 値                          | `5432`                                           | 組み込みPostgreSQLデータベースのポート。 |
| `--metrics-port` 値                           | `10161`                                          | サーバーメトリクスを公開するポート。 |
| `--metrics-listen-address` 値 | `0.0.0.0` | サーバーとワーカーがメトリクスを公開する IP アドレスです。アクセス元を監視用ネットワークに制限してください。 |
| `--disable-metrics`                              | `False`                                          | サーバーメトリクスを無効にします。 |
| `--trace-ingest-port` 値                          | `30082`                                          | 認証済みのワーカーからトレースを受信する trace-ingest プロセスの内部 HTTP ポートです。 |
| `--usage-ingest-port` 値 | `30081` | ゲートウェイから使用量の報告を受け取るサービスの待ち受けポートです。 |
| `--usage-ingest-address` 値 | （空） | 使用量の報告先を `host:port` 形式で指定します。省略すると、組み込みゲートウェイはローカルの収集サービスに、それ以外の構成では API サーバーに送信します。 |
| `--gateway-watch-isolation` 値 | `auto` | サーバーの `/v2` API への GET リクエストを推論用 Wasm フィルターの対象から外し、長時間の監視で古い Wasm インスタンスが残るのを防ぎます。`auto` では Higress 2.2.8 以降で分離が有効になります。`on` または `off` で明示的に切り替えられます。 |
| `--disable-usage-ingest` | `False` | 専用の収集サービスを経由せず、使用量を API サーバーに直接報告します。 |
| `--disable-worker`                               | （空）                                          | （非推奨）TokenFlashサーバーの組み込みワーカーを無効にします。新規インストールでは、デフォルトで組み込みワーカーは存在しません。必要な場合は'--enable-worker'で有効にしてください。どちらのフラグも設定されていない場合、後方互換性のため、v2.0.1より前の既存インストールでは組み込みワーカーがデフォルトで有効になります。 |
| `--enable-worker`                                | `False`                                          | TokenFlashサーバーの組み込みワーカーを有効にします。 |
| `--bootstrap-password` 値                     | 自動生成。                                  | デフォルトの管理者ユーザーの初期パスワード。 |
| `--jwt-token-expire-minutes` 値 | `120` | Web UI の各セッショントークンとその Cookie の有効期間（分、1〜525600）。使用中のセッションは有効期限前に更新できます。 次の環境変数でも設定できます `TOKENFLASH_JWT_TOKEN_EXPIRE_MINUTES`. |
| `--log-stream-timeout-seconds` 値 | `TOKENFLASH_PROXY_TIMEOUT_SECONDS` (デフォルトは `1800`) | ワーカーへのリアルタイムログリクエストの合計時間上限（秒）。モデルインスタンス、ベンチマーク、KV Cache に適用されます。`0` を指定すると合計時間の上限が無効になりますが、出力のないアイドルストリームは引き続き `TOKENFLASH_PROXY_TIMEOUT_SECONDS`（デフォルトは `1800`）でタイムアウトします。 次の環境変数でも設定できます `TOKENFLASH_LOG_STREAM_TIMEOUT_SECONDS`. |
| `--database-url` 値                           | 組み込みPostgreSQL。                             | データベースのURL。PostgreSQL 13.0+、MySQL 8.0.36+、およびopenGauss（postgresql://スキーム）やOceanBase（mysql://スキーム）などの互換データベースをサポートします。例：postgresql://username:password@host:port/dbnameまたはmysql://username:password@host:port/dbname |
| `--redis-url` 値                              | None                                             | 共有された高速な状態を必要とする機能（LBプラグインの共有状態バックエンド）で使用する外部RedisのURL。形式：`redis://host[:port][/db]`。認証情報はゲートウェイCRに保存されてしまうため受け付けません。TLS（`rediss://`）はサポートしていません。 |
| `--ssl-keyfile` 値                            | （空）                                          | SSLキーファイルのパス。 |
| `--ssl-certfile` 値                           | （空）                                          | SSL証明書ファイルのパス。 |
| `--ssl-ca-certfile` 値                        | （空）                                          | ワーカーがTokenFlashサーバーを検証するために使用するPEM形式のCAバンドルのパス。サーバー証明書がプライベートCAで署名されている場合に必要です。 |
| `--force-auth-localhost`                         | （未設定）                                          | （非推奨、効果なし）localhostからの呼び出しも常に認証されます。後方互換性のために残されており、将来のリリースで削除されます。 |
| `--scheduler-validation` | （未設定） | すべてのデプロイで[エンジンの互換性チェック](../environment-variables.md#engine-compatibility-checks)に `strict` または `warn` を適用します。モデルやロールの設定を使用する場合は未設定にします。 |
| `--disable-update-check`                         | `False`                                          | 更新チェックを無効にします。 |
| `--ota-server-url` 値 | （空） | 公式ソース用の OTA ミラーのベース URL です。未設定の場合、リモート更新は無効です。同梱のコンテンツはオフラインで利用できます。 |
| `--disable-openapi-docs`                         | `False`                                          | 自動生成されるOpenAPIドキュメントのエンドポイント（/docsのSwagger UI、/redocのReDoc、/openapi.jsonの未加工の仕様）を無効にします。 |
| `--model-catalog-file` 値                     | （空）                                          | モデルカタログファイルのパスまたはURL。 |
| `--enable-cors`                                  | `False`                                          | サーバーでCross-Origin Resource Sharing（CORS）を有効にします。 |
| `--allow-credentials`                            | `False`                                          | クロスオリジンリクエストでCookieと認証情報を許可します。 |
| `--allow-origins` 値                          | `["*"]`                                          | クロスオリジンリクエストで許可するオリジン。複数のオリジンを指定する場合はフラグを繰り返します。例：`--allow-origins https://example.com --allow-origins https://api.example.com` |
| `--allow-methods` 値                          | `["GET", "POST"]`                                | クロスオリジンリクエストで許可するHTTPメソッド。複数のメソッドを指定する場合はフラグを繰り返します。例：`--allow-methods GET --allow-methods POST` |
| `--allow-headers` 値                          | `["Authorization", "Content-Type", "X-API-Key"]` | クロスオリジンリクエストで許可するHTTPリクエストヘッダー。複数のヘッダーを指定する場合はフラグを繰り返します。例：`--allow-headers Authorization --allow-headers X-API-Key --allow-headers Content-Type` |
| `--oidc-issuer` 値                            | （空）                                          | OpenID Connectの発行者URL。 |
| `--oidc-client-id` 値                         | （空）                                          | OpenID ConnectのクライアントID。 |
| `--oidc-client-secret` 値                     | （空）                                          | OpenID Connectのクライアントシークレット。 |
| `--oidc-redirect-uri` 値                      | （空）                                          | OIDCアプリケーションに設定したリダイレクトURI。`<server-url>/auth/oidc/callback`に設定する必要があります。 |
| `--external-auth-post-logout-redirect-key` 値 | （空）                                          | 各IdPのログアウト後リダイレクトに使用する共通のパラメーター名。OIDCとSAMLの両方に適用されます。 |
| `--oidc-pkce`                                    | `False`                                          | OIDC ログインで `S256` 方式の PKCE を有効にします。 |
| `--oidc-skip-userinfo`                           | `False`                                          | OIDCのuserinfo_endpointへのリクエストを省略し、代わりにヘッダーから直接解析を試みます。 |
| `--oidc-use-userinfo`                            | （空）                                          | ［非推奨］認証後にUserInfoエンドポイントを使用してユーザー情報を取得します。 |
| `--saml-idp-server-url` 値                    | （空）                                          | SAML Identity ProviderのサーバーURL。 |
| `--saml-idp-entity-id` 値                     | （空）                                          | SAML Identity ProviderのエンティティーID。 |
| `--saml-idp-x509-cert` 値                     | （空）                                          | SAML Identity ProviderのX.509証明書。 |
| `--saml-sp-entity-id` 値                      | （空）                                          | SAML Service ProviderのエンティティーID。 |
| `--saml-sp-acs-url` 値                        | （空）                                          | SAML Service ProviderのAssertion Consumer Service URL。`<server-url>/auth/saml/callback`に設定する必要があります。 |
| `--saml-sp-x509-cert` 値                      | （空）                                          | SAML Service ProviderのX.509証明書。 |
| `--saml-sp-private-key` 値                    | （空）                                          | SAML Service Providerの秘密鍵。 |
| `--saml-idp-logout-url` 値                    | （空）                                          | SAML Identity ProviderのSingle LogoutエンドポイントURL。 |
| `--saml-sp-slo-url` 値                        | （空）                                          | SAML Service ProviderのSingle Logout ServiceコールバックURL（例：`<server-url>/auth/saml/logout/callback`）。 |
| `--saml-security` 値                          | （空）                                          | JSON形式のSAMLセキュリティー設定。 |
| `--cas-server-url` 値                         | （空）                                          | CAS（Central Authentication Service）サーバーのベースURL（例：`https://cas.example.com/cas`）。これを設定するとCASログインが有効になり、`--cas-callback-url`または`--server-external-url`の設定が必要です。 |
| `--cas-callback-url` 値                       | （空）                                          | CASサーバーに登録したCASコールバックURL。CASを有効にする場合、`--server-external-url`を設定していない限り必須です（`--server-external-url`を設定している場合は`<server-external-url>/auth/cas/callback`を使用します）。 |
| `--cas-validate-endpoint` 値                  | `/p3/serviceValidate`                            | `--cas-server-url`を基準とするCASチケット検証エンドポイント。CAS 3.0より前のサーバーでは`/serviceValidate`を使用してください（属性はサポートされません）。 |
| `--cas-username-attribute` 値                 | （空）                                          | TokenFlashのユーザー名に使用するCAS XML属性名。未設定の場合はCASの`cas:user`要素を使用します。 |
| `--cas-full-name-attribute` 値                | （空）                                          | ユーザーの氏名に使用するCAS XML属性名。 |
| `--cas-avatar-attribute` 値                   | （空）                                          | ユーザーのアバターURLに使用するCAS XML属性名。 |
| `--external-auth-provider-name` 値            | （空）                                          | ログインページのSSOボタンに表示するIDプロバイダー名（例：`Okta`）。未設定の場合はプロトコル名（OIDC/SAML/CAS）を使用します。 |
| `--external-auth-name` 値                     | （空）                                          | 外部認証のユーザー情報をユーザー名に対応付けるマッピング（例：preferred_username）。 |
| `--external-auth-full-name` 値                | （空）                                          | 外部認証のユーザー情報をユーザーの氏名に対応付けるマッピング。`name`や`firstName+lastName`のように複数の要素を組み合わせることができます。 |
| `--external-auth-avatar-url` 値               | （空）                                          | 外部認証のユーザー情報をユーザーのアバターURLに対応付けるマッピング。 |
| `--external-auth-default-inactive`               | `False`                                          | 新規ユーザーをデフォルトで無効にする場合はTrue。 |
| `--external-auth-insecure-skip-tls-verify`       | `False`                                          | 外部認証IdPとのハンドシェイク（OIDC/CAS）のTLS検証を省略します。自己署名IdPに対するテスト専用です。本番環境では使用しないでください。 |
| `--server-external-url` 値                    | （空）                                          | ワーカー登録に使用するサーバーの外部URL。クラウドプロバイダー経由でワーカーをプロビジョニングする場合に必要で、ワーカーがサーバーに正しく接続できるようにします。 |
| `--trusted-hosts` 値                          | （空）                                          | リバースプロキシ経由で受け取る`X-Forwarded-Host`ヘッダーの許可リスト。未設定の場合は`--server-external-url`から導出します。両方が未設定の場合、デフォルトの`*`によりすべてのホストを信頼します（信頼できるプロキシ経由でのみサーバーに到達できる場合を除き、推奨しません）。 |
| `--saml-sp-attribute-prefix` 値               | （空）                                          | SAML Service Providerの属性プレフィックス。--external-auth-\*で指定した属性を取得する際に使用します。 |
| `--gateway-concurrency` 値                    | `16`                                             | 組み込みゲートウェイの同時接続数。 |
| `--disable-builtin-observability`                | `False`                                          | 組み込みGrafanaおよびPrometheusサービスを無効にします。 |
| `--trace-query-url` value | (空) | デプロイの詳細画面から Tempo に問い合わせるための HTTP(S) ベース URL。 |
| `--log-query-url` 値 | （空） | `/v2/system/logs` およびプラットフォーム診断ツール経由でエクスポート済みシステムログを検索するための Loki の HTTP(S) ベース URL。HTTPS 認証には `TOKENFLASH_LOG_QUERY_AUTHORIZATION` を設定します。 |
| `--log-query-ca-file` 値 | （空） | HTTPS での Loki クエリーに使用するカスタム CA バンドルのパス（`--log-query-url` は `https://` である必要があります）。 |
| `--builtin-prometheus-port` 値                | `19090`                                          | 組み込みPrometheusサービスのポート。 |
| `--builtin-grafana-port` 値                   | `13000`                                          | 組み込みGrafanaサービスのポート。 |
| `--prometheus-url` 値                         | （空）                                          | クエリー先となる外部PrometheusのベースURL。未設定の場合、有効になっていれば組み込みPrometheusを使用します。可観測性を独自のスタックに委譲する構成でも、メトリクスに依存する機能（モデルとPDのダッシュボード、帯域幅のセルフチェック）を動作させるために設定します。 |
| `--grafana-url` 値                            | （空）                                          | ダッシュボードのリダイレクトとプロキシーに使用するGrafanaのベースURL。コンテナー内専用のホスト名ではなく、ブラウザーから到達できる必要があります。設定すると組み込みGrafanaとPrometheusは無効になります。外部Grafanaを使用する場合のみ必要です。 |
| `--grafana-worker-dashboard-uid` 値           | （空）                                          | ワーカーダッシュボードへのリダイレクトに使用するGrafanaダッシュボードUID。 |
| `--grafana-model-dashboard-uid` 値            | （空）                                          | モデルダッシュボードへのリダイレクトに使用するGrafanaダッシュボードUID。 |
| `--benchmark-archive-max-total-bytes` 値 | `0`                                              | サーバーが共有ポリシーを初期化する際に設定するベンチマークアーカイブの総容量上限（バイト）。0 は無制限です。適用中の上限はベンチマークページのアーカイブストレージから変更できます。 |
| `--benchmark-archive-retention-days` 値           | （空）                                              | 保存日数。未設定の場合はベンチマークの保存期間に従います。 |
| `--benchmark-archive-sample-step-seconds` 値      | `5`                                              | 監視グラフの要求サンプリング間隔（秒）。 |
| `--benchmark-archive-source-interval-seconds` 値  | （空）                                              | 外部 Prometheus の対象データソースの実効更新間隔（秒）。 |
| `--benchmark-archive-flush-interval-seconds` 値   | `60`                                             | チェックポイント保存間隔（秒）。終了時には最終保存を別途予約します。 |
| `--benchmark-archive-settle-seconds` 値           | `30`                                             | ベンチマーク終了後にメトリクスの確定を待つ秒数。 |
| `--benchmark-archive-max-concurrency` 値          | `2`                                              | サーバーごとの同時アーカイブ処理数。 |
| `--benchmark-archive-max-run-bytes` 値            | `268435456`                                      | 圧縮データと展開済みデータそれぞれのサイズ上限（バイト）。 |

### ワーカーオプション { #worker-options }

| <div style="width:180px">フラグ</div>      | <div style="width:100px">デフォルト</div> | 説明 |
|------------------------------------------|----------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `-t` 値, `--token` 値              | （空）                                | ワーカーでは、同じオプションで参加先クラスターの登録トークンを指定します。`Add Worker` → `Run command` から取得できます。組み込みの `Default Cluster` ではサーバーの `<data-dir>/token` からも取得できます。再起動時の再登録にもこのトークンを使用します。 |
| `-s` 値, `--server-url` 値         | （空）                                | 接続先のサーバー。 |
| `--worker-name` 値                    | （空）                                | ワーカーノード名。デフォルトではホスト名を使用します。 |
| `--worker-ip` 値                      | （空）                                | ワーカーノードのIPアドレス。デフォルトでは自動検出します。 |
| `--disable-worker-metrics`               | `False`                                | メトリクスを無効にします。 |
| `--worker-metrics-port` 値            | `10151`                                | メトリクスを公開するポート。 |
| `--worker-port` 値                    | `10150`                                | ワーカーがバインドするポート。すべてのワーカーで同じ値を使用してください。 |
| `--worker-trace-proxy-port` 値 | （自動） | ワーカーの OTLP トレースプロキシがループバックで待ち受けるポート。既定では自動割り当てされたポートを保存し、再起動時に再利用します。 (`TOKENFLASH_WORKER_TRACE_PROXY_PORT`) |
| `--service-port-range` 値             | `40000-40063`                          | 推論サービスのポート範囲。'N1-N2'形式の文字列で指定します。範囲の両端を含みます。 |
| `--ray-port-range` 値                 | `41000-41999`                          | Rayサービス（vLLMの分散デプロイで使用）のポート範囲。'N1-N2'形式の文字列で指定します。範囲の両端を含みます。 |
| `--log-dir` 値                        | （空）                                | ログを保存するディレクトリー。 |
| `--system-reserved` 値                | （空）                                | スケジューリング時にワーカー用として確保するシステムリソース（GiB単位）。デフォルトではリソースを予約しません。例：'{"ram": 2, "vram": 1}'。 |
| `--enable-hf-transfer`                   | `False`                                | ［非推奨］huggingface_hub v1.0でhf_transferのサポートが削除されたため、このフラグは効果を持ちません。現在のデフォルトのダウンローダーはhf_xetです。 |
| `--enable-hf-xet`                        | `False`                                | ［非推奨］Hugging Face Xetを使用したモデルファイルのダウンロードを有効にします。 |
| `--worker-ifname` 値                  | （空）                                | ワーカーノードのネットワークインターフェース名。デフォルトでは自動検出します。 |
| `--kv-transfer-ifname` 値                      | （空）                                | 組み込みの vLLM NIXL と SGLang NIXL のデプロイで KV 転送に使用するインターフェースです。設定例には、Linux インターフェース `ens5f0`、RDMA HCA ポート `mlx5_2:1`、カンマ区切りのデバイス一覧 `ens5f0,ens6f0` があります。[KV 転送のインターフェース](../user-guide/pd-disaggregation.md#the-kv-transfer-interface)を参照してください。 |
| `--proxy-mode` 値                     | （空）                                | モデルインスタンスへのアクセスに使用するプロキシーモード：`direct`、`worker`、`tunnel`（ワーカーがサーバーへ接続する方式。ファイアウォール/NAT配下のワーカー向け）。組み込みワーカーのデフォルトは`direct`、スタンドアロンワーカーは`worker`です。 |
| `--benchmark-image-repo` 値           | `tokenflash/benchmark-runner`            | TokenFlashベンチマークコンテナーのデフォルトのイメージリポジトリーを上書きします。`--image-repo`と異なり、この値はそのまま使用されるためタグを含めてください。<br/>イメージ`tokenflash/benchmark-runner:<tag>`が`tokenflash`名前空間の外（例：`awesome.com/amazing-group/amazing-subgroup/tokenflash-ai/benchmark-runner:<tag>`）にある場合、まず`--system-default-container-registry=awesome.com/amazing-group/amazing-subgroup`で親の名前空間を含むレジストリーを指定し、次にこのフラグ（またはワーカーの設定キー`benchmark_image_repo`、環境変数`TOKENFLASH_BENCHMARK_IMAGE_REPO`）を`tokenflash-ai/benchmark-runner:<tag>`に設定してください。 |
| `--benchmark-dir` 値                  | `<data-dir>/benchmarks`                | ベンチマーク結果を保存するディレクトリー。 |
| `--benchmark-max-duration-seconds` 値 | （空）                                | ベンチマークがタイムアウトするまでの最大時間。空の場合は無効です。 |

### 利用可能な環境変数 { #available-environment-variables }

ほとんどのコマンドラインパラメーターは、`TOKENFLASH_`プレフィックスを付け、名前を大文字にした
環境変数でも設定できます（例：`--data-dir`は`TOKENFLASH_DATA_DIR`で設定できます）。

上記のコマンドラインパラメーター以外の環境変数については、
[環境変数のドキュメント](../environment-variables.md)を参照してください。

## 設定ファイル { #config-file }

!!! warning "ゲートウェイからの使用量報告"

    サーバー、同梱の `tokenflash-token-usage` モジュール（`1.8.0`）、生成された設定を同時に更新します。独自の URL を指定する場合も、同じビルドを使用してください。報告用の認証情報は `report_header_add` にのみ設定し、`header_add` や外部認可用のヘッダーには含めないでください。バージョンが一致しないと、再試行の上限に達した後に使用量の記録が失われるおそれがあります。ロールバックする場合は、推論の受付を一時停止し、内部メトリクスのエンドポイントへのアクセス元を信頼できるサービスに制限したうえで、3 つをまとめて復元してください。

**サーバーのみを起動する場合**。サーバー上で次の YAML を `server.yaml` として保存し、`tokenflash start --config-file server.yaml` を実行します。データの保存先には、書き込み可能な永続ディレクトリを指定します。この例では、認可サービスに接続できない場合、ゲートウェイは認可が必要なリクエストを拒否します。リモートのワーカーを接続する前に、TLS または信頼できる HTTPS リバースプロキシを設定してください。

```yaml
data_dir: /var/lib/tokenflash
enable_worker: false
api_port: 30080
usage_ingest_port: 30081
gateway_watch_isolation: auto
gateway_plugin:
  tokenflash-ext-auth:
    config:
      failure_mode_allow_authenticated: false
```

**別のホストでワーカーを起動する場合**。次の YAML を `worker.yaml` として保存します。`server_url` にはワーカーから接続できる HTTPS アドレスを、`worker_name` にはワーカーごとに異なる名前を指定します。シークレット管理ツールで対象クラスターの登録トークンを環境変数 `TOKENFLASH_TOKEN` に設定し、`tokenflash start --config-file worker.yaml` を実行します。ワーカーの設定は `server.yaml` に追加しないでください。

```yaml
data_dir: /var/lib/tokenflash
server_url: https://tokenflash.example.com
worker_name: inference-worker-01
worker_port: 10150
worker_metrics_port: 10151
service_port_range: 40000-40063
proxy_mode: worker
```
