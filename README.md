# Athena

Athena builds a versioned scholarly corpus offline and lets researchers search it at runtime with Boolean clauses, BM25, vector search, and GraphRAG. The first corpus follows the [locked TOSEM search profiles](docs/sources.md) for six scholarly databases.

## Python project

Use Python 3.12 and run `uv sync --locked` from the repository root. Put typed records, query plans, and model configuration in `src/athena/models/`. Put workflow and application logic in `src/athena/services/`. FastAPI routes and Celery tasks call the services through their typed interfaces.

### Run the local preview

Run `npm --prefix frontend ci` once. Start `npm --prefix frontend run dev -- --port 5173`, then run `uv run --locked uvicorn athena.api:app --port 8002` in a second terminal. Open [Athena](http://127.0.0.1:5173/) or the [FastAPI schema](http://127.0.0.1:8002/docs).

The preview searches synthetic records with Boolean clauses and database and year filters. It supports missing-DOI review and CSV export. Rows shown in the preview are sample data. The live scholarly corpus and hybrid ranking will be connected through the same API.

### Secrets and background jobs

The local `.env` contains only `INFISICAL_CLIENT_ID` and `INFISICAL_CLIENT_SECRET`. FastAPI and Celery workers use the [Infisical Python SDK](https://infisical.com/docs/sdks/languages/python) to authenticate through a machine identity and load the secrets their process needs. The Infisical project and environment are deployment settings. Publisher and model API keys, the Redis connection URL, and telemetry credentials come from Infisical. Browser code receives only public configuration.

Celery runs long-running ingestion, indexing, and export jobs with [Redis as the broker](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html) and task-status backend. Queue messages carry job IDs and small inputs. Artifacts and corpus manifests go into the run workspace. A retried job uses its existing run ID.

## Architecture

```mermaid
flowchart LR
    subgraph Offline["Offline ingestion · LangGraph"]
        A["IEEE Xplore · ACM Digital Library · Scopus<br/>ScienceDirect · arXiv · Springer Nature"] --> B["Main Retrieval Agent<br/>Combine source subagent batches"]
        B --> C["Normalize records and group by DOI"]
        C --> D["Versioned corpus<br/>BM25 index, vector index, publication graph"]
    end
    subgraph Runtime["Runtime retrieval · LangGraph"]
        E["React interface"] --> F["FastAPI"]
        F --> G["Query Construction Agent<br/>Validated Boolean plan"]
        G --> H["Filtered BM25"]
        G --> I["Filtered vector search"]
        H --> J["DOI-aware RRF"]
        I --> J
        J --> K["Graph expansion<br/>Citations and connected evidence"]
        K --> L["Consolidate and export ranked CSV"]
    end
    D --> H
    D --> I
    D --> K
```

[Download the workflow diagram](docs/workflow.png).

The offline graph has one source subagent per database. Each returns a batch of raw records, provenance, and a source status. The Main Retrieval Agent combines those batches. Normalization converts CSV, BibTeX, and API responses into searchable records. Indexing publishes the lexical index, vector index, and publication graph against the same corpus version.

The runtime graph compiles explicit Boolean input deterministically. The model can assist with interpretation and semantic query text, and typed validation ensures that explicit fields, clauses, and exclusions survive. Both retrievers use the same eligibility rules. Each DOI contributes at most once per ranked list before reciprocal rank fusion. GraphRAG uses the highest-ranked matches as seeds and follows verified citation links from ingested records. Connected evidence includes its relationship and source. Any graph-expanded record included as a search hit must also satisfy the user's filters.

The final CSV has one row per normalized DOI and a row for each DOI-less source record. Every row carries source provenance. A separate CSV lists DOI-less records for review. The run manifest records the effective query, source coverage, corpus version, and result counts.

## Stack and model configuration

Use **React** for the frontend, **FastAPI** for the backend, **LangGraph** for both execution graphs, and **uv** for the Python environment and dependency lock.

| Role | Initial choice |
| --- | --- |
| Query construction LLM | GroqCloud with `openai/gpt-oss-20b`, which supports [strict structured output](https://console.groq.com/docs/structured-outputs). |
| Embeddings | Local Ollama with the installed `qwen3-embedding:0.6b`, using 1,024 dimensions for corpus and query vectors. [Ollama model](https://ollama.com/library/qwen3-embedding) · [Qwen model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B). |

The [Groq API reference](https://console.groq.com/docs/api-reference) lists chat and responses endpoints. Athena uses an independent embedding provider. Connect model clients at graph construction and select them through chat provider and model settings. Groq is first. OpenAI, Hugging Face, and local Ollama Qwen are subsequent provider choices behind the same typed query interface. Chat switches reuse the indexed vectors. Changing the embedding model, dimensions, or input format requires a new corpus index. Model comparisons follow workflow validation.

## Evaluation and observability

- **Ingestion evals.** Start with a reproducible arXiv fixture. Add cases for pagination, empty results, retries, authentication failures, and a partial run that preserves successful source batches. Check manifest counts and provenance against the fixtures.
- **Search and export evals.** Version the query cases and relevance judgments with the code. Check Boolean and field fidelity, DOI deduplication, missing-DOI retention, and citation provenance. Compare BM25, vector search, RRF, and GraphRAG expansion with Recall@k and nDCG@k.
- **Model evals.** Once the baseline works, compare Groq, OpenAI, Hugging Face, and Ollama against the same query cases and corpus snapshot. Record valid query-plan rate, Boolean fidelity, latency, and cost where available. Keep the local eval runner reproducible and publish experiment scores to [Langfuse Datasets](https://langfuse.com/docs/evaluation/get-started/offline) when configured.
- **Langfuse traces.** Trace ingestion and runtime LangGraph runs, source subagents, retrieval stages, and model calls. Record run ID, corpus version, counts, timings, retries, and model usage where available. Keep provider credentials, raw publisher responses, and full text out of telemetry. [Langfuse LangGraph integration](https://langfuse.com/integrations/frameworks/langchain).
- **Sentry errors and alerts.** Capture unexpected FastAPI and ingestion worker exceptions and React crashes. Include environment, release, and run ID where available. Configure new or regressed crash alerts during staging setup and verify delivery with a controlled staging error. [FastAPI SDK](https://docs.sentry.io/platforms/python/integrations/fastapi/) · [React SDK](https://docs.sentry.io/platforms/javascript/guides/react/) · [Sentry alerts](https://docs.sentry.io/product/monitors-and-alerts/alerts/).

## Upstream implementation skills

Use the [official FastAPI skill](https://github.com/fastapi/fastapi/blob/05e6df7e906c3decba377c37548019973f40bf15/fastapi/.agents/skills/fastapi/SKILL.md) for typed API contracts, dependencies, and route structure. Use [Vercel Engineering’s React Best Practices skill](https://github.com/vercel-labs/agent-skills/blob/5a37a6329fbad3666c3207392a6a7c0110e92efb/skills/react-best-practices/SKILL.md) for the React client, with emphasis on request waterfalls, derived state, and render performance. Read these skills and relevant references from their upstream sources. After implementation and tests, use [Anthropic’s Claude Code Review plugin](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/code-review) to review the feature PR before merging into `develop`.

## Branch workflow

| Branch | Role |
| --- | --- |
| `main` | Stable foundation and releases. |
| `develop` | Drawn from `main`. Base and merge target for implementation work. |
| `feat/frontend`, `feat/backend` | Separate React and FastAPI work from `develop`. |
| `feat/*`, `enh/*`, `fix/*`, `hotfix/*` | Features, enhancements, normal fixes, and urgent fixes. Use `develop` as the base and merge target. |
| `local/integration` | Local branch for assembling and verifying frontend and backend together before pushing the integrated commit. |
| `stage` | Remote branch for the tested integration commit and staging deployment. |

Start each integration from the current shared base, merge the frontend and backend work locally, and test the combined build. Push the verified local commit with `git push origin local/integration:stage`. Keep staging history fast-forwardable by incorporating the previous staged history when necessary.
