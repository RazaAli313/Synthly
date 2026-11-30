from typing import Literal, get_args

from pydantic import BaseModel, Field, model_validator

Source = Literal["ieee", "acm", "scopus", "sciencedirect", "arxiv", "springer"]


class SearchRequest(BaseModel):
    query: str = Field(default="", max_length=4000)
    sources: list[Source] = Field(default_factory=lambda: list(get_args(Source)), min_length=1)
    year_from: int | None = Field(default=None, ge=1000, le=9999)
    year_to: int | None = Field(default=None, ge=1000, le=9999)

    @model_validator(mode="after")
    def validate_year_range(self) -> "SearchRequest":
        if self.year_from is not None and self.year_to is not None:
            if self.year_from > self.year_to:
                raise ValueError("The first year must be earlier than or equal to the last year.")
        return self


class Publication(BaseModel):
    id: str
    title: str
    authors: list[str]
    year: int
    venue: str
    doi: str | None
    sources: list[Source]


class RankedPublication(Publication):
    rank: int


class SearchResponse(BaseModel):
    corpus: Literal["sample"] = "sample"
    publications: list[RankedPublication]
