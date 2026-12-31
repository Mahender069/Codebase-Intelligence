# Free or free-tier hosted embedding platforms

Checked on 30 December 2026. “Free” means a limited allowance or trial; every
provider can change quotas, model availability, or account requirements. Do not
put API keys in source control.

## Best candidates for this project

| Platform | Free allowance | API/model notes | Migration effort |
|---|---|---|---|
| [Jina AI Embeddings](https://jina.ai/api-key) | 10 million free tokens on a user-created key; free tier is listed at 100 RPM and 100,000 TPM | OpenAI-style `POST /v1/embeddings`; Jina recommends code models such as `jina-code-embeddings-0.5b` or `jina-embeddings-v5.1-omni-small` | Low |
| [Voyage AI](https://docs.voyageai.com/docs/faq) | First 200 million tokens free per account; specialized models such as `voyage-code-2` have a 50 million token free tier | Dedicated embedding API; supports `input_type=query/document`; `voyage-4-nano` can produce 1024-dimensional vectors | Medium |
| [Cohere Embed](https://docs.cohere.com/docs/how-does-cohere-pricing-work) | Trial API keys are free but limited; Cohere documents 2,000 embed inputs/minute for trial keys | Strong hosted embedding/reranking ecosystem, but request/response format is Cohere-specific | Medium |
| [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/) | 10,000 neurons/day on the Workers Free plan | Hosted models through Cloudflare REST/bindings; model availability varies, and some models require a paid plan | Medium/High |
| [Hugging Face Inference Providers](https://huggingface.co/docs/inference-providers/en/pricing) | Free users receive a small monthly credit currently listed as $0.10; PRO users receive more | Many open models behind one router, but usage after credits is paid and provider/model availability changes | Medium |

## Recommendation order

1. **Jina AI** — simplest replacement for the current Mistral HTTP client and
   explicitly offers a free embedding allowance. Use a code-oriented model for
   this code-repository RAG system.
2. **Voyage AI** — the largest documented free allowance and good retrieval
   controls, but verify whether account billing setup is required before relying
   on it.
3. **Cohere** — useful if reranking is also desired, with a free trial key, but
   it requires a separate adapter.
4. **Cloudflare Workers AI** — attractive if Cloudflare is already available;
   less convenient for this backend because model access and deployment are
   Cloudflare-specific.
5. **Hugging Face** — good for experimentation, but the free allowance is small
   for indexing a repository and is not a dependable long-term free service.

## Important migration constraint

Embedding vectors from different model families are not interchangeable. When
switching away from Mistral, delete/rebuild the existing vector index and embed
both repository chunks and queries with the same new model. Do not mix old
Mistral vectors with new provider vectors.

## Proposed project configuration

The cleanest next adapter would be:

```text
EMBEDDING_PROVIDER=jina
JINA_API_KEY=...
JINA_EMBEDDING_MODEL=jina-code-embeddings-0.5b
JINA_EMBEDDING_DIMENSIONS=<model-supported dimension>
```

The dimension must match the model response and the PostgreSQL/pgvector column.
Before migration, test one embedding request, confirm its vector length, then
reindex `BlogApplication` and rerun the retrieval metrics.

