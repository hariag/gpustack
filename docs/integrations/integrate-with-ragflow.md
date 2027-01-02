# Integrate with RAGFlow

Connect RAGFlow to a chat route on TokenFlash through the OpenAI-compatible API. For document search, add an embedding route separately.

## Deploying Models

1. Under **Model Service → Deployments**, deploy a chat model and enable its route. For example, use `qwen3-8b` for chat and `bge-m3` for embeddings. Wait for the replicas to become ready. You can also use an existing route.

2. Go to **Gateway → Routes**. Open **API Access Info** for the route. Copy the API URL and the exact model ID that clients must send. A route name can differ from a deployment name. Verify access in **Playground**.

## Create an API Key

In **Access Control → API Keys**, create a dedicated key with model access. Limit it to the routes you intend to use and choose an expiration date. Copy the key when you save it. Keep it in the application’s credential store.

## Integrating TokenFlash into RAGFlow

1. In RAGFlow, open **Model providers**, select [OpenAI-API-Compatible](https://ragflow.io/docs/v1.0.0-rc2/faq) and choose the chat model type. Register the embedding model separately if your version supports it.

2. Set the model ID to the route name, paste the dedicated API key and enter the API base URL, for example `https://inference.example.com/v1`. Include `/v1` once. Leave out `/chat/completions` and `/embeddings`. Replace the example host with the host and port reachable from the application. Inside a container, `localhost` refers to that container.

3. Save and test with a short, non-sensitive question. Saving a model configuration may send a billable request. For a 401 or 403, check the key’s expiration, organization and permitted routes. For a 404, check the model ID and URL prefix.

## Using the Models

In **Dataset**, select the embedding model before importing a test document. After parsing, verify that retrieval returns the relevant passage. In **Chat**, select the chat model and attach the dataset. Ask a question and check the cited passage.
