# GPUStack × New API：推理计量和计费集成方案

**评审版｜仅设计，批准前不写业务代码、不配置生产、不合并、不收费。** 适用 `hariag/gpustack` 的 `design/new-api-billing-integration` 分支。文中源码结论来自固定提交，十一轮设计复核不是集成实测。

## 1. 推荐决议与职责

部署的 New API 服务仍须单独审查许可和商标，网络隔离不是许可豁免；不复制其业务代码进 GPUStack。

**先把 New API 独立部署成推理接入单元，GPUStack 继续管理组织、模型与用量。** 不复制 New API 或商业版代码到 GPUStack，不把原版 quota/wallet 直接当应收账本。保持 GPUStack Server/Worker 和 Dynamo / vLLM / SGLang / LMCache 数据面不改。一个客户请求最多一个客户费用，不按 Prefill、Decode、Router 和 engine attempts 分别计；NIXL 流量、命中率、Prometheus/Tempo 指标只用于性能、成本分析和审计，不触发收费。

|选项|建议与限度|
|---|---|
|独立 New API 网关 → GPUStack 内部兼容入口|**推荐**。先 shadow，后非现金配额：复用协议/流量管控，容易回滚，不和现有引擎耦合。限既定模型、组织和路由。|
|在 GPUStack 调 New API 作结算 RPC/共写 DB|不采用。现有证据未发现满足幂等、原子提交、可独立核销的对外 reserve/settle API；共写会打破缓存、权限、迁移与审计。|
|把 Go 账务代码并入 Python GPUStack|不采用。跨技术栈、许可证、双权限、维护风险高。|

|阶段|唯一扣减权威|阶段边界|
|---|---|---|
|S0 影子|无人扣实际客户账户。以合成数据、获批试验和既有脱敏用量离线对照。|不向两个服务重复发客户 POST，不开放充值。|
|S1 非现金试点|仅独立 New API 单元里的非现金 quota。|GPUStack 只计量；接入层只做身份、路由、幂等、熔断和对账，不扣第二份。未闭环的余额异常暂停单元，不承诺 stock RC 硬预算、资金托管或财务账单。|
|S2 可选商用，另批|只有另建的交易账本授权/结算真实客户款项。|New API 必须经实测证明在该笔流量**仅路由不动钱包、订阅、token quota**，否则该收费路径由接入层直连 GPUStack；不设价格 0 冒充只路由，不同时扣两套。S1 与 S2 按 operation 固定 regime。|

首发仅 POST /v1/chat/completions 文本普通和 SSE，单映射、固定通道、有权威 usage；输入/缓存读/输出之和。工具附加、WebSocket、图音视频、异步、GPU/实例/存储定价、储值、订阅、支付、税务发票均另审。已有 GPU/实例/存储 OSS Meter 保持独立用量。组织前端可只读展示用量状态，不做开通资金按钮；不恢复已暂停的 AIOS Ground 工作。

## 2. 证据基线与 New API 的实际行为

下表只归纳锁定 RC：上线前复核 release/tag/image digest 与可重跑契约；不能以 main 上某个修复倒推 RC 已具备。

- [官方 Latest](https://github.com/QuantumNous/new-api/releases/latest) 指向 [v1.0.0-rc.52](https://github.com/QuantumNous/new-api/releases/tag/v1.0.0-rc.52)，固定 [04dfcbb7128982d78b63a2ecb15f6d20c7305f44](https://github.com/QuantumNous/new-api/commit/04dfcbb7128982d78b63a2ecb15f6d20c7305f44)。是**已发布的 RC，非 1.0 GA**。另核对历史 [无 RC 发布 v0.11.6](https://github.com/QuantumNous/new-api/releases/tag/v0.11.6)，不宣称是全历史最近的无 RC 版本、不把以下 RC 能力套给旧版。[main bdad0460966bd8f20c3931d6d2b04f7f602b450a](https://github.com/QuantumNous/new-api/commit/bdad0460966bd8f20c3931d6d2b04f7f602b450a) 含 Gemini SSE 路由修改，不按已发布功能验收。部署前锁 Linux 平台镜像 digest、源码、模型和数据库版本，换基线重验。
- GPUStack 后端 [f0dc6d25](https://github.com/hariag/gpustack/commit/f0dc6d25cdec28a5cacd01f6563e99a4f91a8687)，前端 [09d7f799](https://github.com/hariag/gpustack-ui/commit/09d7f7995a89ee509361770cf35ee7129f590fd9)。[逐请求用量](https://github.com/hariag/gpustack/blob/f0dc6d25cdec28a5cacd01f6563e99a4f91a8687/gpustack/schemas/model_usage_details.py#L52-L153) 有 consumer/owner、缓存用量、完成/估算与时间；网关内部 fallback 可有相同 downstream request_id，所以索引**故意非唯一**。[GPU/存储 Meter](https://github.com/hariag/gpustack/blob/f0dc6d25cdec28a5cacd01f6563e99a4f91a8687/gpustack/schemas/metered_usage.py#L14-L31) 存数量/SKU，不存单价金额。

|阶段|rc.52 实现及不可过度解读之处|
|---|---|
|请求与价|[Controller](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/controller/relay.go#L148-L263) 解析、准备计费、再选渠道及尝试、选中组后可调整阶梯预估。[Price helper](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/relay/helper/price.go#L37-L174) 解析计费模型、组、固定价/倍率/阶梯表达式，构建输入、输出、缓存读写等规则。[阶梯快照](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/relay/helper/price.go#L344-L449) 不是外部财务价格历史。首期锁单通道，禁止静默未定价回退和 auto group。|
|用量和额度|[文本计费](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/text_quota.go#L285-L385) 区分 OpenAI 内含缓存和 Claude 分项、TTL 写缓存、音图/工具附加及输出；按模型/组、必要附加比率算 decimal，受取整、最低配额与边界约束；固定价以模型价×QuotaPerUnit×组倍率为底。[`QuotaPerUnit`](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/common/constants.go#L15-L24) 默认 500000，记录原始整数和生效配置，UI 展示汇率不是客户币种金额。|
|预扣|[入口](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/billing.go#L20-L56) 建会话/补预扣；[资金选择及回退](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/billing_session.go#L389-L487) 可按钱包/订阅使用，token quota 分开。亦有适用于部分钱包路径的 [信任旁路](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/billing_session.go#L329-L361)。预估不等于最坏上界、余额不等于组织预算。|
|差额、退款、日志|[Settle / Refund](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/billing_session.go#L47-L151)：差额实际−预扣，先资金后 token；资金已经提交时 token 失败可只记日志，退款部分异步。锁是当前会话，不是分布式持久幂等。[文本路径](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/text_quota.go#L400-L468) 可仅记录结算错误。 [请求 ID 生成](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/middleware/request-id.go#L10-L17)、[日志索引](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/model/log.go#L64-L91) 与[消费日志可关闭](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/model/log.go#L340-L350) 说明 HTTP 200、日志、ID 不足以证明一笔准确扣减。|
|SSE 与故障|[OpenAI 适配器](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/relay/channel/openai/relay-openai.go#L147-L198) 需要终止证据，支持倒数第二条完整累计 usage，缺失可从文本估算。故障不必然零扣；确切 0、缺席、估算与完成独立。stock 试点异常额度另核，商业模式禁止估算扣款。|
|异步与部分成功|[提交路径](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/controller/relay.go#L833-L883) 可先写 task 再结算；结算失败可返回错误但任务已持久，响应已写另有分支。[退款/差额](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/service/task_billing.go#L264-L381) 先调资金再写 task quota；回写失败有重放风险。这些是 P2 另设门的理由，不是声称线上已重复扣。|

## 3. 架构和组织绑定

计费授权判定在查询结果前完成；账单下载、状态查询、导出和组织归档后历史访问逐一覆盖，不能只测入口。

客户 → **受控接入层**（组织/权限/幂等）→ 通过准入的组织 New API 单元（S1）→ GPUStack 内部限范围密钥 → 现有 Router/Worker。另一路把可信用量事件/额度/财务账证汇入对账，供 UI 只读。每笔流量只有一个 regime。验证真实路由，而非把客户端 x-request-id 当原样穿透：入接入层剥除伪造追踪与组织头，独立记录接入 ID、New API ID、GPUStack ID、attempt ID 与 provider 响应身份，进行首个普通和 SSE 回读；若头被重写或丢失，禁止付费直至可信关联补齐。

组织是 **(gpustack_instance_namespace, immutable ORG principal_id)**，namespace 是受信注册值，不是 URL 或浏览器输入。用有时间范围的映射绑定隔离 cell、billing account 和服务身份；不把 New API group、显示名、平台 All、个人 Principal、资源 owner 错当消费方。共享部署 owner 归属成本，consumer 指实际付款主体。组织删除/归档冻结新计费流量，保留映射墓碑、历史费率与账单，重建同名组织必须新账户。组织页不得凭前端 org selector 更改账务归属，也不提供开通资金按钮。

[GPUStack 租户解析](https://github.com/hariag/gpustack/blob/f0dc6d25cdec28a5cacd01f6563e99a4f91a8687/gpustack/api/tenant.py#L255-L364) 表明 SYSTEM 由集群限定，组织所有 API key 优先于 header，平台管理员无 header 是 All，普通无 header 有个人上下文。试点组织所有、限定路由专用凭据，禁止透传平台管理员、SYSTEM、原客户平台密钥；S0 先在两组织和共享模型用真实权限核对 owner/consumer、撤权、版本。隔离单元默认一组织一逻辑实例、独立 DB/Redis 和服务账号，mTLS/allow-list 固定网络出口；模型权限与财务角色、制表权和客服查单分开服务校验。限新计费入口不绕行；封闭 Playground、直连 Worker、旧公网 API、后备渠道对该商品的未经授权通路，不影响其他既有免费/内部业务。

## 4. API、幂等、价格与硬预算

所有钱币运算使用定点；对 MAX、加法溢出、负余额、未知币种做禁止式校验。预算检查对象含已入账金额与所有未释放预留。

**请求生命周期适用于 S1 和 S2。** 接入生成 operation_id，记录 attempts。持久唯一键 (org_id, actor_id, endpoint, idempotency_key)，稳定 actor 不是裸 key；相同规范化内容 hash 返回原 operation/状态，不同内容 409；没有客户端稳定键不承诺跨 SDK 重试去重。

幂等键保留期应覆盖客户端重试窗口与业务任务最长结算时限；过期仍存防重 tombstone，不能允许旧 mutation 被重新计费。

先写入授权/唯一 operation 后才发出唯一一次上游提交；lost ack 或可能已达上游不得盲重试，进 DISPATCH_UNKNOWN。不能靠模型回复或缓存一次返回码证明上游只执行一次。已开流的重试查 operation，不要求保存/重播 prompt 和正文。明确已失败、且已证明上游从未执行才释放；无法证明先隔离。只有持久的上游幂等合同已验才能支持再提交。

|归属|拟议接口，不声称现成|数据及应答|
|---|---|---|
|受控接入|原 OpenAI HTTP 协议；响应携 X-Billing-Operation-Id。自有隔离管理面 GET /v1/billing/operations/{id} 查询状态。|授权失败无上游调用；无内容权限统一不可见；状态、计量质量、何种额度/金额和证据来源分字段。SSE 不改协议帧。|
|专用账务服务（S2）|reserve/settle/release 内部版本化命令，可信服务身份|org+operation、请求 hash、费率版本、上界与有效期限、收据 hash。命令和结果持久化；同 hash 重放同收据，不同 hash 隔离冲突。|
|对账 / GPUStack UI|只读投影和独立认证的证据摄入，不给浏览器资金写权限|event id/source offset/receipt hash、版本、消费与所有组织、配额和货币分别报、晚到和死信。原始日志只给审计，不作为唯一事实。|

流中出现累计 usage 更新时，只有经协议版本识别的最终快照才入证；拒绝把重复累计快照加总。通用算法不得覆盖适配器专属语义。

**S2 拟议唯一账本，非 stock RC。** 配置版本化价表 (org/public scope, deployment 或 route ID, model_revision, capability, usage_schema, currency, effective_from_utc, approval_ref)。同步请求冻结入场时刻适用价；未配置的模型拒绝，组织价优先，同粒度区间不重叠；新版本只作用未来请求，失败补差/退款另加平衡分录。不使用 UI 汇率或二进制浮点金额。先单币种，定点十进制或整数 nano currency、高精度中间积、按约定业务粒度一次舍入，法币 minor unit 在汇总时转换；建议 HALF_UP 待财务确认。价版本、币种、计算口径、原始用量与审计引用不可变；旧 quota 展示未授权换算不成为法币。

OpenAI 可收费首期内含型 prompt_total = fresh + cache_read，fresh=prompt_total−cache_read；保证不双扣、0≤cache_read≤prompt_total，明确零与缺失不同。Claude 分项、缓存写 TTL、图像/音频/推理子项及工具费须另立语义，不套此减法。黄金例 **提案价格**：prompt 1500 内含缓存读 400，output 160；fresh/cache/output 为 2/0.5/8 USD 每百万，(1100×2+400×0.5+160×8)/1e6=USD 0.00368；内部 3,680,000 nano USD。在 500000 quota/USD 的假设下对应 1840 quota，预留 2000 则释放 160；同键重放不再消费，改体 409。账单和供应商成本不混合。缺尾/非权威用量不能构成商业扣减；HTTP 200、完整交付、权威 usage、账本结果做四个独立状态；保留数据质量，不能把空字段变成 0 元。

**硬预算限定 S2。** 持久 DB 中条件更新/行锁，同事务验证 settled+held+本次 conservative upper bound ≤ 组织/账户限额，持久写授权+operation+hold+outbox，提交前不允许上游调用。按最坏 cache miss 与强制输出 cap、可信 tokenizer 或安全上界；无法界定上界的模型拒绝收费。Redis 仅作缓存和速率层；授权后价格与上限锁定。状态 ADMITTED → DISPATCHING → OBSERVED → SETTLED；确认未执行 RELEASED；晚到、丢 ack、部分输出、超过预留或证据冲突 → REVIEW_REQUIRED，生产不自动超扣，也不凭 hold TTL 把可能已消费的预算释放。真实出账时在同一事务对称分录、更新 hold 与 outbox；唯一业务来源+hash 防重复；财务人工冲正保留原始账证。失败命令不改余额，分布式失败无盲目重发。供应商超出成本与客户不违规收费分别记载。支付、充值资产、税基、账期和发票由后续财务/合规审批，不在本方案默认开启。

## 5. 工程落点、迁移与恢复

删除部署/归档组织与账本保存分权；不执行级联删除。由财务与 DBA 联签确认备份能恢复 tombstone 与唯一键，不只确认金额合计。

|分期|预计落点（批准后，非当前提交项）|门槛|
|---|---|---|
|D0 当前|本 Markdown 与评审记录|确认定价、准入、许可证、主责；绝不部署。|
|D1/S0|新隔离集成 harness，候选 tests/integration/billing_gateway/ 与专用测试清单，不影响现有 GPUStack infra|锁定双方镜像、数据库；只用合成/脱敏资料；先验证关联、权限和故障，真实推理入口取回可审计结果，且只执行一次上游。|
|D2/S1|独立代理/每 org cell、有限非现金钱包、专用 key，独立对账 worker；可选 GPUStack routes/UI Usage 只读挂载|只给批准少量 org，经过 B01–B08 的 S1 条件并标“配额／非金额”；额度异常熔断该单元，对账后恢复。|
|D3/S2 独立批准|事务服务独立 DB；拟表 accounts/rate_versions/operations/attempts/reservations/ledger_entries/outbox/reconciliation_cases|无重复资金副作用、持久合同、RPO/RTO、法律和财务批准后才启新客户商业 canary；权限投影只读。|

- 迁移先加 schema 和验证回填，不从 CSV、用量或展示汇率推断期初余额；S1 新开测试额度，与历史不合并。若后来迁移实际余额，另审冻结时刻、期初逐组织和币种、运营二人审核、行数/金额校验、冲正与恢复回放。隔离 DB 与备份生命周期、密钥自动轮换、旧映射历史保留。
- 回滚：停止新授权→仅收敛已有操作与未决，不切换该笔 regime→验证新费用为 0、持久既有账款不变→在已验证的路由恢复免费业务或批准的适配器。只做向前兼容 schema，不删原表、恢复旧版本不能把已提交操作当新请求。拟 RTO≤60 分、同一批准 DB 范围已经提交的账务 RPO=0，经过 2 次真实恢复演练才对外承诺；不承诺跨机房。
- Release gate：固定镜像和依赖，生成公开部件 SBOM；同等负载比较入口开销。监测 pending 时长、预留/结算差、重复、孤儿、跨租户、终态数据缺失、账本不变量。超限/双扣/绕行立即告警和阻断收费路径；非收费原路线独立保活。
- 合规：核对 [AGPLv3 LICENSE](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/LICENSE) 和 [README 的归属及联系说明](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/README.md#L321-L337)；分进程不是法律豁免，不复制 AGPL 实现到 Apache fork；修改/网络部署/对外分发、源码提供、UI 归属和商标由合规审核。不开支付通道或法定发票，不安装/复制第三方商业插件。

### PoC 执行顺序（评审通过后才运行）

1. 单独建一份可销毁测试实例，镜像锁 digest，首轮建议用 PostgreSQL 做 New API 试点，接入状态与 New API 库分别存储。若评审选择 MySQL，则所有并发授权、崩溃恢复和差额核验须在实际 MySQL 跑；SQLite/内存结果不足以外推。仅准备两家虚构组织、两个权限独立的额度账户、一条受控的文本模型通道及同名模型负对照。
2. 试点每单元只配一个 model/channel 和明确计费模式。核对 rc.52 [RetryTimes](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/model/option.go#L664-L669) 与[调度重试循环](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/controller/relay.go#L195-L210)，设为 0 并实际确认每个准入操作只有一次上游提交；同时关闭代理、负载均衡和 SDK 的无条件写重试，不能只相信一个选项。S1 关闭钱包信任免预扣：rc.52 [trust_quota_usd](https://github.com/QuantumNous/new-api/blob/04dfcbb7128982d78b63a2ecb15f6d20c7305f44/setting/operation_setting/quota_setting.go#L10-L24) 为 0。此设置不提供 S2 硬预算。
3. 按 B01–B08 喂入固定普通/SSE 样本；对账单独捕获实际上游路径、组织归属、权威 usage、开始/终止和三侧只读回执。B03 的硬预算上界证明专属 S2；S1 只验证自身额度准入、限制和熔断，不宣称已过硬预算验收。首先观察 S0 无账务副作用，批准后才试单元化非现金额度。
4. 模拟未知扣减和丢失尾帧后手工审计；未恢复独立证据和余额前不继续放量。结果记录包含服务和 DB 版本、镜像 digest、用例号、请求 ID 族、预留/最终整数额度或账本核销、可复现的失败时刻和审核人。

拟议代码归属：带路由和观察器的入口服务独占操作状态，部署编排可在 GPUStack 仓库另起 `docker-compose/billing-gateway/`、`tests/integration/billing_gateway/` 评审实现；现有 `model_usage_details` 和 `metered_usage` 只提供用量证据，不改历史价格和写入逻辑。若实现只读投影，建议放到独立兼容模块或独立进程，不把余额结算塞进 GPUStack `middlewares.py` 或 Dynamo 请求链路；UI 只在对应前端分支接只读范围。该目录与服务名是落点提案，本分支不创建实现。

## 6. 验收矩阵（计划，未实测）

回包已经开始或已发出 200 不代表已提交可审计金额；异步测试加 dispatch 已接受但本地 500，再自动/人工对账，核验前端报告不误标已结算。

|ID|实际执行方式和通过标准|
|---|---|
|B01｜普通/SSE|6 组×50 案例，真实 GPUStack 入口，冷暖/明确 0/单请求 Prefill+Decode；既有 SDK 回执、两网关证据、实际扣减逐笔可对账。A10 Dynamo 功能实测不是此账务或压力验证。|
|B02｜幂等|100 并发相同键/内容＋进程重启再发：至多 1 次推理和 1 个应扣操作，重复 hold/分录 0；改 payload 409；跨 org 不碰撞。|
|B03｜硬预算|100 并发近零余额，真实准备采用的 DB、缓存断连与主进程重启；独立 DB 读回 settled+held≤limit，负余额、超限及拒绝后的上游尝试都为 0。S1 不宣传此保证。|
|B04｜原子性|预扣提交前后、发送前后、响应落地前后、结算成功但回执丢失逐点 fault injection ≥20 次；真实账证重读，未知隔离、不盲重发、不双扣。|
|B05｜组织范围|两真实测试组织+同名模型与共享资源：验证被授权/拒绝旅程、撤权、租户切换、消费方/所有者、admin All、非收费/收费的原入口与 Worker 旁路。零越权、零绕发、只用授权测试账户。|
|B06｜费率|同一操作在费率切换前入场后完成，对比新请求、重放、并发改价；旧版本结果不变，重复价规则拒绝，审计与原始账差 0 内部最小单位。|
|B07｜终止|明确 0、missing、estimated、倒数第二完整帧、重复累计快照、失去尾帧、客户取消、代理 200；只权威口径入商业账，异常留操作、不补造 usage。|
|B08｜重放与失败|缓存刷新、日志断点、归档回读、late events、不可确定上游结果；保留断点，扣费无重复，15 分钟 pending 告警；24 小时未决有审批的处理状态才可放量。|
|B09｜异步后续门|首期禁止。开通需验证 POST 重发/GET 无扣、上游成功丢响应、取消交叉、task 更新失败、重复退款，客户账户至少二次读取，不能由静态代码或 mock 宣告。|
|B10｜性能与恢复|实机 120 分钟 steady，ramp 与稳态分开，记录 TTFT/TPOT、RPS、残缺流、429 与 5xx；拟目标 p95 接入额外开销≤max(50ms,10%)，5xx 退化≤0.1pp；2 轮恢复演练。此为提案不是生产数据。|
|B11｜准入|商用 canary 前至少 7 天影子对账，跨租户泄露、双扣、未授权和超预算为 0；费率/请求/账证全部可独立复核，财务、安全、QA、法务批准。|

## 7. 评审事项

上线验收只认公开给客户的 GPUStack 端到端路径；Worker、Dynamo Router 或 A10 单项运行证据不能代替收费路径或生产压力证据。

1. 同意 S0→S1，首期非现金仅文本，并选择独立组织单元及有权查看测试额度的人；不充值、不订阅。
2. S2 是否建专用交易账本、是否愿意接受限制模型和协议的硬预算，以及原版 RC 是否仅作为内测技术来源；选择断流/超时人工时限、财务精度/舍入和已生效费率政策。
3. 正式计费流量准入、组织签发/撤销、日志留存、路由边界、生命周期清理、许可/商标审批和运营责任人。
4. 组织前端何时只读显示已验收用量状态；支付、发票、充值、图音视频/GPU 存储商品作为独立项目。

**评审通过之前，只提供本方案与其证据，不改业务代码、不合并、不迁移、不发布、不触发收费。**

阶段开关默认关闭，S0 不改变现有流量凭据，也不因本方案恢复 AIOS Ground。

## 8. 十一轮设计复核记录

1｜版本：分开 RC、非 RC 历史基准与 main，新增镜像 digest 复核

2｜身份：由请求准入复查到导出与归档历史

3｜金额：复算样例并新增溢出、币种与未清预留边界

4｜幂等：由存储唯一键反推过期键与回放

5｜协议：复查 SSE 累计、终止与客户端断线，不计重复快照

6｜异步：从任务落库/扣款顺序补上 200/500 不代表资金状态

7｜生命周期与恢复：新增可验证 tombstone、唯一键与账证恢复

8｜法律：复查 AGPL、署名、独立运行不豁免

9｜证据：按实际用户路径锁定证据，不借用 A10 性能

10｜交付：核对设计/代码/上线三个边界和最安全开关默认值

11｜独立验收收口：重新核对 rc.52 的钱包信任门槛与上游重试循环，固化可执行 PoC 顺序；把 S1 可验证的配额试点和 S2 必须通过的硬预算分开，补齐仓库落点与 0 次重试的跨层实测门槛。

自审材料为源码、合同反例与人工推演。实际 GPUStack/New API 账务运行、故障注入、权限验证、压力及法律签核均未完成，见第 6 节门槛。
