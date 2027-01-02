# TokenFlash 源码构建与离线升级

`rc1` 标记改名前的基线。构建新版时固定前后端的提交号，记录镜像摘要、Helm 版本、工具版本和数据库版本。服务端、工作节点、网关、Operator 和控制台使用同一套命名。先在隔离环境完成验收，再安排维护窗口。

## 一、准备制品

1. 前端使用同一发布批次的源码。安装锁文件指定的依赖，执行 `pnpm run check:locales`、`pnpm exec tsc --noEmit`、`pnpm test`、`pnpm build`。保存 `dist/`。
2. 后端使用 Python 3.11、uv、Helm 3 和 GNU Make。下面的命令在干净的后端工作树执行。将 `TOKENFLASH_UI_DIST` 设为上一步生成的绝对路径。项目会把前端与本地 Chart 一同装入 wheel。
3. 发布前运行 `bash hack/build-docs.sh --offline`。构建脚本会把生成的中文、英文、日文、韩文帮助站点和搜索索引一起装入 wheel。保留容器的独立文档构建阶段。若工作树里已有旧版帮助，请先重新生成，避免混入其他语言。
4. 帮助站的字体、公式渲染、表格排序、图表和兼容脚本随源码提供。`docs/assets/vendor/manifest.json` 记录 npm 制品、入口文件、校验值和许可。准备好锁定的 Python 文档依赖后，首次生成帮助无需访问外网。图表脚本仅在页面包含对应图表时才会加载。
5. 标准安装包自带各平台的依赖工具与常用模型元数据。部署前核对 wheel 摘要及下文的环境要求。

```bash
set -eu
test -s "$TOKENFLASH_UI_DIST/index.html"
export TOKENFLASH_UI_DIST
DEPS_ONLY=true bash hack/install.sh
bash hack/build-docs.sh --offline
SKIP_PREPARE_DEPENDENCIES=true VERSION="v0.0.0+$(git rev-parse --short=7 HEAD)" make build
helm lint charts/tokenflash-chart --kube-version 1.35.0 --set-string image.tag=preflight
python hack/render_benchmark_charts.py --check
sha256sum dist/*.whl
```

在新的虚拟环境安装已核验的 wheel 与锁定的运行依赖。安装后离开源码目录，在禁止外网的环境中验证三个命令行入口和本地工具。

```bash
tokenflash version
tokenflash-runner --help
tokenflash-runtime --help
tokenflash download-tools
tokenflash download-tools --save-archive "$EXPORT_DIR/tools.tar.gz"
```

### 工作节点工具

- `tokenflash/third_party/bundled/` 按系统与架构分目录，包含 [GGUF Parser v0.32.0](https://github.com/hariag/gguf-parser-go/releases/tag/v0.32.0-tokenflash.1) 和 [Fastfetch 2.25.0.1](https://github.com/hariag/fastfetch/releases/tag/2.25.0.1-tokenflash.1)。Linux x86-64 的 Fastfetch 自报版本为 2.25.0.11。Linux 需 glibc，Windows ARM64 需支持运行 x64 版 Fastfetch。macOS 使用通用 Fastfetch 和原生架构的解析器。
- `tools.json` 记录构建来源、平台、上传制品摘要和解包后各可执行文件的 SHA-256。工作节点准备工具时校验清单。默认路径支持只读安装，首次启动无需联网。
- 本地管理员可以运行 `tokenflash download-tools --load-archive "$TOOLS_ARCHIVE"` 导入已审核的工具包。此操作会在当前独立环境内写入 `third_party/bin/`，不会覆盖内置版本。版本及平台匹配的本地覆盖优先。兼容旧格式的压缩包没有摘要和平台信息，导入前应单独核对来源与平台。内置版可以通过 `--save-archive` 导出。
- 如需从制品库更新，显式设置 `TOKENFLASH_TOOLS_DOWNLOAD_BASE_URL` 后运行 `tokenflash download-tools`。镜像路径遵循上述两个仓库的 Releases 布局。下载后先校验原始制品的 SHA-256，再校验解包后的可执行文件。任一不匹配时继续使用原工具。自定义编译的工具请经审核后用离线归档导入。不要把引导凭据、模型令牌或私有配置打包进工具目录。

### 模型元数据与网关插件

内置的九份公开 ModelScope 配置位于 `tokenflash/assets/model-defaults/`。清单中保存原始 URL、原始文件和规范化 JSON 的 SHA-256。匹配条件为相同的模型来源、区分大小写的仓库名和文件名。已缓存的用户配置优先。设置自定义 ModelScope 站点或 `TOKENFLASH_MODEL_DEFAULTS=off` 会使用原有解析流程。模型权重和远程推理服务仍需独立准备。更新配置时先校验来源，解析嵌套字段，检查旧命名和外部地址，再同步清单摘要，运行 `pytest tests/utils/test_model_defaults.py`。

网关插件与 [Higress 扩展仓库](https://github.com/hariag/tokenflash-higress-plugin/tree/tokenflash) 配套。已编译的 15 个插件随包分发，默认通过本地 HTTP 路由提供。更新时比较各插件版本、清单及二进制 SHA-256。Operator 对应 [独立仓库](https://github.com/hariag/tokenflash-operator/tree/tokenflash)，集群的自定义资源与控制器也要同步升级。

### 容器与集群

构建容器前将前端产物复制到构建上下文的 `ui-dist/`。如需覆盖内置工具，将已审核的 `tools.tar.gz` 放在构建上下文根目录。可以在构建镜像时设置 `TOKENFLASH_IMAGE_NAMESPACE`，该值是包含 Operator 和镜像依赖的完整仓库路径。不能把访问密钥写入构建参数。自行提供与 `pack/Dockerfile` 中版本一致的 Operator、Higress、Alloy 和 Tempo 依赖镜像。使用 `PACKAGE_NAMESPACE` 和 `PACKAGE_TAG` 指定输出仓库及标签，执行 `make package`。安装前对生成的镜像执行启动测试，校验实际平台架构及摘要。

运行环境的镜像源配置独立于构建参数。核对 `--system-default-container-registry`、`--image-repo`、Chart 的 `global.hub`、`image.repository`、`image.tag`、各加速器的推理镜像和本地缓存。现有模型的部署快照可能引用旧地址。发布对应目标镜像后逐一拉取验证，避免只改地址导致下次扩容失败。Runner 目录、远程更新和文档服务按需接入内部发布源。

### Kubernetes 集群的保留数据卷

新建集群的首个卷固定为 `tokenflash-data-dir`，容器路径固定为 `/var/lib/tokenflash`，主机路径默认为 `/var/lib/tokenflash`。用户指定的主机路径可以不同。升级前需要确认每个节点上的实际挂载。直接在空目录启动会使已有模型缓存和节点状态在新容器中不可见。

从 `rc1` 升级时，如果首个卷仍指向原产品的默认目录，先停止写入并备份，在每台受影响的主机上复制目录到新位置，逐一核对文件摘要、权限、属主、可用空间和实际挂载。确认全部主机已就绪后，在下面的演练和提交命令中增加 `--k8s-data-ready`。此参数只确认上述步骤已完成，不会复制文件。自定义目录原样保留。其他挂载、命名空间或用户设置中存在待迁移的名称，或遇到新旧保留卷冲突时，命令会回滚并要求人工核对。回退时使用原数据库副本、原镜像及对应目录。

## 二、在副本演练

以下步骤面向从 `rc1` 升级的 PostgreSQL 数据库。其他数据库类型或更早版本需要单独评估。先把数据库备份恢复到独立数据库，克隆数据卷，禁用对生产节点、外部模型服务和计费系统的访问。使用同版本执行器核对数据库版本和备份可恢复性。空库使用正常初始化流程。

- 记录源数据库的所有表行数，模型与实例数量、运行状态、用户与组织、计量计费明细及审计日志总数。数据库名称及角色属于 PostgreSQL 元数据，按新命名创建目标库并明确映射所有权。保留原库。
- 下文的 `TOKENFLASH_DATABASE_URL` 由受控环境注入，使用标准 `postgresql://` URL。`SOURCE_NAMESPACE` 是原产品的小写前缀。从独立工作目录执行命令，不输出连接字符串或注册凭据。
- 清点命令只读，发现匹配时退出码为 1，成功时输出按表和字段聚合的 JSON。出现错误消息时须先处理错误，不能当作普通的命中结果。

```bash
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
```

保持目标库无写入。确认它是预期的目标数据库后，使用已安装发布包内的 Alembic 脚本单独升级结构。修订 `ec7b156d92af` 将集群和工作节点的系统注册字段扩展到 128 字符。修订 `20270102ef01` 新增汇率版本表、账单与计费明细的汇率快照字段。升级会写入初始汇率版本，既有结算记录的快照保持为空。结构升级与后续业务数据迁移的事务相互独立。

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

### 核对 Kubernetes 数据卷

创建 Kubernetes 集群时，第一个卷固定使用 `tokenflash-data-dir`，以读写方式挂到容器内的 `/var/lib/tokenflash`。默认主机路径也是 `/var/lib/tokenflash`。这两个路径在新建时恰好相同，自定义主机路径可以不同。编辑旧集群时，如果没有已登记的保留卷，需要管理员确认原来的主机路径。切勿让启动过程创建一个空目录来代替原有数据。

若原集群使用上一版的默认主机目录，先在每个工作节点复制数据到新的默认目录。核对实际持久卷、数据清单、属主、权限及读写能力。完成后，给下方的演练和提交命令都追加 `--k8s-data-ready`。该参数只确认目录准备完毕，命令本身不会搬运文件。使用自定义目录时按原值保留。卷名冲突、保留挂载配置异常和未分类路径需要先由管理员复核。

### 回滚演练与提交

先执行回滚演练，核实 `before`、`after` 和 `instance_digests`。不带提交选项时，命令会获取表锁、执行迁移、核验并回滚。确认演练没有留下变化，再对副本提交。若出现未分类字段、冲突键名、摘要失配、异常系统凭据或残留，程序会终止并回滚业务数据。不要对用户消息、业务密钥、历史审计记录或账单执行全文替换。

```bash
set -eu
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE"
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --apply
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE"
```

最后一次演练预期两个计数对象都为空、实例摘要更新数为 0。对比行数、未改字段、来源内容摘要、目录条目摘要、实例规格摘要。保留原有过期状态。数据库检查覆盖应用当前 schema 中的文本、JSON 和数组。备份、二进制对象、数据库名称、其他 schema、日志归档和客户端存储单独清点。

### 核对计费与汇率

1. 用平台管理员在“全部组织”下打开“计量计费 → 计费 → 汇率”，核对前一版本、来源、发布时间和生效数值。报价方向为 1 单位外币折合的人民币元数。上线前根据预期结算口径核准初始汇率，必要时先发布新版本。
2. 在副本分别按 1 美元兑 7 元和 8 元结算两笔 56 元的测试费用，英文界面应显示 8 美元、7 美元，合计 15 美元。再发布 1 美元兑 10 元，前两笔金额与合计保持不变，新结算的 56 元显示为 5.60 美元。这是验收示例，不能用作生产汇率。
3. 中文、英文、日文、韩文分别使用人民币、美元、日元、韩元展示换算结果。无快照的旧记录继续按原币种列示。核对计费明细、汇总、预算、账单与导出，确认合同币种和实际扣款没有变化。避免直接更改已发布汇率或回填历史快照。

### 单独从 SQLite 迁移至 PostgreSQL

这条路径适用于停写后的旧安装。先复制数据库和相关日志文件以留存一致快照，确认数据库可读，再按帮助中的数据迁移步骤操作。目标必须是独立的空库。导入过程使用临时工作副本，在事务内复制业务表并核对行数，完成后同步自增序列。若数据复制失败，先核查错误和两个数据库的状态。结构升级单独执行，重试时使用新的空库，原始数据留存到验收完成。

## 三、切换前检查

- 数据卷和配置文件使用新的 `/var/lib/tokenflash` 与 `/etc/tokenflash` 目录，保留原卷和文件所有者、权限、证书、签名材料及模型缓存。核对快照中的绝对路径、宿主机挂载、缓存卷、服务名、DNS、环境变量前缀和启动脚本。
- 系统注册字段只换前缀，数据库事务不会同步外部文件。在目标副本的受限凭据存储中同步服务端的 `token`、工作节点的 `worker_token` 及相关 Secret。不得将值写入日志、版本库或工单。维持原有节点身份。普通客户端在控制台重新签发并切换所需 API 密钥，验证后按变更计划停用旧凭据。
- 检查 SSO 回调、网关插件、对象存储端点、监控指标与采集规则。清点 Kubernetes API 组、CRD、RBAC 绑定和工作负载标签。使用匹配 `worker.tokenflash.ai` 的 Operator，先在隔离集群验证，再迁移自定义资源。单独替换 Chart 名称不能完成已有集群的 API 组迁移。
- 在隔离系统完成登录、权限拒绝、每个角色的业务页面、实例状态、模型部署及本地试用、用量对账、计费、审计、助手隔离和监控检查。记录失败项及回退依据。未验证的依赖不能作为切换依据。

## 四、维护窗口与回退

1. 经批准后暂停写入和调度，停止旧工作节点及服务端，保留实时快照并重新恢复到新库。重复副本上已通过的步骤，防止遗漏演练后新增的数据。
2. 先启动目标服务端，再接入测试节点和工作节点。确认健康探针、集群心跳、GPU 数、实例、模型路由、用量与审计连续性。登录新会话检查菜单和接口权限。完成本地推理、工作节点重启及镜像拉取验证后再逐步放量。
3. 若出现注册异常、非预期重部署、计量差异或关键请求失败，停止新入口写入，保存切换后的新增事件，隔离新节点。恢复原版本、原数据库、原数据卷、原配置和路由，核对心跳与账单。出现新增交易时先完成对账与补记。禁止以截断系统注册字段的方式回退。
