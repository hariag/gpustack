---
translation_status: translated
---

# 故障排查 { #troubleshooting }

## 查看 TokenFlash 日志 { #view-tokenflash-logs }

默认配置下，可通过以下命令查看 TokenFlash 日志：
```bash
docker logs -f tokenflash
```

## 启用调试模式 { #enable-debug-mode }

运行 TokenFlash 时，可通过 `--debug` 参数启用 `DEBUG` 模式：
```bash
export TOKENFLASH_DEBUG=true
# tokenflash start --debug
```

也可在运行期间，在 **服务端容器**内执行以下命令启用 TokenFlash 调试模式：
```bash
tokenflash reload-config --set debug=true
```

`--debug` 启用详细日志，不会启动 Python 内存分配追踪。如需分析内存，请在启动 TokenFlash 前设置 `TOKENFLASH_DEBUG_ENABLE_TRACEMALLOC=true`。该设置默认为 `false`，独立于 `--debug`，修改后需要重启。内存追踪会增加 CPU 和内存开销，建议在排查内存问题时启用。

## 配置日志级别 { #configure-log-level }

日志级别端点要求身份认证。

可在运行期间，在 **服务端容器**内执行以下命令配置 TokenFlash服务端的日志级别。使用管理员 API key 进行身份认证：
通过 `TOKENFLASH_API_KEY` 传入管理员密钥。如果系统设置已指定日志级别，请在设置中修改。临时覆盖请求此时会返回 HTTP 409。

```bash
curl -fsS -X PUT http://localhost/debug/log_level \
    -H "Authorization: Bearer ${TOKENFLASH_API_KEY:?}" \
    -d "debug"
```

TokenFlash工作节点同样适用。使用本地工作节点token 进行身份认证（默认路径为 `/var/lib/tokenflash/worker_token`）：
```bash
curl -fsS -X PUT http://localhost:10150/debug/log_level \
    -H "Authorization: Bearer $(cat /var/lib/tokenflash/worker_token)" \
    -d "debug"
```

可用的日志级别为：`trace`、`debug`、`info`、`warning`、`error`、`critical`。

## 重置管理员密码 { #reset-admin-password }

如果忘记管理员密码，可在 **服务端容器**内执行以下命令重置：
```bash
tokenflash reset-admin-password
```

如果启动 TokenFlash 时通过 `--port` 修改了默认端口，请使用 `--server-url` 参数指定 TokenFlash URL。此命令必须在服务端本机运行，并通过 `localhost` 访问：
```bash
tokenflash reset-admin-password --server-url http://localhost:9090
```

## 协助诊断加速器检测 { #assist-in-accelerators-detection-diagnosis }

如果[安装](./installation/requirements.md)后工作节点未检测到设备，请在该节点的容器内运行以下命令。

```bash
TOKENFLASH_RUNTIME_LOG_LEVEL=debug TOKENFLASH_RUNTIME_LOG_EXCEPTION=1 tokenflash-runtime detect --format json
```

联系[范特科技](https://www.fanttec.com/)前，请从诊断结果中移除密钥和敏感数据。

## 协助诊断模型部署 { #assist-in-model-deployment-diagnosis }

在工作节点容器中，将 `MODEL_INSTANCE_NAME` 设为异常模型实例的名称，再检查实例状态。

```bash
tokenflash-runtime inspect "$MODEL_INSTANCE_NAME"
```

联系[范特科技](https://www.fanttec.com/)前，请从诊断结果中移除密钥和敏感数据。

## 隧道模式的工作节点在同一地址重新注册后一直不可达 { #tunnel-worker-stays-unreachable-after-re-registering-on-the-same-address }

处于[隧道代理模式](user-guide/cluster-management.md#tunnel-mode-worker-behind-a-firewall-or-nat)的工作节点被移除后，在同一台机器上以相同的 `--worker-ip` 重新注册，会显示 `Not Ready` 并附带以下消息：

```text
Server cannot access the worker's health check endpoint at http://<advertise_address>:<port>/healthz.
Please verify the port requirements in the documentation
```

心跳仍然正常，工作节点会一直处于该状态，直到服务端重启。

服务端日志每隔几秒会在 `tokenflash.websocket_proxy.message_server` 记录原因：

```text
[Server] Rejecting client <worker-uuid> claiming CIDRs owned by another client: <ip>/32 (owner <other-worker-uuid>)
```

每个地址同一时间只能由一条隧道提供服务。前一个工作节点仍持有 `<ip>` 的声明：要么它的记录被删除时进程仍在运行，要么它的隧道处于半开状态（在 NAT 后被断开而服务端没有察觉），从未报告断开。`owner` id 是持有该声明的工作节点的 `worker_uuid`；在多服务端集群中，请在该工作节点所连接的服务端上执行下一步。

1. 通过 `worker_uuid` 找到持有者。如果它仍在列表中，请在 UI 中移除它。移除工作节点会在每台服务端上释放其隧道，并在其进程仍在运行时关闭该进程的隧道。
2. 如果持有者已不在列表中，说明它的隧道处于半开状态。具备隧道存活检查的服务端会在隧道静默超过读取超时后回收它；否则请重启服务端。
3. 被拒绝的工作节点会自行重连并变为 `Ready`。无需重启工作节点。

其他原因的拒绝会以不同的措辞记录，含义也不同：

```text
[Server] Rejecting client <worker-uuid> with invalid claims: [...]
[Server] Rejecting client <worker-uuid> claiming CIDRs outside its addresses: [...]
[Server] Rejecting client <worker-uuid>: its worker is no longer registered
```

前两种是工作节点宣告了它无权提供服务的地址或 socket 路径，通常指向错误的 `--worker-ip` 或被修改过的客户端。第三种是记录已被删除的工作节点：它的进程会不断重连并被拒绝，直到重新注册。

早于这些消息的版本把以上所有情况都记录为 `Rejecting client <worker-uuid> with out-of-policy claims: [...]`，且不指明持有者。在这种情况下，重启服务端以清除过期声明，或使用不同的 `--worker-ip` 重新注册工作节点。

## 无法保存 Kubernetes 集群设置 { #kubernetes-cluster-settings-cannot-be-saved }

旧版 `Kubernetes` 集群可能缺少保留卷记录。客户端提交空的卷配置时，会看到以下提示。

```text
The first k8s_options.volumeMounts entry is reserved for the tokenflash data dir (/var/lib/tokenflash) and is required. Send back the entry the cluster already carries, or omit k8s_options entirely to leave the stored options unchanged.
```

1. 编辑集群，打开**高级 → 卷挂载**，展开 `tokenflash-data-dir`。容器路径固定为 `/var/lib/tokenflash`。
2. 核对每个工作节点实际使用的数据目录，再填写主机路径。已有自定义路径请保留。各节点路径不一致时，请先解决差异。保存表单不会移动数据。
3. 保存后重新打开集群，核对命名空间、其他挂载和设备设置。若需更新工作节点，请先阅读重新注册提示。

通过 API 提交 `k8s_options` 时，`volumeMounts` 的第一项必须是保留卷。`PUT` 会替换整个配置对象，请先读取集群并保留其他设置。若不修改这些设置，可省略该字段。参见[卷挂载](user-guide/cluster-management.md#kubernetes-cluster-options)。
