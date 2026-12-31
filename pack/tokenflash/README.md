# TokenFlash media runners

The server exposes document recognition and speech operations through the same
authenticated model routes used by the OpenAI compatibility API. Each operation
uses the caller's model permissions. The server selects the worker, keeps all
layout and region requests on that worker, and attributes usage to the original
model route.

## Build

From the checkout root, build the image for each inference backend and make it
available on the workers that will run the deployment.

```sh
docker build -t tokenflash/runner:mineru-0.32.0 -f pack/tokenflash/Dockerfile.mineru pack/tokenflash
docker build -t tokenflash/runner:funasr-0.0.21 -f pack/tokenflash/Dockerfile.funasr pack/tokenflash
```

## Document recognition

Use the MinerU image with vLLM 0.32.0 and a MinerU 2.5 vision checkpoint. Select
the OCR category and set `meta.tokenflash.ocr_profile` to `mineru`. Keep the
runner's V1 model execution setting for the custom logits processor. Add these
backend parameters, then size the context and GPU memory for the selected device.

```text
--logits-processors mineru_vl_utils:MinerULogitsProcessor
--no-enable-prefix-caching
--max-model-len=8192
--max-num-seqs=1
```

`POST /v1/ocr/file_parse` accepts multipart `model` and repeated `files`
fields. Send up to eight JPEG, PNG or WebP images, at most 20 megapixels each
and 32 MiB combined. The optional booleans `table_enable`, `formula_enable`,
`return_md` and `return_middle_json` default to true. Pages retain input order.
Bounding boxes contain normalized left, top, right and bottom coordinates. The
top-level usage aggregates the worker requests made for the whole document.

For DeepSeek OCR and Unlimited OCR, use the ordinary vision chat endpoint.
The web client rasterizes selected PDF pages locally for these profiles.

## Speech recognition

Use the FunASR image with VoxBox 0.0.21, the speech-to-text category and a model
directory containing `paraformer-zh`, `fsmn-vad`, `ct-punc` and `cam-plus`
checkpoints. Mount the parent directory so all four components are visible.
Declare these capabilities in the deployment metadata.

```json
{
  "tokenflash": {
    "audio_profile": "funasr_customer_compatible",
    "customer_asr_compatible": true,
    "supports_streaming": false,
    "supports_timestamp": true,
    "supports_speaker_embedding": true,
    "languages": ["zh"]
  }
}
```

| Method and path | Request | Result |
| --- | --- | --- |
| POST /v1/audio/transcriptions | multipart model and file | transcript, optionally segments and diagnostics |
| POST /v1/audio/vad | multipart model and file | voice activity intervals in seconds |
| POST /v1/text/punctuation | JSON model and text | punctuated text |
| POST /v1/audio/diarization | multipart model and file | speaker segments and speaker identifiers |

Use `response_format=verbose_json` for timestamps, `return_spk_embedding=true`
for optional speaker vectors, and `return_diagnostics=true` to inspect
deduplication. Set `enhance=false` to disable enhancement or `enable_dedup=false`
to disable only deduplication. The optional `hotword` field accepts inline
terms. For deterministic corrections, send one literal `source=>target` pair
per line in `postprocess_hotwords`. Corrections apply once to display text,
preserving the original transcript and timing.

Run `uv run pytest tests/routes/test_inference_media.py tests/tokenflash` to
exercise the adapters and runner with local fixtures. The tests do not require
a GPU or downloaded weights.
