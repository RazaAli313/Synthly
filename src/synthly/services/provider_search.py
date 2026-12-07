import json
import os
import re
from collections import ChainMap
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree.ElementTree import ParseError

from dotenv import dotenv_values

from synthly.services.paper_search import SearchUnavailable, arxiv_papers, clean_keywords, keyword_query, normalize_paper


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Publisher credentials may be in headers or query parameters.
        return None


SECTIONS = {
    "default": "Database default",
    "title": "Title",
    "abstract": "Abstract",
    "keywords": "Publication keywords",
    "full-text": "Full article",
}
_FIELDS = {
    "arxiv": {"default": ("ti", "abs"), "title": ("ti",), "abstract": ("abs",)},
    "ieee": {"default": "querytext", "title": "article_title", "abstract": "abstract", "keywords": "index_terms"},
    "scopus": {"default": "TITLE-ABS-KEY", "title": "TITLE", "abstract": "ABS", "keywords": "KEY"},
    "sciencedirect": {"default": "qs", "title": "title", "full-text": "qs"},
    "springer": {"default": "", "title": "title:", "keywords": "keyword:"},
    "acm": {"default": "query.bibliographic", "title": "query.bibliographic"},
}


@dataclass(frozen=True)
class SearchPage:
    records: list[dict[str, str]]
    has_more: bool = True
    scanned: int | None = None
    total: int | None = None


def load_sources() -> dict:
    config = Path("config/sources.json")
    return {row["id"]: row for row in json.loads(config.read_text(encoding="utf-8"))["sources"]}


def supports_section(source: str, section: str) -> bool:
    return section in _FIELDS[source]


def load_env():
    return ChainMap(os.environ, dotenv_values(".env", interpolate=False))


def _json(endpoint, *, params=None, headers=None, body=None):
    headers = {"Accept": "application/json", "User-Agent": "SynthlyLiteratureSearch/0.1", **(headers or {})}
    if body is not None:
        headers["Content-Type"] = "application/json"
    query = "?" + urlencode(params) if params else ""
    request = Request(endpoint + query, headers=headers,
                      data=json.dumps(body).encode() if body is not None else None,
                      method="PUT" if body is not None else "GET")
    with build_opener(_NoRedirects()).open(request, timeout=20) as response:
        return json.load(response)


def _offset_rows(fetch, limit, page_size, *, ceiling=None, pause=0):
    offset = 0
    while True:
        count = page_size if limit is None else min(page_size, limit - offset)
        if ceiling is not None:
            count = min(count, ceiling - offset)
        total, rows = fetch(offset, count)
        rows = rows[:count]
        if not rows and offset < total:
            raise SearchUnavailable("The provider ended pagination before all results were returned.")
        yield from rows
        offset += len(rows)
        if offset >= total or (limit is not None and offset >= limit):
            return
        if ceiling is not None and offset >= ceiling:
            raise SearchUnavailable(f"The provider’s {ceiling:,}-record search window was reached.")
        if pause:
            sleep(pause)


def _ieee(profile, field, query, limit, key):
    def page(offset, count):
        response = _json(profile["endpoint"], params={
            "apikey": key, field: query, "start_record": offset + 1, "max_records": count,
        })
        return int(response["total_records"]), response.get("articles", [])

    for row in _offset_rows(page, limit, 200):
        yield {
            "title": row["title"],
            "author": "; ".join(author["full_name"] for author in row.get("authors", {}).get("authors", [])),
            "year": str(row.get("publication_year", "")), "publication title": row.get("publication_title"),
            "doi": row.get("doi"), "url": row.get("html_url") or row.get("abstract_url"),
            "abstract": row.get("abstract"),
        }


def _scopus_entries(profile, query, limit, headers):
    page_size = 25

    def fetch(count, **paging):
        return _json(profile["endpoint"], params={"query": query, "count": count, "sort": "relevancy", **paging},
                     headers=headers)["search-results"]

    if limit is None or limit > 5000:
        try:
            response = fetch(page_size, cursor="*")
        except HTTPError as exc:
            if exc.code not in {400, 401, 403}:
                raise
        else:
            if response.get("cursor"):
                cursor = "*"
                retrieved = 0
                while True:
                    total = int(response["opensearch:totalResults"])
                    if retrieved >= total:
                        return
                    entries = response["entry"]
                    if not entries:
                        raise SearchUnavailable("Scopus ended pagination before all results were returned.")
                    yield from entries if limit is None else entries[:limit - retrieved]
                    retrieved += len(entries)
                    if retrieved >= total or (limit is not None and retrieved >= limit):
                        return
                    next_cursor = response.get("cursor", {}).get("@next")
                    if not next_cursor or next_cursor == cursor:
                        raise SearchUnavailable("Scopus ended pagination before all results were returned.")
                    cursor = next_cursor
                    sleep(0.12)
                    count = page_size if limit is None else min(page_size, limit - retrieved)
                    response = fetch(count, cursor=cursor)

    def page(offset, count):
        response = fetch(count, start=offset)
        total = int(response["opensearch:totalResults"])
        return total, response["entry"] if total else []

    yield from _offset_rows(page, limit, page_size, ceiling=5000, pause=0.12)


def _scopus(profile, query, limit, headers):
    for row in _scopus_entries(profile, query, limit, headers):
        yield {
            "title": row["dc:title"], "author": row.get("dc:creator"), "date": row.get("prism:coverDate"),
            "publication title": row.get("prism:publicationName"), "doi": row.get("prism:doi"),
            "url": next((link.get("@href") for link in row.get("link", []) if link.get("@ref") == "scopus"), ""),
            "abstract": row.get("dc:description"),
        }


def _sciencedirect(profile, field, query, limit, headers):
    def page(offset, count):
        show = next(size for size in (10, 25, 50, 100) if size >= count)
        response = _json(profile["endpoint"], headers=headers, body={
            field: query, "display": {"offset": offset, "show": show, "sortBy": "relevance"},
        })
        return int(response["resultsFound"]), response.get("results", [])

    for row in _offset_rows(page, limit, 100, ceiling=6000, pause=0.5):
        yield {
            "title": row["title"], "author": "; ".join(author["name"] for author in row.get("authors", [])),
            "date": row.get("publicationDate"), "publication title": row.get("sourceTitle"),
            "doi": row.get("doi"), "url": row.get("uri"),
        }


def _springer(profile, query, limit, key):
    def page(offset, count):
        response = _json(profile["endpoint"], params={"api_key": key, "q": query, "s": offset + 1, "p": count})
        return int(response["result"][0]["total"]), response["records"]

    for row in _offset_rows(page, limit, 25, pause=0.6):
        yield {
            "title": row["title"], "author": "; ".join(author["creator"] for author in row.get("creators", [])),
            "date": row.get("publicationDate"), "publication title": row.get("publicationName") or row.get("journalTitle"),
            "doi": row.get("doi") or row.get("identifier"),
            "url": next((entry.get("value") for entry in row.get("url", []) if entry.get("format") == "html"), ""),
            "abstract": row.get("abstract"),
        }


def _acm_pages(profile, field, keywords, limit, section):
    terms = [re.compile(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)") for term in keywords]
    page_size = min(limit, 500) if limit is not None and section != "title" else 500
    cursor = "*"
    matched = 0
    scanned = 0
    last_request = monotonic()
    while True:
        if cursor != "*" and monotonic() - last_request >= 300:
            raise SearchUnavailable("Crossref’s page cursor expired. Run the query again to retrieve more.")
        response = _json(profile["endpoint"], params={
            field: " ".join(keywords), "rows": page_size, "cursor": cursor,
            "select": "title,author,published,container-title,DOI,URL",
        })["message"]
        last_request = monotonic()
        records = response["items"]
        papers = []
        for row in records:
            if not row.get("title"):
                continue
            title = row["title"][0]
            if section == "title" and not all(term.search(" ".join(title.casefold().split())) for term in terms):
                continue
            papers.append(normalize_paper({
                "title": title, "publication title": next(iter(row.get("container-title", [])), ""),
                "author": "; ".join(author.get("name") or " ".join(filter(None, (author.get("given"), author.get("family"))))
                                     for author in row.get("author", [])),
                "year": str(row.get("published", {}).get("date-parts", [[""]])[0][0]),
                "doi": row.get("DOI"), "url": row.get("URL"),
            }, "ACM via Crossref"))
            matched += 1
            if limit is not None and matched >= limit:
                break
        scanned += len(records)
        cursor = response.get("next-cursor")
        has_more = len(records) == page_size and bool(cursor) and (limit is None or matched < limit)
        yield SearchPage(papers, has_more, scanned, response.get("total-results"))
        if not has_more:
            return
        sleep(1)


def open_provider_search(profile: dict, keywords: list[str], limit: int | None = None, key: str = "", token: str = "", *,
                         section: str = "default"):
    source = profile["id"]
    if limit is not None and limit < 1:
        raise SearchUnavailable("Choose a positive result limit.")
    if not supports_section(source, section):
        raise SearchUnavailable(f"{SECTIONS.get(section, section)} search is unavailable through this source’s API.")
    if profile.get("credential_env") and not key:
        raise SearchUnavailable(f"Configure {profile['credential_env']} in Streamlit Secrets or the local .env file.")

    field = _FIELDS[source][section]
    terms = clean_keywords(keywords)
    query = " AND ".join(f'"{term}"' for term in terms)
    headers = {"X-ELS-APIKey": key}
    if token:
        headers["X-ELS-Insttoken"] = token
    name = "ACM via Crossref" if source == "acm" else profile["name"]
    method = name if source == "acm" else f"{name} API"
    if source == "acm" and section == "title":
        method += " · title-filtered candidates"

    if source == "acm":
        return _provider_pages(_acm_pages(profile, field, terms, limit, section)), method
    if source == "arxiv":
        rows = arxiv_papers(profile["endpoint"], keyword_query(terms, field), limit)
    elif source == "ieee":
        rows = _ieee(profile, field, query, limit, key)
    elif source == "scopus":
        rows = _scopus(profile, f"{field}({query})", limit, headers)
    elif source == "sciencedirect":
        if len(query) > 250:
            raise SearchUnavailable("ScienceDirect accepts up to 250 characters per search.")
        rows = _sciencedirect(profile, field, query, limit, headers)
    else:
        rows = _springer(profile, " ".join(f'{field}"{term}"' for term in terms), limit, key)
    return _provider_pages(_record_pages(rows, name)), method


def _record_pages(rows, name):
    papers = []
    try:
        for row in rows:
            paper = row if name == "arXiv" else normalize_paper(row, name)
            if not paper["title"]:
                raise SearchUnavailable("The provider returned an incomplete citation.")
            papers.append(paper)
            if len(papers) == 25:
                yield SearchPage(papers)
                papers = []
    except Exception:
        if papers:
            yield SearchPage(papers)
        raise
    if papers:
        yield SearchPage(papers, has_more=False)


def _provider_pages(pages):
    try:
        yield from pages
    except HTTPError as exc:
        if exc.code in {401, 403}:
            message = f"Access denied (HTTP {exc.code}). Check the key and provider entitlement."
        elif exc.code == 429:
            message = "The provider rate limit was reached. Try again later."
        else:
            message = f"The provider returned HTTP {exc.code}."
        raise SearchUnavailable(message) from None
    except (URLError, TimeoutError):
        raise SearchUnavailable("The provider could not be reached. Check the connection and trusted certificates.") from None
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, ParseError):
        raise SearchUnavailable("The provider returned an unexpected response.") from None


def search_provider(profile: dict, keywords: list[str], limit: int | None = None, key: str = "", token: str = "", *,
                    section: str = "default"):
    pages, method = open_provider_search(profile, keywords, limit, key, token, section=section)
    papers = []
    try:
        for page in pages:
            papers.extend(page.records)
    except SearchUnavailable as exc:
        if not papers:
            raise
        method = f"{method} · Partial results. {exc}"
    return papers, method
