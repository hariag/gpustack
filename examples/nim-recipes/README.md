# Model-Free NIM serving recipes

These small examples target a single NVIDIA A10 with Qwen/Qwen3-0.6B. Each file contains only engine settings. Select the image, model repository, revision and available GPU in the deployment form. Tune the memory fractions and concurrency for your actual free VRAM.

| Recipe | Model-Free NIM | Runtime |
| --- | --- | --- |
| [vllm.yaml](vllm.yaml) | vLLM 3.0.4 | Eager execution, up to 8 sequences |
| [sglang.yaml](sglang.yaml) | SGLang 2.1.9 | 4096-token context, up to 8 requests |

1. Open **Model Catalog → Recipes → NIM** and create a recipe in your organization. Match the engine to the example.
2. Upload the YAML or import the public HTTPS raw URL at an immutable Git commit. Do not put credentials in the URL or YAML. Review the contents and digest, validate and publish a version.
3. Choose **Deploy**, select an authorized Model-Free NIM image, and use a public ModelScope or Hugging Face repository. For SGLang, select a matching profile from the image's profile list if auto-selection fails.
4. Check the resolved image, model revision, GPU and recipe digest. Submit one replica and verify readiness and a chat completion before increasing capacity.

The Worker verifies the recipe digest and mounts the YAML read-only through `NIM_CONFIG_FILE`. Model files are supplied separately through `NIM_MODEL_PATH`. Turning on the public HF mirror pins the repository commit for the deployment. The mirror supports whole, public, ungated repositories only. Keep SDK credentials out of the model environment.
