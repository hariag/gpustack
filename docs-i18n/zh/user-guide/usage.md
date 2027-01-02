---
translation_status: translated
---

# 计量计费 { #usage }

**用量统计**页面报告 TokenFlash 资源随时间变化的消耗情况，包括 LLM token、GPU/CPU 实例运行时长和存储容量，便于跟踪使用情况、将消耗归属到用户，并评估成本。

## 查看用量统计 { #accessing-the-usage-page }

1. 打开**计量计费 → 用量统计**，选择要核对的工作区。
2. 选择 **Token** 或其他可见标签页，再设置日期范围和筛选条件。

**Token** 展示输入、缓存命中和输出。命中的输入已经包含在输入量中，总量只需将输入与输出相加。**多媒体**按支持的操作展示用量，请求数与图片张数、语音转写秒数等数量分开统计。

在可查看 GPU 服务用量的工作区，**总览**汇总各项用量及趋势，**GPU 实例**展示运行时长，**存储**展示容量随时间的累计值，**资源事件**记录影响统计的状态变化。

## 计量范围 { #what-gets-metered }

| 资源 | 计量时段 | 分桶粒度 |
| --- | --- | --- |
| Token | 推理请求通过网关提供服务时。 | 每日 |
| GPU/CPU 实例 | 实例处于运行中（计量）阶段时。**Stopped** 或已删除实例不累计用量。 | 每小时 |
| 存储 | 从创建到删除，无论是否挂载均计量容量。 | 每小时 |

## 可见范围 { #visibility }

数据范围取决于当前工作区和角色。账户设置见[用户管理](user-management.md)。

- **平台管理员**在“全部组织”下可以跨组织查看用量，切换到具体组织后按该组织筛选。
- **组织所有者**可以查看当前组织的用量并按用户筛选。个人空间的所有者不因此获得查看其他用户数据的权限。
- **普通成员**查看自己的用量。没有组织级查看权限的用户可在**我的请求**中核对本人请求。管理员和组织所有者在**智能网关 → 请求审计**中查看授权范围内的记录。

请求明细按实际消费方归属。共享模型不会让模型所有者获得其他组织的请求明细。登录、权限和平台访问记录请在**访问控制 → 审计日志**中查看，与推理请求分开审计。

## 计费与汇率 { #billing-and-exchange-rates }

在**计量计费 → 计费 → 汇率**中查看汇率版本。界面语言决定显示币种，默认中文显示人民币（元，CNY），英文显示美元（USD），日文显示日元（円，JPY），韩文显示韩元（원，KRW）。实际结算和预算扣减沿用合同币种。

- 费率、套餐和试算使用当前汇率。每笔费用在结算时锁定汇率版本。发布新汇率后，只有之后结算的费用采用新版本，已结算金额保持不变。
- 汇总时先按各笔结算记录锁定的汇率换算，再相加。没有汇率快照的历史费用按原币列示。不同币种的原始金额不能直接相加。
- 调整汇率时，用平台管理员账号选择“全部组织”。按每 1 单位外币对应的人民币元数填写，注明调整原因或来源，核对后发布。如果其他管理员已经发布新版本，先重新加载最新汇率并复核输入。

例如，两笔 56 元的费用分别按 1 美元兑 7 元和 8 元结算，英文界面分别显示 8 美元和 7 美元。此后再调整汇率，这两笔仍合计 15 美元。这里使用的是示例汇率。

## 通用控件 { #common-controls }

除使用独立筛选器的资源事件外，各选项卡共享相同控件：

- **Date range**——报表时间范围，默认为最近 30 天。
- **按用户查询**——限制为指定用户（限有权查看当前范围的平台管理员和组织所有者）。Token 选项卡还提供 **按模型查询** 和 **按 API 密钥查询**。
- **刷新**——使用当前筛选条件重新获取数据。
- **Metric**——趋势图和 KPI 排序使用的指标（例如 GPU Hours 或 Instance Hours）。
- **Group by**——将趋势图拆分为每组一条数据序列（例如按实例类型分组）。
- **Granularity**——趋势分桶粒度。GPU 实例和存储支持 **Hour / Day / Week / Month**；Token 仅支持 **Day / Week / Month**（token 用量按日汇总，因此没有小时桶）。
- **导出**（下载图标，在 Token / GPU 实例 / 存储中可用）——打开当前筛选后明细的预览，并支持下载。

## 指标定义 { #metric-definitions }

| 指标 | 含义 |
| --- | --- |
| **Input Token** | 提示词 token。**Input Cached Token** 是其中由提示词缓存提供的子集。 |
| **Output Token** | 生成的补全 token。 |
| **Total Token** | 输入 + 输出。 |
| **Instance Hours** | 实例的实际运行时长：Σ(uptime)，与实例包含的卡数无关。 |
| **GPU Hours** | 加速器运行时长：Σ(uptime × GPU 卡数)。一个双 GPU 实例运行 1 小时 = 2 GPU Hours，但只有 1 Instance Hour。 |
| **GB-Days** | 随时间累计的已分配存储：容量（GB）× 保留天数。 |
| **GB-Hours** | 与 GB-Days 相同，以小时为单位表示。 |
| **Active Instances** / **Active 存储s** / **Active Users** | 时间范围内仍存在（未标记为 **Deleted**）的资源。 |
| **Last Active** | 资源最近一次累计用量的时间桶。 |

!!! note

    已删除资源仍保留历史用量：已删除的模型、实例或存储仍会出现在表格中（标记为 **Deleted**），并计入总量，但不再计为 **Active**。

## 总览 { #summary }

![用量概览](../assets/usage/usage-summary.png)

总览页按所选时段汇总 Token、多媒体、算力和存储用量，并展示历史趋势。各区块根据可用服务和实际记录显示。

## Token { #tokens }

![Token 用量](../assets/usage/usage-tokens.png)

显示 LLM 推理的 token 消耗。顶部 KPI 包括 **Input / Output / Total Token**、**API Requests** 和 **Models Used**。

底部明细表按三种方式分组：

- **模型**——每个模型的 Input Token / Input Cached Token / Output Token / Total Token、API Requests、Last Active。
- **用户**——按用户（限有权查看当前范围的平台管理员和组织所有者）。
- **API 密钥**——按 API 密钥。

## 媒体 { #media }

按模型、用户或 API 密钥筛选，查看生成图片张数、视频数量、语音合成字符数和转写时长。请求数与实际产出量分开统计。

![媒体](../assets/usage/usage-media.png)

## GPU 实例 { #gpu-instances }

![GPU 实例用量](../assets/usage/usage-gpu-instances.png)

显示 GPU 和 CPU 实例的运行时长。KPI 包括 **GPU Hours**、**Instance Hours**、**Active Instances** 和 **Active Users**。选择 **GPU Hours** 或 **Instance Hours** 作为图表指标，并按**实例类型**、**实例**或**用户**对趋势分组。

明细表按以下方式分组：

- **Instance Types**——每个实例类型的 GPU Hours、Instance Hours、Active Instances、Last Active。
- **Instances**——按单个实例。
- **用户**——按用户（限有权查看当前范围的平台管理员和组织所有者）。

!!! note

    CPU 实例没有加速器，因此会计入 **Instance Hours**，不会计入 **GPU Hours**。

## 存储 { #storage }

![存储用量](../assets/usage/usage-storage.png)

显示存储容量用量。KPI 包括 **GB-Days**、**GB-Hours**、**Active 存储s** 和 **Active Users**。选择 **GB-Days** 或 **GB-Hours** 作为图表指标，并按**存储**或**用户**分组。

明细表按以下方式分组：

- **存储**——每个卷的 Type、Capacity、GB-Days、GB-Hours、Last Active。
- **用户**——按用户（限有权查看当前范围的平台管理员和组织所有者）。

!!! note

    由于存储从创建到删除均计量，无论是否挂载，已存在但空闲的存储仍会累计 GB-Days/GB-Hours。

## 资源事件 { #resource-events }

![用量资源事件](../assets/usage/usage-resource-events.png)

这是计算和存储数值背后的生命周期审计日志，每次影响计量的状态转换对应一行，可用于解释数值的来源。

筛选条件包括**日期范围**、**资源类型**（GPU 实例 / 存储）、**事件类型**，以及模糊**资源名称**搜索。

## 时区 { #timezone }

Usage 页面中的所有日期和时间，包括趋势时间桶、**Last Active** 和资源事件时间，都采用统一且可配置的**汇总时区**显示，确保每个选项卡使用相同的日历边界。它由 TokenFlash 服务端环境变量 `TOKENFLASH_TIMEZONE` 控制（旧版 `TOKENFLASH_USAGE_ROLLUP_TIMEZONE` 仍作为已弃用的别名生效），默认使用 TokenFlash 服务端操作系统的本地时区。详情及夏令时说明参见[环境变量](../environment-variables.md#usage-tracking-configuration)。

## 数据保留 { #data-retention }

Token、计算和存储汇总数据保留约 13 个月，之后由后台任务迁移到归档表。保留时间和归档计划可通过 `TOKENFLASH_*_RETENTION_MONTHS` 和 `TOKENFLASH_*_ARCHIVE_CRON` 环境变量配置。

## 异步视频用量来源 { #asynchronous-video-quantity-sources }

网关审计与我的请求展示已结算视频段数、总时长（秒）和分辨率（像素）的来源。上游报告表示完成回执提供了该数量，不代表 TokenFlash 独立测量了视频字节。请求回退包括创建时参数或协议默认值；混合时长分别表示上游报告的单段时长乘以请求段数，或请求单段时长乘以上游报告段数。未知时长或分辨率不是已知的零；无来源记录的历史或同步用量显示来源未记录，不根据结果数值推断。审计与个人请求导出也附加来源及存储上限字段，不改变数量、价格或汇总。

达到存储上限时，原始数量可能更大。极大数字在浏览器或 XLSX 数值单元格中可能为近似值；准确的已登记整数段数请核对原始 CSV，并结合来源及上限字段解读。

!!! warning "服务端升级与回滚"

    审计归档只能复制运行中服务端已知的列。在新版服务端开始记录带来源的视频结算前，停止全部旧服务端（含归档 leader），完成两张审计表迁移，再仅启动新版服务端副本。不可在已有来源的数据库上运行旧归档程序，否则迁移记录时可能漏掉新列。回滚必须保留已记录来源并使用兼容的归档程序；仅回滚数据库迁移版本虽然保留列，但不会让旧归档代码兼容。无法保证时保持归档停止，完成经评审的前向修复后再恢复。维护时保留原审计数据并核验热表和归档表。
