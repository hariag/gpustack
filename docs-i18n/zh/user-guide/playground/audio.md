---
translation_status: translated
---

# 语音合成 { #audio-playground }

语音合成页面是用于测试和探索 TokenFlash 文本转语音（TTS）及语音转文本（STT）API 的专用空间。它支持以交互方式将文本转换为音频、将音频转换为文本，自定义参数，并查看便于集成 API 的代码示例。

## 文本转语音 { #text-to-speech }

切换到 "Text to Speech" 选项卡，测试 TTS 模型。

### 选择预设声音或参考音频 { #use-a-preset-or-a-reference-voice }

使用 CosyVoice3 时，可选择可用的预设声音，也可自定义。选择预设声音无需上传参考音频。自定义时，请上传获准使用的录音，填写与录音一致的参考文本。若有可用的转写模型，也可以先自动转写并核对。参考音频和参考文本均为必填项。请在主输入框填写希望合成的新内容。

### 输入文本 { #text-input }

输入要转换的文本，然后单击 **提交** 按钮生成对应语音。

![文本转语音](../../assets/playground/text-to-speech.png)

### 选择模型 { #select-model }

单击体验中心右上角的模型下拉菜单，选择 TokenFlash 中可用的 TTS 模型。

### 自定义参数 { #customize-parameters }

自定义音频输出的声音和格式。

!!! tip

    不同模型支持的声音可能不同。

### 查看代码 { #view-code }

尝试不同输入文本和参数后，单击 **查看代码** 按钮，查看如何使用相同输入调用 API。提供 `curl`、`Python` 和 `Node.js` 代码示例。

## 语音转文本 { #speech-to-text }

切换到 "Speech to Text" 选项卡，测试 STT 模型。

### 语音处理任务 { #speech-operations }

请先选择任务，再提供输入。默认任务为语音转写。其余三项需要支持相应功能的增强版 FunASR 模型。若页面提示能力不匹配，请切换模型或返回转写任务。

| 任务 | 输入和结果 | API |
| --- | --- | --- |
| 语音转写 | 将音频文件或录音转写为文字。 | `POST /v1/audio/transcriptions` |
| FSMN-VAD | 检测音频中的语音片段并返回起止时间。 | `POST /v1/audio/vad` |
| CT-PUNC | 输入纯文本，恢复标点。无需上传音频。 | `POST /v1/text/punctuation` |
| CAM++ | 按说话人标签划分时间段。标签仅用于区分说话人，不能确认真实身份。 | `POST /v1/audio/diarization` |

音频请求使用多部分表单，提交 `model` 和 `file`。恢复标点时，使用 JSON 提交 `model` 和 `text`。模型字段填写模型路由名。

### 提供音频文件 { #provide-audio-file }

可以通过两种方式提供需要转录的音频：

1. **上传音频文件**
2. **在线录音**

!!! note

    如果无法在线录音，可能由以下原因导致：

    1. 通过 HTTPS 或 `http://localhost` 访问时，必须在浏览器中启用麦克风权限。
    2. 通过 `http://{host IP}` 访问时，浏览器可能无法使用麦克风。请改用 HTTPS 地址。

    如果无法录音，可以直接上传音频文件。

![语音转文本](../../assets/playground/speech-to-text.png)

### 选择模型 { #select-model_1 }

单击体验中心右上角的模型下拉菜单，选择 TokenFlash 中可用的 STT 模型。

### 复制文本 { #copy-text }

复制模型生成的转录结果。

### 自定义参数 { #customize-parameters_1 }

为音频文件选择合适的语言，以提高转录准确率。

### 查看代码 { #view-code_1 }

尝试不同音频文件和参数后，单击 **查看代码** 按钮，查看如何使用相同输入调用 API。提供 `curl`、`Python` 和 `Node.js` 代码示例。
