---
translation_status: translated
---

# トラブルシューティング { #troubleshooting }

## TokenFlash ログの表示 { #view-tokenflash-logs }

デフォルトの構成では、次のコマンドで TokenFlash のログを確認できます。

```bash
docker logs -f tokenflash
```

## デバッグモードの有効化 { #enable-debug-mode }

TokenFlash の実行時に `--debug` フラグを指定すると、`DEBUG` モードを有効にできます。

```bash
export TOKENFLASH_DEBUG=true
# tokenflash start --debug
```

**サーバーコンテナー**内で次のコマンドを実行すると、実行中の TokenFlash でもデバッグモードを有効にできます。

```bash
tokenflash reload-config --set debug=true
```

`--debug` は詳細ログを有効にしますが、Python のメモリ割り当て追跡は開始しません。メモリプロファイリングを有効にするには、TokenFlash の起動前に `TOKENFLASH_DEBUG_ENABLE_TRACEMALLOC=true` を設定してください。既定値は `false` で、`--debug` とは独立しており、変更後は再起動が必要です。追跡には CPU とメモリの追加負荷がかかるため、メモリ使用量を調査するときに有効にしてください。

## ログレベルの設定 { #configure-log-level }

ログレベルのエンドポイントには認証が必要です。

**サーバーコンテナー**内で次のコマンドを実行すると、TokenFlash サーバーのログレベルを実行時に変更できます。管理者 API キーで認証してください。

管理者キーは `TOKENFLASH_API_KEY` で渡します。システム設定でログレベルを指定している場合は、設定画面で変更してください。この場合、一時的な変更を要求すると HTTP 409 が返ります。

```bash
curl -fsS -X PUT http://localhost/debug/log_level \
    -H "Authorization: Bearer ${TOKENFLASH_API_KEY:?}" \
    -d "debug"
```

TokenFlash ワーカーでも同様です。ローカルのワーカートークン（デフォルトは `/var/lib/tokenflash/worker_token`）で認証してください。

```bash
curl -fsS -X PUT http://localhost:10150/debug/log_level \
    -H "Authorization: Bearer $(cat /var/lib/tokenflash/worker_token)" \
    -d "debug"
```

使用可能なログレベルは `trace`、`debug`、`info`、`warning`、`error`、`critical` です。

## 管理者パスワードのリセット { #reset-admin-password }

管理者パスワードを忘れた場合は、**サーバーコンテナー**内で次のコマンドを実行してリセットできます。

```bash
tokenflash reset-admin-password
```

TokenFlash の起動時に `--port` でデフォルトのポートを変更した場合は、`--server-url` パラメーターで TokenFlash の URL を指定します。サーバー上でローカルに実行し、`localhost` 経由でアクセスする必要があります。

```bash
tokenflash reset-admin-password --server-url http://localhost:9090
```

## アクセラレーター検出の診断への協力 { #assist-in-accelerators-detection-diagnosis }

[インストール](./installation/requirements.md)後にワーカーがデバイスを検出できない場合、該当するワーカーのコンテナーで次のコマンドを実行します。

```bash
TOKENFLASH_RUNTIME_LOG_LEVEL=debug TOKENFLASH_RUNTIME_LOG_EXCEPTION=1 tokenflash-runtime detect --format json
```

[范特科技](https://www.fanttec.com/)に問い合わせる前に、診断結果から認証情報と機密データを削除してください。

## モデルデプロイの診断への協力 { #assist-in-model-deployment-diagnosis }

ワーカーのコンテナーで、問題が発生したモデルインスタンスの名前を `MODEL_INSTANCE_NAME` に設定し、状態を調べます。

```bash
tokenflash-runtime inspect "$MODEL_INSTANCE_NAME"
```

[范特科技](https://www.fanttec.com/)に問い合わせる前に、診断結果から認証情報と機密データを削除してください。

## 同じアドレスで再登録したワーカーにトンネル経由で接続できない { #tunnel-worker-stays-unreachable-after-re-registering-on-the-same-address }

[トンネルプロキシモード](user-guide/cluster-management.md#tunnel-mode-worker-behind-a-firewall-or-nat)のワーカーを削除し、同じマシンで同じ `--worker-ip` を指定して再登録したところ、状態が `Not Ready` になり、次のメッセージが表示されます。

```text
Server cannot access the worker's health check endpoint at http://<advertise_address>:<port>/healthz.
Please verify the port requirements in the documentation
```

ハートビートは正常でも、トンネルの接続は拒否され続けます。サーバーでは、`tokenflash.websocket_proxy.message_server` が数秒ごとに次のログを出力します。

```text
[Server] Rejecting client <worker-uuid> claiming CIDRs owned by another client: <ip>/32 (owner <other-worker-uuid>)
```

1 つのアドレスに同時に接続できるトンネルは 1 本だけです。以前のワーカーがまだ `<ip>` を使用している可能性があります。登録を削除した後もプロセスが動作している場合や、NAT の内側で発生した切断をサーバーが検知できず、トンネルが半開状態のまま残っている場合に発生します。`owner` の値は、そのアドレスを使用しているワーカーの `worker_uuid` です。サーバーが複数ある場合は、そのワーカーの接続先で以下の操作を行ってください。

1. `worker_uuid` で該当するワーカーを特定します。一覧に残っている場合は、古い登録であることを確認してからコンソールで削除します。すべてのサーバーでそのワーカーのトンネルが解放され、実行中のプロセスが使用していたトンネルも閉じます。
2. 一覧にない場合は、半開状態のトンネルが残っています。接続監視機能があるサーバーは、読み取りタイムアウトの間に通信がなければトンネルを自動的に解放します。監視機能がない場合は、影響範囲を確認してからサーバーを再起動します。
3. 再登録したワーカーは自動的に再接続し、`Ready` に戻ります。ワーカーの再起動は不要です。

以下のメッセージは別の原因で接続が拒否されたことを示します。

```text
[Server] Rejecting client <worker-uuid> with invalid claims: [...]
[Server] Rejecting client <worker-uuid> claiming CIDRs outside its addresses: [...]
[Server] Rejecting client <worker-uuid>: its worker is no longer registered
```

最初の 2 件は、ワーカーが許可されていないアドレスやソケットパスを通知した場合に記録されます。`--worker-ip` の設定とクライアントの変更内容を確認してください。3 件目は、登録を削除したワーカーのプロセスが再接続を試みている場合です。再登録するまで接続は拒否されます。

古いリリースでは、いずれの場合も `Rejecting client <worker-uuid> with out-of-policy claims: [...]` と記録され、アドレスを使用中のワーカーは表示されません。サーバーを再起動して以前の割り当てを解除するか、別の `--worker-ip` を指定してワーカーを再登録してください。

## Kubernetes クラスターの設定を保存できない { #kubernetes-cluster-settings-cannot-be-saved }

以前のバージョンで作成した `Kubernetes` クラスターでは、予約済みボリュームが記録されていない場合があります。空のボリューム設定を送信すると、次のエラーが表示されます。

```text
The first k8s_options.volumeMounts entry is reserved for the tokenflash data dir (/var/lib/tokenflash) and is required. Send back the entry the cluster already carries, or omit k8s_options entirely to leave the stored options unchanged.
```

1. クラスターの編集画面で **詳細設定 → ボリュームマウント** を開き、`tokenflash-data-dir` を展開します。コンテナーパスは `/var/lib/tokenflash` のままにします。
2. 各ワーカーで実際に使用しているデータディレクトリを確認し、ホストパスを入力します。独自のパスはそのまま使用します。ノードごとに異なる場合は、保存する前に差異を解消してください。保存してもデータは移動しません。
3. 保存後に編集画面を開き直し、名前空間、ほかのマウント、デバイス設定を照合します。ワーカーの更新が必要な場合は、再登録に関する案内を確認します。

API で `k8s_options` を送信する場合は、`volumeMounts` の先頭に予約済みボリュームを指定します。`PUT` は設定オブジェクト全体を置き換えるため、先にクラスターの設定を取得してほかの項目を保持してください。変更しない場合はこのフィールドを省略します。[ボリュームマウント](user-guide/cluster-management.md#kubernetes-cluster-options)も参照してください。
