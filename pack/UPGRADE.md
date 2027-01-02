# TokenFlash 源码构建与离线升级

`rc1` 标记改名前的基线。构建新版时固定前后端的提交号，记录镜像摘要、Helm 版本、工具版本和数据库版本。服务端、工作节点、网关、Operator 和控制台使用同一套命名。先在隔离环境完成验收，再安排维护窗口。

## 一、准备制品

1. 前端使用同一发布批次的源码。安装锁文件指定的依赖，执行 `pnpm run check:locales`、`pnpm exec tsc --noEmit`、`pnpm test`、`pnpm build`。保存 `dist/`。
2. 后端使用 Python 3.11、uv、Helm 3 和 GNU Make。下面的命令在干净的后端工作树执行。将 `TOKENFLASH_UI_DIST` 设为上一步生成的绝对路径。项目会把前端与本地 Chart 一同装入 wheel。
3. 需要内置帮助时，单独运行 `bash hack/build-docs.sh --offline`。容器构建有专用帮助文档阶段。自行安装 wheel 时，把离线帮助放到已安装的 `tokenflash/help/`。
4. 离线主机准备与操作系统及架构匹配的 `tools.tar.gz`，其中应有 `versions.json`、`fastfetch/fastfetch` 和 `gguf-parser/gguf-parser`。Windows 可执行文件有 `.exe` 后缀。先与可信来源核对制品摘要。工具版本由 `tokenflash/worker/tools_manager.py` 定义。也可指定可信的 `TOKENFLASH_TOOLS_DOWNLOAD_BASE_URL` 镜像源。

```bash
set -eu
test -s "$TOKENFLASH_UI_DIST/index.html"
export TOKENFLASH_UI_DIST
DEPS_ONLY=true bash hack/install.sh
SKIP_PREPARE_DEPENDENCIES=true VERSION="v0.0.0+$(git rev-parse --short=7 HEAD)" make build
helm lint charts/tokenflash-chart --kube-version 1.35.0 --set-string image.tag=preflight
python hack/render_benchmark_charts.py --check
sha256sum dist/*.whl
```

在新的虚拟环境安装已核验的 wheel 与锁定的运行依赖。安装后，离开源码目录验证三个命令行入口及离线工具。离线工具命令会写入当前已安装包的 `third_party/bin`，请使用独立虚拟环境。

```bash
tokenflash version
tokenflash-runner --help
tokenflash-runtime --help
tokenflash download-tools --load-archive "$TOOLS_ARCHIVE"
tokenflash download-tools --save-archive "$EXPORT_DIR/tools.tar.gz"
```

构建容器前将前端产物复制到构建上下文的 `ui-dist/`，将已核验的工具包放在上下文根目录。可以在构建镜像时设置 `TOKENFLASH_IMAGE_NAMESPACE`，该值是包含 Operator 和镜像依赖的完整仓库路径。不能把访问密钥写入构建参数。自行提供与 `pack/Dockerfile` 中版本一致的 Operator、Higress、Alloy 和 Tempo 依赖镜像。使用 `PACKAGE_NAMESPACE` 和 `PACKAGE_TAG` 指定输出仓库及标签，执行 `make package`。安装前对生成的镜像执行启动测试，校验实际平台架构及摘要。

运行环境的镜像源配置独立于构建参数。核对 `--system-default-container-registry`、`--image-repo`、Chart 的 `global.hub`、`image.repository`、`image.tag`、各加速器的推理镜像和本地缓存。现有模型的部署快照可能引用旧地址。发布对应目标镜像后逐一拉取验证，避免只改地址导致下次扩容失败。Runner 目录、远程更新和文档服务按需接入内部发布源。

## 二、在副本演练

以下步骤面向从 `rc1` 升级的 PostgreSQL 数据库。其他数据库类型或更早版本需要单独评估。先把数据库备份恢复到独立数据库，克隆数据卷，禁用对生产节点、外部模型服务和计费系统的访问。使用同版本执行器核对数据库版本和备份可恢复性。空库使用正常初始化流程。

- 记录源数据库的所有表行数，模型与实例数量、运行状态、用户与组织、计量计费明细及审计日志总数。数据库名称及角色属于 PostgreSQL 元数据，按新命名创建目标库并明确映射所有权。保留原库。
- 下文的 `TOKENFLASH_DATABASE_URL` 由受控环境注入，使用标准 `postgresql://` URL。`SOURCE_NAMESPACE` 是原产品的小写前缀。从独立工作目录执行命令，不输出连接字符串或注册凭据。
- 清点命令只读，发现匹配时退出码为 1，成功时输出按表和字段聚合的 JSON。出现错误消息时须先处理错误，不能当作普通的命中结果。

```bash
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
```

保持目标库无写入。确认它是预期的目标数据库后，使用已安装发布包内的 Alembic 脚本单独升级结构。修订 `ec7b156d92af` 将集群和工作节点的系统注册字段扩展到 128 字符。结构升级与后续业务数据迁移的事务相互独立。

```bash
python - <<'PY'
import os
from importlib.resources import files
from alembic import command
from alembic.config import Config
config = Config()
config.set_main_option("script_location", str(files("tokenflash") / "migrations"))
config.set_main_option("sqlalchemy.url", os.environ["TOKENFLASH_DATABASE_URL"].replace("%", "%%"))
command.upgrade(config, "head")
PY
```

先执行回滚演练，核实 `before`、`after` 和 `instance_digests`。不带提交选项时，命令会获取表锁、执行迁移、核验并回滚。确认演练没有留下变化，再对副本提交。若出现未分类字段、冲突键名、摘要失配、异常系统凭据或残留，程序会终止并回滚业务数据。不要对用户消息、业务密钥、历史审计记录或账单执行全文替换。

```bash
set -eu
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE"
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --apply
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE"
```

最后一次演练预期两个计数对象都为空、实例摘要更新数为 0。对比行数、未改字段、来源内容摘要、目录条目摘要、实例规格摘要。保留原有过期状态。数据库检查覆盖应用当前 schema 中的文本、JSON 和数组。备份、二进制对象、数据库名称、其他 schema、日志归档和客户端存储单独清点。

## 三、切换前检查

- 数据卷和配置文件使用新的 `/var/lib/tokenflash` 与 `/etc/tokenflash` 目录，保留原卷和文件所有者、权限、证书、签名材料及模型缓存。核对快照中的绝对路径、宿主机挂载、缓存卷、服务名、DNS、环境变量前缀和启动脚本。
- 系统注册字段只换前缀，数据库事务不会同步外部文件。在目标副本的受限凭据存储中同步服务端的 `token`、工作节点的 `worker_token` 及相关 Secret。不得将值写入日志、版本库或工单。维持原有节点身份。普通客户端在控制台重新签发并切换所需 API 密钥，验证后按变更计划停用旧凭据。
- 检查 SSO 回调、网关插件、对象存储端点、监控指标与采集规则。清点 Kubernetes API 组、CRD、RBAC 绑定和工作负载标签。使用匹配 `worker.tokenflash.ai` 的 Operator，先在隔离集群验证，再迁移自定义资源。单独替换 Chart 名称不能完成已有集群的 API 组迁移。
- 在隔离系统完成登录、权限拒绝、每个角色的业务页面、实例状态、模型部署及本地试用、用量对账、计费、审计、助手隔离和监控检查。记录失败项及回退依据。未验证的依赖不能作为切换依据。

## 四、维护窗口与回退

1. 经批准后暂停写入和调度，停止旧工作节点及服务端，保留实时快照并重新恢复到新库。重复副本上已通过的步骤，防止遗漏演练后新增的数据。
2. 先启动目标服务端，再接入测试节点和工作节点。确认健康探针、集群心跳、GPU 数、实例、模型路由、用量与审计连续性。登录新会话检查菜单和接口权限。完成本地推理、工作节点重启及镜像拉取验证后再逐步放量。
3. 若出现注册异常、非预期重部署、计量差异或关键请求失败，停止新入口写入，保存切换后的新增事件，隔离新节点。恢复原版本、原数据库、原数据卷、原配置和路由，核对心跳与账单。出现新增交易时先完成对账与补记。禁止以截断系统注册字段的方式回退。
