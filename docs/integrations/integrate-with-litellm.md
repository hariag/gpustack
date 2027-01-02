# Integrate with LiteLLM

Connect LiteLLM to a chat route on TokenFlash through the OpenAI-compatible API. For document search, add an embedding route separately.

## Deploying Models in TokenFlash

1. Under **Model Service → Deployments**, deploy a chat model and enable its route. For example, use `qwen3-8b` for chat and `bge-m3` for embeddings. Wait for the replicas to become ready. You can also use an existing route.

2. Go to **Gateway → Routes**. Open **API Access Info** for the route. Copy the API URL and the exact model ID that clients must send. A route name can differ from a deployment name. Verify access in **Playground**.

## Create an API Key in TokenFlash

In **Access Control → API Keys**, create a dedicated key with model access. Limit it to the routes you intend to use and choose an expiration date. Copy the key when you save it. Keep it in the application’s credential store.

## Integrating TokenFlash into LiteLLM

Open the LiteLLM proxy admin UI and choose **Models + Endpoints → Add Model**. Use the [OpenAI-compatible provider](https://docs.litellm.ai/docs/providers/openai_compatible). For a route named `qwen3-8b`, set `model` to `openai/qwen3-8b` and `api_base` to the actual base URL, including `/v1`. Store the TokenFlash credential in `api_key`. Give clients a separate LiteLLM key.

![litellm-dashboard](../assets/integrations/litellm-1.png)

![litellm-add-model2](../assets/integrations/litellm-3.png)

Use the LiteLLM Playground to send a short chat message through the public model alias. Check the selected route in TokenFlash request audit.

![litellm-chat1](../assets/integrations/litellm-4.png)
