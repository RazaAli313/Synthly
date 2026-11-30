from fastapi import FastAPI, HTTPException

from athena.models.literature import SearchRequest, SearchResponse
from athena.services.sample_search import search_sample

app = FastAPI(title="Athena")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/workspace")
def workspace() -> SearchResponse:
    return SearchResponse(publications=search_sample(SearchRequest()))


@app.post("/api/search")
def search(criteria: SearchRequest) -> SearchResponse:
    try:
        return SearchResponse(publications=search_sample(criteria))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
