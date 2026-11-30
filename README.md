# Athena

Athena builds a versioned scholarly corpus offline and lets researchers search it at runtime with Boolean clauses, BM25, vector search, and GraphRAG. The first corpus follows the [locked TOSEM search profiles](docs/sources.md) for six scholarly databases.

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
