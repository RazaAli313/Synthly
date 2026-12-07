import argparse
import csv
import sys
from pathlib import Path

from synthly.services.paper_search import clean_keywords, consolidate, export_papers, write_csv
from synthly.services.provider_search import SECTIONS, SearchUnavailable, load_env, load_sources, search_provider


def main() -> None:
    parser = argparse.ArgumentParser(description="Find research papers and write a bibliography CSV.")
    parser.add_argument("keywords", nargs="*", help="Keywords or phrases for a live search")
    parser.add_argument("--source", action="append", default=None, metavar="SOURCE",
                        help="Select a source; repeat or use 'all'. Default: arxiv")
    parser.add_argument("--section", choices=SECTIONS, default="default", help="Publication section to search")
    parser.add_argument("--import", dest="imports", metavar="SOURCE=FILE", action="append", default=[],
                        help="Add an authorized CSV or BibTeX search export; repeat for multiple sources")
    parser.add_argument("--limit", type=int, help="Optional maximum results per live source")
    parser.add_argument("-o", "--output", type=Path, default=Path("papers.csv"), help="New destination CSV")
    args = parser.parse_args()

    try:
        sources = load_sources()
        if not (args.keywords or args.imports):
            parser.error("supply keywords or one or more --import SOURCE=FILE arguments")
        if args.limit is not None and args.limit < 1:
            parser.error("--limit must be positive")
        if args.output.exists():
            parser.error(f"{args.output} already exists. Choose a new --output path.")
        selected = list(sources) if args.source and "all" in args.source else list(dict.fromkeys(args.source or ["arxiv"]))
        if set(selected) - sources.keys():
            parser.error(f"choose sources from {', '.join(sources)}, or all")

        papers = []
        imported_sources = set()
        for spec in args.imports:
            source, separator, filename = spec.partition("=")
            if source not in sources or not separator or not filename:
                parser.error(f"invalid import {spec!r}; use SOURCE=FILE with {', '.join(sources)}")
            papers.extend(export_papers(Path(filename), sources[source]["name"]))
            imported_sources.add(source)
        if args.keywords:
            keywords = clean_keywords(args.keywords)
            env = load_env()
            completed = bool(imported_sources)
            live = []
            for source in selected:
                if source in imported_sources:
                    continue
                profile = sources[source]
                try:
                    found, method = search_provider(
                        profile, keywords, args.limit, env.get(profile.get("credential_env", "")) or "",
                        env.get("ELSEVIER_INST_TOKEN") or "", section=args.section,
                    )
                except SearchUnavailable as exc:
                    print(f"{profile['name']}: {exc}", file=sys.stderr)
                else:
                    completed = True
                    live.extend(found)
                    print(f"{method}: {len(found)} records", file=sys.stderr)
            if not completed:
                parser.exit(1, "No source completed the search. No CSV was written.\n")
            papers = live + papers

        results = consolidate(papers)
        write_csv(args.output, results)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Synthly: {exc}\n")

    for number, paper in enumerate(results[:5], 1):
        print(f"{number}. {paper['title']}")
        if paper["url"]:
            print(f"   {paper['url']}")
    print(f"Saved {len(results)} papers to {args.output}")


if __name__ == "__main__":
    main()
