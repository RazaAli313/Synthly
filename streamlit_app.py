from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from streamlit import column_config
from streamlit.errors import StreamlitSecretNotFoundError

from synthly.services.paper_search import clean_keywords, consolidate, csv_bytes
from synthly.services.provider_search import (
    SECTIONS, SearchUnavailable, load_env, load_sources, open_provider_search, supports_section,
)


RESULTS_PER_PAGE = 500


@st.cache_resource
def search_workers():
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix="synthly-search")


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
    return {"query": " · ".join(keywords), "section": SECTIONS[section], "rows": [], "papers": [],
            "pending": pending, "statuses": statuses, "task": None, "stopped": False}


def advance_search(search):
    pending = search["pending"]
    if not pending:
        return
    source, (pages, method, status) = next(iter(pending.items()))
    task = search["task"]
    if task is None:
        search["task"] = search_workers().submit(next, pages, None)
        return
    if not task.done():
        return

    search["task"] = None
    del pending[source]
    try:
        page = task.result()
    except SearchUnavailable as exc:
        status["Status"] = f"Partial results. {exc}" if status["Records"] else str(exc)
    else:
        status["Status"] = method
        if page is not None:
            if page.records:
                search["rows"].extend(page.records)
                search["papers"] = consolidate(search["rows"])
                status["Records"] += len(page.records)
            if page.scanned is not None:
                checked = f"{page.scanned:,} / {page.total:,}" if isinstance(page.total, int) else f"{page.scanned:,}"
                status["Status"] += f" · {checked} candidates checked"
            if page.has_more:
                pending[source] = (pages, method, status)

    # Schedule only one batch per session so closing the tab stops further requests.
    if pending:
        next_pages, _, _ = next(iter(pending.values()))
        search["task"] = search_workers().submit(next, next_pages, None)


def stop_search(search):
    if search["task"] is not None:
        search["task"].cancel()
        search["task"] = None
    for _, _, status in search["pending"].values():
        status["Status"] = "Stopped before this source finished."
    search["pending"].clear()
    search["stopped"] = True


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

if submitted:
    previous = st.session_state.pop("keyword_search", None)
    if previous is not None:
        stop_search(previous)
    st.session_state.pop("result_sources", None)
    reset_page()
    try:
        keywords = clean_keywords([line for line in query.splitlines() if line.strip()])
    except ValueError as exc:
        st.error(str(exc))
    else:
        st.session_state["keyword_search"] = begin_search(keywords, section, [sources[source] for source in selected])


def render_results(search, polling):
    advance_search(search)
    pending = search["pending"]
    if polling and not pending:
        st.rerun()

    papers = search["papers"]
    st.subheader("Search results")
    st.caption(f'{search["query"]} · {search["section"]} · {len(papers):,} citations after DOI deduplication')
    if search["stopped"]:
        st.info("Search stopped. The citations already retrieved are available to review and download.")
    elif pending:
        _, _, status = next(iter(pending.values()))
        st.info(f'Searching {status["Source"]}… Results update as citations arrive.')
        st.button("Stop and keep results", on_click=stop_search, args=(search,))
    st.dataframe(search["statuses"], hide_index=True)
    if not papers:
        return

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
    label = "Download current results CSV" if pending else "Download bibliography CSV"
    st.download_button(label, lambda: csv_bytes(visible), "synthly-papers.csv", "text/csv", on_click="ignore")
    start = (page_number - 1) * RESULTS_PER_PAGE
    display = [{**row, "url": row["url"] if row["url"].lower().startswith(("http://", "https://")) else ""}
               for row in visible[start:start + RESULTS_PER_PAGE]]
    st.dataframe(display, hide_index=True, column_order=("title", "authors", "year", "venue", "sources", "doi", "url"),
                 column_config={"url": column_config.LinkColumn("Paper link", display_text="Open paper")})


search = st.session_state.get("keyword_search")
if search is not None:
    polling = bool(search["pending"])
    st.fragment(render_results, run_every=0.5 if polling else None)(search, polling)
