import streamlit as st
from streamlit import column_config
from streamlit.errors import StreamlitSecretNotFoundError

from synthly.services.paper_search import clean_keywords, consolidate, csv_bytes
from synthly.services.provider_search import (
    SECTIONS, SearchUnavailable, load_env, load_sources, open_provider_search, supports_section,
)


RESULTS_PER_PAGE = 500


def begin_search(keywords, section, profiles):
    env = load_env()
    try:
        env = env.new_child(st.secrets.to_dict())
    except StreamlitSecretNotFoundError:
        pass
    pending, statuses = {}, []
    for profile in profiles:
        status = {"Source": profile["name"], "Status": "Waiting to search", "Records": 0}
        statuses.append(status)
        try:
            pages, method = open_provider_search(
                profile, keywords, key=env.get(profile.get("credential_env", "")) or "",
                token=env.get("ELSEVIER_INST_TOKEN") or "", section=section,
            )
        except SearchUnavailable as exc:
            status["Status"] = str(exc)
        else:
            pending[profile["id"]] = (pages, method, status)
    return {"query": ' · '.join(keywords), "section": SECTIONS[section], "rows": [],
            "pending": pending, "statuses": statuses}


def retrieve_pages(search, output, fetch_all):
    pending, rows = search["pending"], search["rows"]
    if not pending:
        return
    st.session_state["retrieval_in_progress"] = True
    with output.container():
        st.subheader("Searching databases")
        st.caption(f'{search["query"]} · {search["section"]}')
        progress = st.empty()
        st.button("Stop and keep results")
        preview = st.empty()
        if rows:
            preview.dataframe(rows[:12], hide_index=True, column_order=("title", "year", "sources"))
        for source, (pages, method, status) in list(pending.items()):
            progress.info(f'Searching {status["Source"]}… {len(rows):,} citations retrieved so far.')
            while True:
                try:
                    page = next(pages, None)
                except SearchUnavailable as exc:
                    status["Status"] = f"Partial results. {exc}" if status["Records"] else str(exc)
                    del pending[source]
                    break
                if page is None:
                    status["Status"] = method
                    del pending[source]
                    break
                update_preview = len(rows) < 12 and bool(page.records)
                rows.extend(page.records)
                status["Records"] += len(page.records)
                status["Status"] = method
                if page.scanned is not None:
                    checked = f"{page.scanned:,} / {page.total:,}" if isinstance(page.total, int) else f"{page.scanned:,}"
                    status["Status"] += f" · {checked} candidates checked"
                if not page.has_more:
                    del pending[source]
                progress.info(f'{status["Source"]} · {len(rows):,} citations retrieved so far. {status["Status"]}')
                if update_preview:
                    preview.dataframe(rows[:12], hide_index=True, column_order=("title", "year", "sources"))
                if not fetch_all or not page.has_more:
                    break
    st.session_state.pop("retrieval_in_progress", None)
    output.empty()


def request_pages(fetch_all=False):
    st.session_state["fetch_request"] = fetch_all


def reset_page():
    st.session_state["display_page"] = 1


st.set_page_config(page_title="Synthly · Paper Search", page_icon="📚", layout="wide")
st.title("Synthly")
st.caption("Search scholarly databases with your own keywords and download a bibliography.")
sources = load_sources()

with st.sidebar:
    st.header("Sources")
    selected = st.multiselect("Databases", list(sources), format_func=lambda source: sources[source]["name"],
                              placeholder="Select databases to search")
    if any(sources[source].get("credential_env") for source in selected):
        st.caption("Some publishers require configured API access.")

available_sections = [
    section for section in SECTIONS
    if any(supports_section(source, section) for source in selected)
]

with st.form("literature-search"):
    query = st.text_area("Keywords and phrases", placeholder="code generation\ninterpretability",
                         help="Enter one keyword or phrase per line.", max_chars=1500)
    section = st.selectbox(
        "Search in", available_sections, format_func=SECTIONS.__getitem__, disabled=not selected,
        help="Sections depend on the selected databases. Each search uses only sources that support the chosen section.",
    )
    if selected == ["acm"]:
        st.caption("ACM records come from Crossref, with bibliographic and title search.")
    submitted = st.form_submit_button("Find papers", type="primary", disabled=not selected)

output = st.empty()
fetch_all = st.session_state.pop("fetch_request", None)
if st.session_state.pop("retrieval_in_progress", False):
    st.session_state["search_paused"] = True

if submitted:
    st.session_state.pop("keyword_search", None)
    st.session_state.pop("result_sources", None)
    reset_page()
    try:
        keywords = clean_keywords([line for line in query.splitlines() if line.strip()])
    except ValueError as exc:
        st.error(str(exc))
    else:
        st.session_state["keyword_search"] = begin_search(keywords, section, [sources[source] for source in selected])
        fetch_all = False

search = st.session_state.get("keyword_search")
if search is not None:
    if fetch_all is not None:
        st.session_state["search_paused"] = False
        retrieve_pages(search, output, fetch_all)

    papers = consolidate(search["rows"])
    has_more = bool(search["pending"])
    with output.container():
        st.subheader("Search results")
        st.caption(f'{search["query"]} · {search["section"]} · {len(papers):,} citations loaded after DOI deduplication')
        if st.session_state.get("search_paused"):
            st.info("Search stopped. The citations already retrieved are available to review and download.")
        st.dataframe(search["statuses"], hide_index=True)
        if has_more:
            controls = st.container(horizontal=True)
            with controls:
                st.button("Load more from databases", on_click=request_pages)
                st.button("Fetch all remaining", on_click=request_pages, args=(True,))
        if papers:
            result_sources = sorted({source for paper in papers for source in paper["sources"].split("; ")})
            selected_sources = set(st.multiselect("Filter results by source", result_sources, key="result_sources",
                                                   placeholder="All sources in these results", on_change=reset_page))
            visible = papers
            if selected_sources:
                visible = [paper for paper in papers if selected_sources.intersection(paper["sources"].split("; "))]
            page_count = max(1, (len(visible) + RESULTS_PER_PAGE - 1) // RESULTS_PER_PAGE)
            if st.session_state.get("display_page", 1) > page_count:
                st.session_state["display_page"] = page_count
            page_number = st.selectbox("Results page", range(1, page_count + 1), key="display_page",
                                       format_func=lambda number: f"Page {number} of {page_count}", disabled=page_count == 1)
            label = "Download loaded citations CSV" if has_more else "Download bibliography CSV"
            st.download_button(label, lambda: csv_bytes(visible), "synthly-papers.csv", "text/csv", on_click="ignore")
            start = (page_number - 1) * RESULTS_PER_PAGE
            display = [{**row, "url": row["url"] if row["url"].lower().startswith(("http://", "https://")) else ""}
                       for row in visible[start:start + RESULTS_PER_PAGE]]
            st.dataframe(display, hide_index=True, column_order=("title", "authors", "year", "venue", "sources", "doi", "url"),
                         column_config={"url": column_config.LinkColumn("Paper link", display_text="Open paper")})
        elif has_more:
            st.info("No citations matched on the pages checked so far. Load more to continue this search.")
