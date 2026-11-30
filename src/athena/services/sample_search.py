import re
from collections.abc import Callable

from athena.models.literature import Publication, RankedPublication, SearchRequest

_TOKEN = re.compile(r'"[^"\r\n]+"|[()]|[^\s()"]+')
_PRECEDENCE = {"OR": 1, "AND": 2}
type Predicate = Callable[[str], bool]

# Synthetic records keep the local UI usable before the first corpus is ingested.
_SAMPLE = (
    Publication(id="sample-1", title="Interpretability in Neural Code Generation",
                authors=["Mira Das", "Alex Chen"], year=2025, venue="Example conference",
                doi="10.5555/athena.sample-001", sources=["ieee", "scopus"]),
    Publication(id="sample-2", title="Feature Attribution for Code Completion",
                authors=["Noor Ali", "Iris Park"], year=2024, venue="Example preprint",
                doi=None, sources=["arxiv"]),
    Publication(id="sample-3", title="Explainability in Automated Program Repair",
                authors=["Jordan Lee", "Sam Rivera"], year=2023, venue="Example journal",
                doi="10.5555/athena.sample-003", sources=["acm", "sciencedirect"]),
    Publication(id="sample-4", title="Testing Explanation Stability in Code Models",
                authors=["Priya Shah"], year=2022, venue="Example preprint",
                doi=None, sources=["arxiv", "springer"]),
    Publication(id="sample-5", title="Attribution Across Transformer Models for Software",
                authors=["Lina Hassan", "Evan Wright"], year=2021, venue="Example journal",
                doi="10.5555/athena.sample-005", sources=["springer", "scopus"]),
)


def _join(operator: str, left: Predicate, right: Predicate) -> Predicate:
    if operator == "OR":
        return lambda text: left(text) or right(text)
    return lambda text: left(text) and right(text)


def _predicate(query: str) -> Predicate:
    tokens = _TOKEN.findall(query)
    if _TOKEN.sub("", query).strip():
        raise ValueError("Close each quoted phrase and include at least one word.")
    if not tokens:
        return lambda _: True
    # shortcut: the sample parser caps query size, use the runtime query compiler for full searches.
    if len(tokens) > 128:
        raise ValueError("The sample search supports up to 128 query tokens.")
    tokens.reverse()

    def parse(minimum: int = 1) -> Predicate:
        token = tokens.pop() if tokens else ""
        if token.upper() == "NOT":
            child = parse(3)
            left = lambda text: not child(text)
        elif token == "(":
            left = parse()
            if not tokens or tokens.pop() != ")":
                raise ValueError("Close each parenthesized group.")
        elif not token or token == ")" or token.upper() in _PRECEDENCE:
            raise ValueError("Expected a keyword, quoted phrase, or parenthesized group.")
        else:
            phrase = " ".join(token.strip('"').casefold().split())
            if not phrase:
                raise ValueError("Include at least one word in each quoted phrase.")
            pattern = re.escape(phrase)
            if token.endswith("*") and len(phrase) > 1:
                pattern = re.escape(phrase[:-1]) + r"\w*"
            term = re.compile(r"(?<!\w)" + pattern + r"(?!\w)")
            left = lambda text: term.search(text) is not None

        while tokens and tokens[-1] != ")":
            following = tokens[-1].upper()
            operator = following if following in _PRECEDENCE else "AND"
            precedence = _PRECEDENCE[operator]
            if precedence < minimum:
                break
            if following in _PRECEDENCE:
                tokens.pop()
            left = _join(operator, left, parse(precedence + 1))
        return left

    matches = parse()
    if tokens:
        raise ValueError("Unexpected closing parenthesis.")
    return matches


def search_sample(criteria: SearchRequest) -> list[RankedPublication]:
    matches = _predicate(criteria.query)
    selected = set(criteria.sources)
    publications = []
    for record in _SAMPLE:
        if selected.isdisjoint(record.sources):
            continue
        if criteria.year_from and record.year < criteria.year_from:
            continue
        if criteria.year_to and record.year > criteria.year_to:
            continue
        text = f"{record.title} {' '.join(record.authors)} {record.venue}".casefold()
        if matches(text):
            publications.append(RankedPublication(rank=len(publications) + 1, **record.model_dump()))
    return publications
