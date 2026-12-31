# Local CosyVoice3 voices

The native OpenAI-compatible proxy can supply operator-managed reference speech to a specific local deployment. The feature is off until a server operator sets `TOKENFLASH_SPEECH_PRESETS` to a private, read-only JSON file and restarts the server. It requires no changes to the inference process or its weights.

Use reference recordings authorized for synthesis. Keep them outside the repository, static web files, tracing attributes and user-visible model metadata. Convert each recording to a mono PCM16 WAV at 16 kHz and retain 1 to 30 seconds of clean speech. Provide a matching transcript. The example below uses local files and prints no audio.

```python
import base64
import json
import os
from pathlib import Path

os.umask(0o077)
cfg = dict(
    route_id=8, route_name="example-route",
    model_id=8, model_name="example-deployment", voices=[]
)
for name in ("female", "male"):
    cfg["voices"].append(dict(
        name="tokenflash-" + name,
        transcript=Path(name + ".txt").read_text(encoding="utf-8").strip(),
        wav=base64.b64encode(Path(name + ".wav").read_bytes()).decode("ascii"),
    ))
with open("voices.json", "x", encoding="utf-8") as output:
    json.dump(cfg, output, ensure_ascii=False)
```

- Replace both IDs and names with the actual route and deployment. Use a single-target local route. Only requests routed to the configured deployment can use the references.
- Include one or both voice IDs. The first is the default for requests with an empty or missing voice. Mount the file only into the server with read access for the service user. Files are validated and cached per process.
- After a restart, `GET /v1/models?with_meta=true` returns the supported voice identifiers and adapter on this route. The authenticated client can pass an identifier as `voice` to `POST /v1/audio/speech`. Operator reference audio and transcripts are added after route authorization to the worker request only.
- Custom samples take precedence and require both `ref_audio` and `ref_text`. Other registered voice names pass through to the inference engine. Keep body logging disabled for speech requests.
- Check generation, playback, model switching and streamed PCM after a change. Unset the environment variable and restart to remove these defaults. An unavailable or malformed configuration disables these presets without exposing its contents.
