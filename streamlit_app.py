import streamlit as st
from streamlit import column_config
from streamlit.errors import StreamlitSecretNotFoundError

from synthly.services.paper_search import clean_keywords, consolidate, csv_bytes
from synthly.services.provider_search import (
    SECTIONS, SearchUnavailable, load_env, load_sources, search_provider, supports_section,
)


def keep_available_results():
    running = st.session_state.pop("running_keyword_search", None)
    if running is not None:
        keywords, section, rows, statuses = running
        st.session_state["keyword_search_results"] = (
            keywords, section, consolidate(rows.copy()), [status.copy() for status in statuses],
        )
        st.session_state["keyword_search_stopped"] = True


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
if submitted:
    st.session_state.pop("keyword_search_results", None)
    st.session_state.pop("running_keyword_search", None)
    st.session_state.pop("keyword_search_stopped", None)
    st.session_state.pop("result_sources", None)
    try:
        keywords = clean_keywords([line for line in query.splitlines() if line.strip()])
    except ValueError as exc:
        st.error(str(exc))
    else:
        env = load_env()
        try:
            env = env.new_child(st.secrets.to_dict())
        except StreamlitSecretNotFoundError:
            pass
        rows, statuses = [], []
        st.session_state["running_keyword_search"] = (keywords, section, rows, statuses)
        with output.container():
            st.subheader("Searching databases")
            st.caption(f'{" · ".join(keywords)} · {SECTIONS[section]}')
            progress = st.empty()
            st.button("Stop and keep results", on_click=keep_available_results)
            preview = st.empty()
            for source in selected:
                profile = sources[source]
                start = len(rows)
                status = {"Source": profile["name"], "Status": "Stopped before this source finished.", "Records": 0}
                statuses.append(status)
                progress.info(f'Searching {profile["name"]}… {len(rows):,} citations retrieved so far.')

                def show_batch(batch, scanned, total):
                    rows.extend(batch)
                    status["Records"] = len(rows) - start
                    scan_detail = ""
                    if scanned is not None:
                        count = f"{scanned:,} / {total:,}" if isinstance(total, int) else f"{scanned:,}"
                        scan_detail = f" {count} candidates checked."
                    progress.info(f'Searching {profile["name"]}… {len(rows):,} citations retrieved so far.{scan_detail}')
                    if batch and len(rows) - len(batch) < 12:
                        with preview.container():
                            st.caption("First 12 citations as they arrive")
                            st.dataframe(rows[:12], hide_index=True, column_order=("title", "year", "sources"))

                try:
                    found, method = search_provider(
                        profile, keywords, key=env.get(profile.get("credential_env", "")) or "",
                        token=env.get("ELSEVIER_INST_TOKEN") or "", section=section, on_progress=show_batch,
                    )
                except SearchUnavailable as exc:
                    status["Status"] = str(exc)
                else:
                    rows.extend(found[status["Records"]:])
                    status.update(Status=method, Records=len(found))
        st.session_state.pop("running_keyword_search", None)
        st.session_state["keyword_search_results"] = (keywords, section, consolidate(rows), statuses)
        output.empty()
else:
    keep_available_results()

if "keyword_search_results" in st.session_state:
    keywords, searched_section, papers, statuses = st.session_state["keyword_search_results"]
    with output.container():
        st.subheader("Search results")
        st.caption(f'{" · ".join(keywords)} · {SECTIONS[searched_section]} · {len(papers):,} records after DOI deduplication')
        if st.session_state.get("keyword_search_stopped"):
            st.info("Search stopped. These are the records retrieved so far.")
        st.dataframe(statuses, hide_index=True)
        if papers:
            result_sources = sorted({source for paper in papers for source in paper["sources"].split("; ")})
            selected_sources = set(st.multiselect("Filter results by source", result_sources, key="result_sources",
                                                   placeholder="All sources in these results"))
            visible = papers
            if selected_sources:
                visible = [paper for paper in papers if selected_sources.intersection(paper["sources"].split("; "))]
            st.download_button("Download bibliography CSV", csv_bytes(visible), "synthly-papers.csv",
                               "text/csv", on_click="ignore")
            display = [{**row, "url": row["url"] if row["url"].lower().startswith(("http://", "https://")) else ""}
                       for row in visible]
            st.dataframe(display, hide_index=True, column_order=("title", "authors", "year", "venue", "sources", "doi", "url"),
                         column_config={"url": column_config.LinkColumn("Paper link", display_text="Open paper")})
