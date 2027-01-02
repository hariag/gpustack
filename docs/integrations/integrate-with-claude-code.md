# Integrate with Claude Code

Claude Code is a coding agent from Anthropic. Connect it to a compatible TokenFlash model route, then verify the integration by building a small, offline token usage calculator.

## Prerequisites

- One or more GPUs with at least 100 GB of VRAM in total
- TokenFlash installed and running
- Access to Hugging Face or ModelScope to download model files

!!! note

    In this guide, a single NVIDIA H200 GPU is used to serve the `Qwen3-Coder-Next` model with FP8 quantization.

## Deploy the Model

1. In the TokenFlash UI, navigate to the **Model Service → Catalog** page.

2. Search for `Qwen3-Coder-Next` and deploy the model using the default configuration.

3. Once deployed, the model is ready for inference using the Anthropic-compatible API.

## Create an API Key

1. Navigate to the **Access Control** > **API Keys** page, then click **Add API Key**.

2. Enter a name, then click **Save**.

3. Copy the API key and save it for later use.

## Install Claude Code

Follow the [Claude Code documentation](https://github.com/anthropics/claude-code) to install Claude Code on your system.

## Install CC-Switch (Optional)

To easily switch between different model providers, you can use CC-Switch or similar tools. This step is optional—you can also configure Claude Code manually or use another tool of your choice.

Install [CC-Switch](https://github.com/farion1231/cc-switch) following its documentation.

## Configure Claude Code with TokenFlash

1. Open CC-Switch and add a custom provider with the following settings:

   - **Provider Name**: `TokenFlash`
   - **API Endpoint**: Your TokenFlash server URL
   - **API Key**: The API key you created earlier

2. Configure all models to use `qwen3-coder-next`.

## Test the Integration

1. Create a new directory and start Claude Code:

   ```bash
   mkdir token-usage-demo && cd token-usage-demo
   claude
   ```

2. Verify that the configuration is correct by using the `/status` command.

3. Ask Claude Code to write a self-contained HTML file that calculates uncached input, total tokens and the cache hit rate. Supply input, cached input and output counts. The cached count is a subset of the input. Validate non-negative integer counts and reject a cached count greater than the input. Use 0% when the input is zero.

4. Open the HTML file in a browser and check these examples. Use synthetic data only.

| Input | Cached input | Output | Uncached input | Total | Hit rate |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 400 | 200 | 600 | 1,200 | 40% |
| 0 | 0 | 20 | 0 | 20 | 0% |
| 50 | 80 | 10 | Reject | — | — |

## Conclusion

For the first row, subtract 400 from 1,000 to get 600 uncached input tokens. Add 200 output tokens to the full input to get 1,200 tokens. The cache hit rate is 400 divided by 1,000. If the result differs, check how the generated code handles cached tokens.
