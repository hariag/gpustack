# Integrate with Dify

Connect Dify to a chat route on TokenFlash through the OpenAI-compatible API. For document search, add an embedding route separately.

## Deploying Models

1. Under **Model Service → Deployments**, deploy a chat model and enable its route. For example, use `qwen3-8b` for chat and `bge-m3` for embeddings. Wait for the replicas to become ready. You can also use an existing route.

2. Go to **Gateway → Routes**. Open **API Access Info** for the route. Copy the API URL and the exact model ID that clients must send. A route name can differ from a deployment name. Verify access in **Playground**.

## Create an API Key

In **Access Control → API Keys**, create a dedicated key with model access. Limit it to the routes you intend to use and choose an expiration date. Copy the key when you save it. Keep it in the application’s credential store.

## Integrating TokenFlash into Dify

1. In the Dify marketplace install [OpenAI-API-compatible](https://marketplace.dify.ai/plugin/langgenius/openai_api_compatible). In **Settings → Model Provider**, open that provider and add each model separately. For chat, choose **LLM** and **Chat** mode.

2. Set the model ID to the route name, paste the dedicated API key and enter the API base URL, for example `https://inference.example.com/v1`. Include `/v1` once. Leave out `/chat/completions` and `/embeddings`. Replace the example host with the host and port reachable from the application. Inside a container, `localhost` refers to that container.

3. Save and test with a short, non-sensitive question. Saving a model configuration may send a billable request. For a 401 or 403, check the key’s expiration, organization and permitted routes. For a 404, check the model ID and URL prefix.

Select the chat model in **Studio**. For retrieval, create a knowledge base in **Knowledge**, choose the embedding model and import a test document. Connect it to the app and ask a question answered by the document. Enable vision only for a route that accepts images.
