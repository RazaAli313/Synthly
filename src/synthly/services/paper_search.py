import csv
import re
from collections.abc import Iterable, Iterator
from io import StringIO
from pathlib import Path
from time import sleep
from urllib.parse import unquote, urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

import bibtexparser
from bibtexparser.middlewares import LatexDecodingMiddleware


_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
    "os": "http://a9.com/-/spec/opensearch/1.1/",
}
_HEADERS = ("title", "authors", "year", "venue", "doi", "url", "abstract", "sources")
_TITLE_HEADERS = ("title", "document title", "article title", "content title")
_ARXIV_ABS_URL = re.compile(
    r"https?://arxiv\.org/abs/([0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[A-Z]{2})?/[0-9]{7})(?:v[1-9][0-9]*)?"
)


class SearchUnavailable(Exception):
    pass


def clean_keywords(keywords: list[str]) -> list[str]:
    terms = [" ".join(keyword.split()) for keyword in keywords]
    if not terms or any(not term for term in terms):
        raise ValueError("Enter at least one keyword or phrase.")
    if any('"' in term for term in terms):
        raise ValueError("Enter phrases without quotation marks.")
    return terms


def keyword_query(keywords: list[str], fields: tuple[str, ...] = ("ti", "abs")) -> str:
    queries = []
    for term in clean_keywords(keywords):
        clauses = [f'{field}:"{term}"' for field in fields]
        queries.append("(" + " OR ".join(clauses) + ")" if len(clauses) > 1 else clauses[0])
    return " AND ".join(queries)


def _doi(value: str) -> str:
    resolver = re.match(r"https?://(?:dx\.)?doi\.org/", value, re.IGNORECASE)
    if resolver:
        value = unquote(value[resolver.end():])
    value = re.sub(r"^doi:\s*", "", value, flags=re.IGNORECASE).strip().lower()
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else ""


def arxiv_papers(endpoint: str, query: str, limit: int | None) -> Iterator[dict[str, str]]:
    result_window = 30_000
    end = min(limit, result_window) if limit is not None else result_window
    start = 0
    while start < end:
        params = urlencode({
            "search_query": query, "start": start,
            "max_results": min(500, end - start),
            "sortBy": "relevance", "sortOrder": "descending",
        })
        request = Request(f"{endpoint}?{params}", headers={"User-Agent": "SynthlyLiteratureSearch/0.1"})
        with urlopen(request, timeout=20) as response:
            feed = ElementTree.fromstring(response.read())

        entries = feed.findall("atom:entry", _NS)
        for entry in entries:
            url = entry.findtext("atom:id", "", _NS)
            title = " ".join(entry.findtext("atom:title", "", _NS).split())
            if "/api/errors" in url or title.casefold() == "error":
                message = entry.findtext("atom:summary", "Query rejected.", _NS)
                raise ValueError(f"arXiv rejected the search: {message}")
            if not url or not title:
                raise ValueError("arXiv returned a record without a title or URL.")
            doi = _doi(entry.findtext("arxiv:doi", "", _NS).strip())
            if not doi and (identifier := _ARXIV_ABS_URL.fullmatch(url)):
                # arXiv registers a single DataCite DOI for the unversioned identifier.
                doi = f"10.48550/arxiv.{identifier[1].lower()}"
            yield {
                "title": title,
                "authors": "; ".join(
                    author.text or "" for author in entry.findall("atom:author/atom:name", _NS)
                ),
                "year": entry.findtext("atom:published", "", _NS)[:4],
                "venue": " ".join(entry.findtext("arxiv:journal_ref", "", _NS).split()) or "arXiv",
                "doi": doi,
                "url": url.replace("http://arxiv.org/", "https://arxiv.org/", 1),
                "abstract": " ".join(entry.findtext("atom:summary", "", _NS).split()),
                "sources": "arXiv",
            }

        total = int(feed.findtext("os:totalResults", "-1", _NS))
        if total < 0 or (not entries and start < total):
            raise ValueError("arXiv returned an incomplete result page.")
        start += len(entries)
        if start >= total or (limit is not None and start >= limit):
            return
        if start >= result_window:
            raise SearchUnavailable("arXiv’s 30,000-record search window was reached.")
        sleep(3)


def normalize_paper(fields: dict, source: str) -> dict[str, str]:
    fields = {key.strip().casefold(): (value or "").strip() for key, value in fields.items()}

    def first(*keys: str) -> str:
        return next((fields[key] for key in keys if fields.get(key)), "")

    year = re.search(r"\b(?:19|20)\d{2}\b", first("year", "publication year", "publication date", "date"))
    return {
        "title": first(*_TITLE_HEADERS),
        "authors": first("author", "authors", "author names", "author full names"),
        "year": year.group() if year else "",
        "venue": first("journal", "booktitle", "publication title", "source title", "publication"),
        "doi": first("doi"),
        "url": first("url", "link", "article link", "document link", "pdf link"),
        "abstract": first("abstract", "description"),
        "sources": source,
    }


def export_papers(path: Path, source: str) -> Iterator[dict[str, str]]:
    yield from parse_export(path.read_bytes(), path.name, source)


def parse_export(content: bytes, filename: str, source: str) -> Iterator[dict[str, str]]:
    suffix = Path(filename).suffix.lower()
    text = content.decode("utf-8-sig")
    if suffix == ".csv":
        with StringIO(text, newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            headers = {header.strip().casefold() for header in reader.fieldnames or ()}
            if headers.isdisjoint(_TITLE_HEADERS):
                raise ValueError(f"{filename}: CSV is missing a title column.")
            for fields in reader:
                if None in fields:
                    raise ValueError(f"{filename}: unexpected extra columns on line {reader.line_num}.")
                paper = normalize_paper(fields, source)
                if not paper["title"]:
                    raise ValueError(f"{filename}: missing title on line {reader.line_num}.")
                yield paper
    elif suffix in {".bib", ".bibtex"}:
        library = bibtexparser.parse_string(
            text, append_middleware=[LatexDecodingMiddleware()],
        )
        if library.failed_blocks:
            block = library.failed_blocks[0]
            raise ValueError(f"{filename}: malformed BibTeX at line {block.start_line}.")
        if not library.entries:
            raise ValueError(f"{filename}: no BibTeX entries found.")
        for entry in library.entries:
            paper = normalize_paper({field.key: field.value for field in entry.fields}, source)
            if not paper["title"]:
                raise ValueError(f"{filename}: missing title in {entry.key}.")
            yield paper
    else:
        raise ValueError(f"{filename}: expected a CSV or BibTeX export.")


def consolidate(papers: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    output = []
    by_doi = {}
    for original in papers:
        paper = dict(original)
        doi = _doi(paper["doi"].strip())
        paper["doi"] = doi
        if doi and doi in by_doi:
            existing = by_doi[doi]
            for key in _HEADERS:
                if not existing[key]:
                    existing[key] = paper[key]
            sources = existing["sources"].split("; ")
            if paper["sources"] not in sources:
                existing["sources"] += "; " + paper["sources"]
        else:
            output.append(paper)
            if doi:
                by_doi[doi] = paper
    for paper in output:
        if paper["doi"] and not paper["url"]:
            paper["url"] = f"https://doi.org/{paper['doi']}"
    return output


def write_csv(path: Path, papers: list[dict[str, str]]) -> None:
    data = csv_bytes(papers)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)


def csv_bytes(papers: list[dict[str, str]]) -> bytes:
    with StringIO(newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_HEADERS)
        writer.writeheader()
        for paper in papers:
            # Prevent spreadsheet formulas from being evaluated when an export is opened.
            writer.writerow({
                key: "'" + value if re.match(r"\s*[=+@-]|[\t\r\n]", value) else value
                for key, value in paper.items()
            })
        return handle.getvalue().encode("utf-8-sig")
