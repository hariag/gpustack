"""Bilingual reading cards derived from NVIDIA documentation.

References only. Nothing here installs a plugin, launches a job or accesses a
credential. The prompts and suggested checks are original TokenFlash content.
"""

from typing import NamedTuple


class _Copy(NamedTuple):
    title: str
    summary: str
    prerequisites: tuple[str, ...]
    steps: tuple[str, ...]
    prompt: str


class _Guide(NamedTuple):
    slug: str
    product: str
    source: str
    kind: str
    zh: _Copy
    en: _Copy


_NIM = "https://docs.nvidia.com/nim/large-language-models/reference/api-reference"
_TAO = "https://github.com/NVIDIA-TAO/tao-skill-bank/blob/main/skills/models"
_NGC = "https://docs.nvidia.com/ngc/ngc-catalog-user-guide"
_COSMOS = "https://github.com/nvidia-cosmos"

_GUIDES = (
    _Guide(
        "nim-readiness",
        "NIM",
        _NIM + "#health-checks",
        "recipe",
        _Copy(
            "核对模型就绪状态",
            "分清容器存活、模型加载和服务名匹配，判断能否接入推理流量。",
            (
                "已部署的 NIM 实例，具备探针和模型列表的读取权限。",
                "预期对外提供的模型 ID。",
            ),
            (
                "查看 /v1/health/live 的状态码。200 表明容器可响应，模型可能仍在加载。",
                "查看 /v1/health/ready。未返回 200 时，记录等待时间和状态码，暂缓接入流量。",
                "从 /v1/models 的 data 列表逐项核对 id。若名称不符，检查部署时的服务名设置。",
            ),
            "假设 NIM 的 live 为 200、ready 为 503。请按检查顺序列出可能原因、下一步证据和接入流量的条件。",
        ),
        _Copy(
            "Check model readiness",
            "Distinguish a live container from a loaded model with the expected serving name.",
            ("Read access to NIM probes and the model list.", "The intended model ID."),
            (
                "Check /v1/health/live. A 200 confirms the container responds while the model may still be loading.",
                "Check /v1/health/ready. If the status differs from 200, record the status and wait time before routing traffic.",
                "Compare each id in the data array from /v1/models with the expected ID. Review the configured serving name if they differ.",
            ),
            "Assume NIM returns 200 for live and 503 for ready. List likely causes, the next evidence to collect and the criteria for routing traffic.",
        ),
    ),
    _Guide(
        "nim-chat-streaming",
        "NIM",
        _NIM + "#chat-completions",
        "recipe",
        _Copy(
            "对照验证流式对话",
            "用同一条公开问题比较整段返回与逐段返回，定位响应延迟或中途断流。",
            ("支持对话的 NIM 模型 ID。", "能记录事件流与到达时间的测试客户端。"),
            (
                "参照 /v1/chat/completions 的请求示例，固定模型、用户消息和输出上限。",
                "先用普通响应记录状态码、完成原因和总耗时，再仅将 stream 改为 true。",
                "记录首段有效文本到达时间、最后一段和终止信号。若只在结束时收到全文，检查代理缓冲。",
            ),
            "用“用一句话解释批量推理”作为公开测试问题。为 NIM 普通响应和流式响应设计对照表，标出首段延迟、总耗时和断流判据。",
        ),
        _Copy(
            "Compare chat streaming modes",
            "Use one public question to distinguish slow first output from a broken event stream.",
            (
                "A chat-capable NIM model ID.",
                "A test client that timestamps stream events.",
            ),
            (
                "Use the /v1/chat/completions example. Keep the model, user message and output budget fixed.",
                "Record status, finish reason and total time for the complete response. Change only stream to true.",
                "Record the first text delta, last chunk and end signal. Check proxy buffering if all text arrives at the end.",
            ),
            "Use the public question “What is batch inference in one sentence?” Design a NIM comparison table for first text latency, total duration and incomplete stream detection.",
        ),
    ),
    _Guide(
        "tao-dino-dataset",
        "TAO",
        _TAO + "/tao-train-dino/SKILL.md",
        "skill",
        _Copy(
            "检查 DINO 检测数据集",
            "参考 nvidia-tao-toolkit 的 tao-train-dino 技能，提前找出标注与类别配置错误。",
            ("COCO 格式的训练集和验证集清单。", "拟用的类别映射与 num_classes 配置。"),
            (
                "分别检查训练集和验证集的图像与标注对应关系，确认 val_data_sources 已配置。",
                "对照两份类别表，检查同一 ID 的含义是否一致。num_classes 至少应为最大 category_id 加一。",
                "区分快速检查用的 mAP50 与正式比较用的 val_mAP，记录数据版本和评估口径。",
            ),
            "参考 tao-train-dino。假设 COCO 类别 ID 为 1、3、7，num_classes 为 3，验证集未配置。给出修正建议及训练前检查表。",
        ),
        _Copy(
            "Validate a DINO detection dataset",
            "Use the tao-train-dino skill in nvidia-tao-toolkit to catch label and class mapping errors early.",
            (
                "COCO training and validation inventories.",
                "Class mapping and proposed num_classes.",
            ),
            (
                "Check image and annotation pairs in both splits. Confirm val_data_sources is populated.",
                "Compare category meanings across splits. Set num_classes to at least the highest category_id plus one.",
                "Use mAP50 for a quick check and val_mAP for benchmark comparisons. Record the dataset version and metric definition.",
            ),
            "Using tao-train-dino, review COCO category IDs 1, 3 and 7 with num_classes set to 3 and no validation split. Recommend corrections and preflight checks.",
        ),
    ),
    _Guide(
        "tao-changenet-pairs",
        "TAO",
        _TAO + "/tao-train-visual-changenet/SKILL.md",
        "skill",
        _Copy(
            "核验 Visual ChangeNet 图像对",
            "参考 tao-train-visual-changenet 技能，为工业质检选择整图分类或像素级变化分割。",
            (
                "具备使用授权的前后对照图像。",
                "明确验收目标是有无变化，还是变化所在的区域。",
            ),
            (
                "只需判断整图是否变化时，按分类模式检查图片目录与配对 CSV。",
                "需要定位变化区域时，按分割模式检查 A、B、list 目录。评估时再核对 label 中的真值掩码。",
                "抽查样本 ID、图像尺寸和前后位置，标出缺对、错位和掩码不匹配的样本。",
            ),
            "参考 tao-train-visual-changenet。某质检任务需要标出划痕位置，现有成对图像和人工掩码。请推荐任务模式，列出目录、配对与掩码检查项。",
        ),
        _Copy(
            "Check Visual ChangeNet image pairs",
            "Use tao-train-visual-changenet to choose image classification or pixel-level change segmentation for inspection.",
            (
                "Authorized before-and-after images.",
                "A decision on whether the change must be located.",
            ),
            (
                "For an image-level decision, review the classification image directory and pair CSV.",
                "For localization, inspect A, B and list under the segmentation root. Check the label masks for evaluation.",
                "Sample IDs, dimensions and alignment. Flag missing pairs, camera shifts and mismatched masks.",
            ),
            "Use tao-train-visual-changenet to plan scratch localization with paired images and human masks. Recommend the task mode and checks for directories, pairs and masks.",
        ),
    ),
    _Guide(
        "ngc-image-selection",
        "NGC / NVCR",
        _NGC + "#pulling-ngc-containers-from-ngc-catalog",
        "recipe",
        _Copy(
            "锁定 NVCR 镜像版本",
            "从 NGC 目录核对镜像路径和平台要求，形成可复查的部署记录。",
            (
                "候选容器的 NGC 目录页及相应访问权限。",
                "目标主机的处理器架构、GPU 型号和驱动版本。",
            ),
            (
                "核对发布方、仓库、使用条款和发行说明，筛选兼容目标主机的标签。",
                "从目录页记录以 nvcr.io 开头的完整镜像引用，保留组织、可选团队、镜像名和明确的版本标签。",
                "对照已拉取镜像的架构与摘要。把标签、摘要及核对日期写入部署记录，缺少摘要时标记待核验。",
            ),
            "以 NGC 中的公开 PyTorch 容器为例，设计选版表。列出架构、驱动要求、完整镜像引用、摘要和回退版本。没有证据的值留空。",
        ),
        _Copy(
            "Pin an NVCR image version",
            "Use the NGC catalog to document image identity and host compatibility for a repeatable deployment.",
            (
                "An accessible NGC container listing.",
                "Target CPU architecture, GPU model and driver version.",
            ),
            (
                "Review the publisher, repository, terms and release notes. Shortlist tags compatible with the host.",
                "Record the exact nvcr.io reference from the listing, including organization, optional team, image and explicit tag.",
                "Compare architecture and digest with the pulled image. Record the tag, digest and check date. Flag missing evidence.",
            ),
            "Use the public NGC PyTorch container as an example. Design a selection table with architecture, driver requirements, full image reference, digest and rollback version. Leave unverified values blank.",
        ),
    ),
    _Guide(
        "ngc-image-evidence",
        "NGC / NVCR",
        _NGC + "#retrieving-vex-sbom-and-vulnerability-scan-results",
        "recipe",
        _Copy(
            "核对镜像组件与安全报告",
            "把同一镜像版本的组件清单、扫描结果和厂商影响说明放在一起审阅。",
            (
                "明确的 NGC 镜像版本和访问权限。",
                "支持 evidence 选项的 NGC CLI，或已导出的同版本报告。",
            ),
            (
                "确认三份材料对应同一个仓库和标签，记录报告日期，避免混用不同构建的证据。",
                "用 SBOM 确认组件及版本，按组件名和 CVE 编号对照扫描报告及厂商 VEX 说明。",
                "将缺失或冲突信息列为待复核，另列受影响组件、处置负责人和复查日期。",
            ),
            "为 NGC 镜像准备证据核对表。说明如何关联 SBOM、扫描记录和 VEX。若某项缺少厂商说明，标为待复核，保留判断依据。",
        ),
        _Copy(
            "Review image component evidence",
            "Reconcile a component inventory, scan findings and vendor impact statements for one container build.",
            (
                "An accessible NGC image with an explicit tag.",
                "An evidence-capable NGC CLI or matching exported reports.",
            ),
            (
                "Check the repository and tag on all three reports. Record report dates and separate different builds.",
                "Confirm component versions in the SBOM. Match scan entries to vendor VEX statements by component and CVE ID.",
                "Flag missing or contradictory evidence. Assign each affected component an owner and a review date.",
            ),
            "Create an NGC image review table linking SBOM entries, scan findings and VEX statements. Mark missing vendor assessments as pending review and retain the evidence for each decision.",
        ),
    ),
    _Guide(
        "cosmos-predict-image2world",
        "Cosmos",
        _COSMOS + "/cosmos-predict2.5/blob/main/docs/inference.md#example",
        "recipe",
        _Copy(
            "从首帧规划机械臂运动",
            "按照 Cosmos-Predict2.5 的 Image2World 示例，设计单张图像延展为视频的验证方案。",
            (
                "一张获得授权的机械臂工作台图像。",
                "已核对许可与硬件条件的 2B/post-trained 模型环境。",
            ),
            (
                "选用 image2world 模式，核对 name、input_path 与输入图像。2B 蒸馏版仅支持文本输入。",
                "在 prompt 中写明起始位置、单一动作和固定机位，避免首帧没有的物体突然出现。",
                "按首帧、接触瞬间和末帧检查夹爪轨迹、物体位置与背景稳定性，记录异常帧。",
            ),
            "依据 Cosmos-Predict2.5 的 Image2World 示例，为固定机位下机械臂夹起蓝色方块设计两段动作描述和逐帧检查表。只改变夹取速度。",
        ),
        _Copy(
            "Plan robotic motion from one frame",
            "Use Cosmos-Predict2.5 Image2World to plan an image-to-video consistency check.",
            (
                "One authorized image of a robot workbench.",
                "A licensed 2B/post-trained setup with compatible hardware.",
            ),
            (
                "Choose image2world and check name and input_path against the image. The 2B distilled variant supports text input only.",
                "Describe the starting position, a single action and a fixed camera in prompt. Keep objects consistent with the first frame.",
                "Review gripper motion, object position and background stability at the start, contact and end. Record anomalous frames.",
            ),
            "Using Cosmos-Predict2.5 Image2World, propose two motion descriptions and a frame review checklist for a fixed camera watching a robot pick up a blue cube. Change only the grasp speed.",
        ),
    ),
    _Guide(
        "cosmos-transfer-controls",
        "Cosmos",
        _COSMOS + "/cosmos-transfer2.5/blob/main/docs/inference.md"
        "#inference-with-pre-trained-cosmos-transfer25-models",
        "recipe",
        _Copy(
            "比较深度与边缘控制",
            "参照 Cosmos-Transfer2.5 的多条件示例，比较场景外观变化时的结构保持效果。",
            (
                "获准使用的短视频和同步的深度、边缘控制素材。",
                "符合官方推理要求的 Transfer2.5 环境。",
            ),
            (
                "参照 robot_multicontrol_spec.json，核对 video_path 和各自的 control_path，确认帧序一致。",
                "固定场景提示和其他设置，分别设计仅深度、仅边缘和组合三组对照，记录各组 control_weight。",
                "在相同时间点比较物体轮廓、遮挡顺序与跨帧闪烁。每轮只调整一种控制权重。",
            ),
            "参考 Cosmos-Transfer2.5。为同一段输送带视频设计三组对照，目标是改变照明并保持货箱轮廓。列出固定条件、控制权重和验收指标。",
        ),
        _Copy(
            "Compare depth and edge controls",
            "Use Cosmos-Transfer2.5 multimodal control examples to assess structural consistency under an appearance change.",
            (
                "An authorized clip with synchronized depth and edge inputs.",
                "A compatible Transfer2.5 inference environment.",
            ),
            (
                "Check video_path and each control_path against robot_multicontrol_spec.json. Confirm frame alignment.",
                "Keep the scene prompt and other settings fixed. Compare depth only, edges only and both together. Record each control_weight.",
                "Compare outlines, occlusions and flicker at matching timestamps. Adjust one control weight at a time.",
            ),
            "Using Cosmos-Transfer2.5, plan three comparisons on one conveyor clip. Change lighting while preserving box outlines. List fixed conditions, control weights and review criteria.",
        ),
    ),
)


def recipes(language: str = "zh") -> list[dict]:
    """Return fresh JSON-ready copies. English locale variants use English."""
    english = language.lower().replace("_", "-").split("-", 1)[0] == "en"
    notice = (
        "Reference only. Do not run commands or request credentials. "
        if english
        else "仅供参考。请只给出方案，不执行命令，不索取凭据。"
    )
    result = []
    for guide in _GUIDES:
        copy = guide.en if english else guide.zh
        result.append(
            {
                "slug": guide.slug,
                "product": guide.product,
                "title": copy.title,
                "summary": copy.summary,
                "source": guide.source,
                "steps": list(copy.steps),
                "prerequisites": list(copy.prerequisites),
                "kind": guide.kind,
                "prompt": notice + copy.prompt,
            }
        )
    return result


def lookup(query: str) -> str:
    """Retrieve bundled checklists. No shell, HTTP, model or filesystem calls."""
    rows = recipes()
    term = query.casefold().strip()
    matches = [
        i
        for i in rows
        if term
        in " ".join(
            [i["title"], i["product"], i["summary"], i["slug"], *i["steps"]]
        ).casefold()
    ]
    if not matches:
        return "没有匹配的内置指南。可查询 NIM、NVCR、TAO、DINO 或 Cosmos。"
    return "\n\n".join(
        f"[{n}] {i['product']} · {i['title']}\n"
        + "准备条件　"
        + "、".join(i["prerequisites"])
        + "\n"
        + "\n".join(f"{k}. {step}" for k, step in enumerate(i["steps"], 1))
        + "\n"
        + i["source"]
        for n, i in enumerate(matches[:4], 1)
    )
