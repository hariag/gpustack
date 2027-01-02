"""Localized reading cards derived from NVIDIA documentation.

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
    ja: _Copy
    ko: _Copy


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
        _Copy(
            'NIM モデルの準備状況を確認',
            'コンテナの稼働、モデルの読み込み、提供名の一致を個別に確認し、推論リクエストを受け付けられるか判定します。',
            (
                'デプロイ済みの NIM と、プローブおよびモデル一覧の読み取り権限。',
                '公開予定のモデル ID。',
            ),
            (
                '/v1/health/live のステータスコードを確認します。200 はコンテナが応答できる状態を示し、モデルはまだ読み込み中の場合があります。',
                '/v1/health/ready が 200 を返さない場合は、待機時間とステータスコードを記録し、トラフィックの受け入れを保留します。',
                '/v1/models の data 内の id を照合します。一致しない場合は、デプロイ時に指定したサービス名を確認します。',
            ),
            'NIM の live が 200、ready が 503 を返しています。考えられる原因、次に確認する情報、トラフィックを受け入れる条件を確認順に挙げてください。',
        ),
        _Copy(
            'NIM 모델 준비 상태 확인',
            '컨테이너의 실행 상태, 모델 로딩 상태, 서비스 이름 일치 여부를 구분하여 추론 트래픽을 받아도 되는지 판단합니다.',
            (
                '배포된 NIM 인스턴스와 프로브 및 모델 목록에 대한 읽기 권한.',
                '외부에 제공할 모델 ID.',
            ),
            (
                '/v1/health/live의 상태 코드를 확인합니다. 200은 컨테이너가 응답할 수 있다는 의미이며 모델은 아직 로딩 중일 수 있습니다.',
                '/v1/health/ready가 200을 반환하지 않으면 대기 시간과 상태 코드를 기록하고 트래픽 연결을 보류합니다.',
                '/v1/models의 data 목록에서 id를 하나씩 대조합니다. 이름이 다르면 배포 시 지정한 서비스 이름을 확인합니다.',
            ),
            'NIM의 live 응답은 200, ready 응답은 503입니다. 가능한 원인, 다음에 확인할 근거, 트래픽을 연결할 조건을 점검 순서대로 정리해 주세요.',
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
        _Copy(
            'ストリーミング応答を比較',
            '同じ公開可能な質問で一括応答とストリーミング応答を比較し、遅延や途中切断を切り分けます。',
            (
                'チャットに対応した NIM のモデル ID。',
                'イベントとその到着時刻を記録できるテストクライアント。',
            ),
            (
                '/v1/chat/completions のリクエスト例に沿って、モデル、ユーザーメッセージ、出力上限を固定します。',
                '通常応答でステータスコード、終了理由、総所要時間を記録し、stream だけを true に変更します。',
                '最初の有効なテキストの到着時刻、最終チャンク、終了シグナルを記録します。最後に全文が届く場合はプロキシのバッファリングを確認します。',
            ),
            '「バッチ推論を一文で説明してください」を質問として、NIM の一括応答とストリーミング応答を比較する表を作ってください。最初のテキストまでの時間、総所要時間、途中切断の判定条件を含めてください。',
        ),
        _Copy(
            '대화 스트리밍 비교 검증',
            '공개 가능한 동일한 질문으로 일괄 응답과 스트리밍 응답을 비교하여 지연 또는 중간 끊김의 원인을 파악합니다.',
            (
                '대화를 지원하는 NIM 모델 ID.',
                '이벤트 스트림과 도착 시각을 기록할 수 있는 테스트 클라이언트.',
            ),
            (
                '/v1/chat/completions 요청 예시에 따라 모델, 사용자 메시지, 최대 출력량을 고정합니다.',
                '일반 응답의 상태 코드, 종료 이유, 총 소요 시간을 기록한 후 stream만 true로 바꿉니다.',
                '첫 유효 텍스트의 도착 시각, 마지막 조각과 종료 신호를 기록합니다. 응답이 끝날 때 전체 텍스트가 한꺼번에 도착하면 프록시 버퍼링을 확인합니다.',
            ),
            '‘배치 추론을 한 문장으로 설명해 주세요’를 질문으로 사용해 NIM의 일반 응답과 스트리밍 응답을 비교할 표를 만들어 주세요. 첫 텍스트 도착 시간, 총 소요 시간, 중간 끊김 판정 기준을 포함해 주세요.',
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
        _Copy(
            'DINO 物体検出用データセットを確認',
            'nvidia-tao-toolkit の tao-train-dino を参考に、アノテーションやクラス設定の誤りを事前に確認します。',
            (
                'COCO 形式の学習用と検証用のデータ一覧。',
                '利用予定のクラスの対応表と num_classes の設定。',
            ),
            (
                '両方のデータセットで画像とアノテーションの対応を調べ、val_data_sources の設定を確認します。',
                '同じ ID が同じクラスを示すか照合します。num_classes は最大の category_id に 1 を加えた値以上に設定します。',
                '簡易確認の mAP50 と正式な比較の val_mAP を区別し、データのバージョンと評価基準を記録します。',
            ),
            'tao-train-dino を参考にしてください。COCO のクラス ID が 1、3、7、num_classes が 3、検証データは未設定です。修正案と学習前のチェックリストを作成してください。',
        ),
        _Copy(
            'DINO 객체 탐지 데이터셋 확인',
            'nvidia-tao-toolkit의 tao-train-dino 스킬을 참고하여 주석 및 클래스 설정 오류를 사전에 확인합니다.',
            (
                'COCO 형식의 학습 및 검증 데이터 목록.',
                '사용할 클래스 매핑과 num_classes 설정.',
            ),
            (
                '학습 데이터와 검증 데이터에서 각각 이미지와 주석이 일치하는지 확인하고 val_data_sources 설정을 점검합니다.',
                '두 클래스 목록에서 같은 ID가 같은 의미인지 확인합니다. num_classes는 가장 큰 category_id에 1을 더한 값 이상이어야 합니다.',
                '간단한 확인용 mAP50과 정식 비교용 val_mAP를 구분하고 데이터 버전과 평가 기준을 기록합니다.',
            ),
            'tao-train-dino를 참고해 주세요. COCO 클래스 ID는 1, 3, 7이고 num_classes는 3이며 검증 데이터는 설정되지 않았습니다. 수정 방안과 학습 전 점검표를 작성해 주세요.',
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
        _Copy(
            'Visual ChangeNet の画像ペアを確認',
            'tao-train-visual-changenet を参考に、工業製品の検査に適した画像分類またはピクセル単位の変化領域分割を選びます。',
            (
                '利用許可を得た変化前後の比較画像。',
                '変化の有無と変化した領域のどちらを判定するかを明確にした検査基準。',
            ),
            (
                '画像全体で変化の有無を調べる場合は、分類モードの画像ディレクトリとペア指定 CSV を確認します。',
                '領域を特定する場合は、セグメンテーションモードの A、B、list ディレクトリを確認します。評価時には label の正解マスクも確認します。',
                'サンプル ID、画像サイズ、前後の位置を抜き取り検査し、ペア不足、位置ずれ、マスクの不一致を記録します。',
            ),
            'tao-train-visual-changenet を参考に、傷の位置を特定する検査に適したモードを提案してください。画像ペアと手作業で作成したマスクがあります。ディレクトリ、ペア、マスクの確認項目を挙げてください。',
        ),
        _Copy(
            'Visual ChangeNet 이미지 쌍 검증',
            'tao-train-visual-changenet 스킬을 참고하여 산업 품질 검사에 적합한 전체 이미지 분류 또는 픽셀 단위 변화 영역 분할 방식을 선택합니다.',
            (
                '사용이 허가된 변경 전후의 비교 이미지.',
                '변화 여부와 변화 영역 중 무엇을 확인할지 명시한 검수 기준.',
            ),
            (
                '이미지 전체의 변화 여부만 판단하려면 분류 모드에서 이미지 디렉터리와 페어링 CSV를 확인합니다.',
                '변화 영역을 찾으려면 분할 모드에서 A, B, list 디렉터리를 점검합니다. 평가 시 label의 정답 마스크도 확인합니다.',
                '샘플 ID, 이미지 크기 및 전후 위치를 표본 검사하여 누락된 쌍, 위치 어긋남, 마스크 불일치를 기록합니다.',
            ),
            'tao-train-visual-changenet을 참고해 긁힌 위치를 표시하는 품질 검사에 적합한 모드를 추천해 주세요. 이미지 쌍과 수작업으로 만든 마스크가 있습니다. 디렉터리, 페어링 및 마스크 점검 항목을 정리해 주세요.',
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
        _Copy(
            'NVCR イメージのバージョンを固定',
            'NGC カタログでイメージのパスと動作要件を照合し、再確認できるデプロイ記録を作成します。',
            (
                '候補コンテナの NGC カタログページと閲覧権限。',
                'ホストの CPU アーキテクチャ、GPU モデル、ドライバーのバージョン。',
            ),
            (
                '公開元、リポジトリ、利用条件、リリースノートを確認し、ホストに対応するタグを絞り込みます。',
                'nvcr.io で始まる完全なイメージ参照を記録します。組織、チーム（該当する場合）、イメージ名、明示的なバージョンタグを含めます。',
                '取得済みイメージのアーキテクチャとダイジェストを照合します。タグ、ダイジェスト、確認日を記録し、ダイジェストがない場合は要確認とします。',
            ),
            'NGC の公開 PyTorch コンテナを例に、バージョン選定表を作ってください。アーキテクチャ、ドライバー要件、完全なイメージ参照、ダイジェスト、ロールバック先を含め、根拠がない値は空欄にしてください。',
        ),
        _Copy(
            'NVCR 이미지 버전 고정',
            'NGC 카탈로그에서 이미지 경로와 플랫폼 요구 사항을 대조하고 다시 확인할 수 있는 배포 기록을 작성합니다.',
            (
                '후보 컨테이너의 NGC 카탈로그 페이지와 접근 권한.',
                '대상 호스트의 CPU 아키텍처, GPU 모델 및 드라이버 버전.',
            ),
            (
                '게시자, 저장소, 이용 약관, 릴리스 노트를 확인한 후 호스트와 호환되는 태그를 선택합니다.',
                '카탈로그에서 nvcr.io로 시작하는 전체 이미지 참조를 기록합니다. 조직, 해당하는 경우 팀, 이미지 이름과 명시적인 버전 태그를 포함합니다.',
                '이미 가져온 이미지의 아키텍처와 다이제스트를 대조합니다. 태그, 다이제스트, 확인 날짜를 기록하고 다이제스트가 없으면 검토 필요로 표시합니다.',
            ),
            'NGC의 공개 PyTorch 컨테이너를 예로 버전 선택표를 작성해 주세요. 아키텍처, 드라이버 요구 사항, 전체 이미지 참조, 다이제스트, 롤백 버전을 포함하고 근거가 없는 값은 비워 두세요.',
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
        _Copy(
            'イメージの構成とセキュリティレポートを照合',
            '同一バージョンのイメージに関する構成一覧、検査結果、ベンダーの影響評価をまとめて確認します。',
            (
                '特定の NGC イメージバージョンと閲覧権限。',
                '証跡出力に対応した NGC CLI、または同じバージョンの出力済みレポート。',
            ),
            (
                '各資料のリポジトリとタグの一致を確認し、作成日を記録します。異なるビルドの資料を混在させないでください。',
                'SBOM にあるコンポーネント名とバージョンを既存の検査記録およびベンダーの VEX と照合します。',
                '不足や矛盾がある情報は要確認とし、対象コンポーネント、担当者、再確認日を記録します。',
            ),
            'NGC イメージの証跡確認表を作ってください。SBOM、既存の検査記録と VEX の対応関係を示し、ベンダーの説明がない項目を要確認とした上で、判断の根拠を残してください。',
        ),
        _Copy(
            '이미지 구성 요소 및 보안 보고서 대조',
            '동일 이미지 버전의 구성 요소 목록, 검사 결과 및 공급자의 영향 평가를 함께 검토합니다.',
            (
                '특정 NGC 이미지 버전과 접근 권한.',
                '증빙 자료 출력을 지원하는 NGC CLI 또는 같은 버전에서 이미 내보낸 보고서.',
            ),
            (
                '자료의 저장소와 태그가 일치하는지 확인하고 보고서 작성일을 기록합니다. 서로 다른 빌드의 자료가 섞이지 않도록 합니다.',
                'SBOM에 기재된 구성 요소 이름 및 버전을 기존 검사 기록과 공급자의 VEX 설명에 대조합니다.',
                '누락되거나 서로 일치하지 않는 정보는 검토 필요로 표시하고 해당 구성 요소, 담당자 및 재검토일을 기록합니다.',
            ),
            'NGC 이미지의 증빙 자료 점검표를 만들어 주세요. SBOM, 기존 검사 기록, VEX의 연관성을 설명하고 공급자 설명이 없는 항목은 검토 필요로 표시하여 판단 근거를 남겨 주세요.',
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
        _Copy(
            '最初のフレームからロボットアームの動作を計画',
            'Cosmos-Predict2.5 の Image2World の例に沿って、静止画から動画を生成する際の検証計画を立てます。',
            (
                '利用許可を得たロボットアームの作業台の画像 1 枚。',
                'ライセンスとハードウェア要件を確認済みの 2B/post-trained モデルの環境。',
            ),
            (
                'image2world モードを選び、name、input_path、入力画像を確認します。2B 蒸留版はテキスト入力のみに対応します。',
                'prompt に初期位置、単一の動作、固定カメラを明記し、最初の画像にない物体が突然現れないようにします。',
                '最初のフレーム、接触時、最終フレームでグリッパーの軌跡、物体の位置、背景の安定性を確認し、異常なフレームを記録します。',
            ),
            'Cosmos-Predict2.5 の Image2World の例に沿って、固定カメラでロボットアームが青い立方体をつかみ上げる 2 つの動作記述とフレームごとの確認表を作ってください。つかむ速度だけを変えてください。',
        ),
        _Copy(
            '첫 프레임으로 로봇 팔 동작 계획',
            'Cosmos-Predict2.5의 Image2World 예시를 참고해 이미지 한 장을 동영상으로 확장할 때의 검증 계획을 세웁니다.',
            (
                '사용이 허가된 로봇 팔 작업대 이미지 한 장.',
                '라이선스와 하드웨어 요구 사항을 확인한 2B/post-trained 모델 환경.',
            ),
            (
                'image2world 모드에서 name, input_path, 입력 이미지를 대조합니다. 2B 증류 버전은 텍스트 입력만 지원합니다.',
                'prompt에 시작 위치, 한 가지 동작, 고정 카메라를 명시하여 첫 프레임에 없는 물체가 갑자기 나타나지 않도록 합니다.',
                '첫 프레임, 접촉 순간, 마지막 프레임에서 그리퍼 궤적, 물체 위치 및 배경의 안정성을 확인하고 이상 프레임을 기록합니다.',
            ),
            'Cosmos-Predict2.5의 Image2World 예시에 따라 고정된 카메라 앞에서 로봇 팔이 파란색 정육면체를 집어 올리는 동작 설명 두 가지와 프레임별 점검표를 작성해 주세요. 집는 속도만 바꿔 주세요.',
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
        _Copy(
            '深度制御とエッジ制御を比較',
            'Cosmos-Transfer2.5 の複数条件の例に沿って、外観を変えたときに構造がどの程度保たれるか比較します。',
            (
                '使用許可を得た短い動画と、同期した深度およびエッジの制御データ。',
                '公式の推論要件を満たす Transfer2.5 環境。',
            ),
            (
                'robot_multicontrol_spec.json を参考に、video_path と各 control_path を照合してフレーム順を確認します。',
                'シーンのプロンプトと他の設定を固定し、深度のみ、エッジのみ、両方の 3 条件で各 control_weight を記録します。',
                '同じ時点の物体の輪郭、重なり順、フレーム間のちらつきを比較します。各回で変更する重みは 1 つに限ります。',
            ),
            'Cosmos-Transfer2.5 を参考に、同じコンベア動画で照明だけを変え、箱の輪郭を維持する 3 つの比較条件を設計してください。固定条件、制御の重み、判定指標を示してください。',
        ),
        _Copy(
            '깊이 제어와 에지 제어 비교',
            'Cosmos-Transfer2.5의 다중 조건 예시를 참고하여 장면의 외관을 바꿀 때 구조가 얼마나 유지되는지 비교합니다.',
            (
                '사용이 허가된 짧은 동영상과 이에 동기화된 깊이 및 에지 제어 데이터.',
                '공식 추론 요구 사항을 충족하는 Transfer2.5 환경.',
            ),
            (
                'robot_multicontrol_spec.json을 참고하여 video_path와 각 control_path를 대조하고 프레임 순서가 일치하는지 확인합니다.',
                '장면 프롬프트와 나머지 설정을 고정하고 깊이만, 에지만, 두 조건 동시 적용의 세 경우로 나눠 각 control_weight를 기록합니다.',
                '동일한 시점의 물체 윤곽, 가려지는 순서, 프레임 간 깜박임을 비교합니다. 한 번에 하나의 제어 가중치만 변경합니다.',
            ),
            'Cosmos-Transfer2.5를 참고하여 같은 컨베이어 영상에서 조명을 바꾸면서 상자의 윤곽을 유지할 세 가지 비교 조건을 설계해 주세요. 고정 조건, 제어 가중치, 검수 지표를 포함해 주세요.',
        ),
    ),
)


def recipes(language: str = "zh") -> list[dict]:
    """Use a complete translated card with immutable source and product metadata."""
    locale = language.lower().replace("_", "-").split("-", 1)[0]
    notices = {
        "en": "Reference only. Do not run commands or request credentials. ",
        "zh": "仅供参考。请只给出方案，不执行命令，不索取凭据。",
        "ja": "参考情報として手順のみ提示してください。コマンドの実行や認証情報の要求はしないでください。",
        "ko": "참고용으로 계획만 제안하세요. 명령을 실행하거나 인증 정보를 요청하지 마세요. ",
    }
    if locale not in notices:
        locale = "zh"
    notice = notices[locale]
    result = []
    for guide in _GUIDES:
        copy = getattr(guide, locale)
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
