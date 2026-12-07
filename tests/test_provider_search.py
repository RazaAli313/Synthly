import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import sleep
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

import streamlit as st
from dotenv import dotenv_values
from streamlit.testing.v1 import AppTest

from synthly.services.provider_search import SearchPage, SearchUnavailable, load_sources, open_provider_search, search_provider


class ProviderSearchTests(TestCase):
    def poll_search(self, app, until=None):
        until = until or (lambda search: not search["pending"])
        for _ in range(60):
            self.assertFalse(app.exception)
            if until(app.session_state["keyword_search"]):
                return
            sleep(0.02)
            app.run()
        self.fail("The search did not reach the expected state.")

    def test_provider_queries_and_citation_mapping(self):
        sources = load_sources()
        cases = {
            "ieee": ({"total_records": 1, "articles": [{"article_number": 3, "title": "IEEE paper"}]},
                     "params", "querytext", '"code generation" AND "interpretability"'),
            "scopus": ({"search-results": {"opensearch:totalResults": "1", "entry": [{"dc:title": "Scopus paper"}]}},
                       "params", "query", 'TITLE-ABS-KEY("code generation" AND "interpretability")'),
            "sciencedirect": ({"resultsFound": 1, "results": [{"title": "ScienceDirect paper"}]},
                              "body", "qs", '"code generation" AND "interpretability"'),
            "springer": ({"result": [{"total": "1"}], "records": [{"title": "Springer paper"}]},
                         "params", "q", '"code generation" "interpretability"'),
            "acm": ({"message": {"items": [{"title": ["ACM paper"], "DOI": "10.1145/123"}]}},
                    "params", "query.bibliographic", "code generation interpretability"),
        }
        for source, (response, argument, parameter, expected) in cases.items():
            with self.subTest(source=source):
                with patch("synthly.services.provider_search._json", return_value=response) as request:
                    records, _ = search_provider(sources[source], ["code generation", "interpretability"], 5, "test-key")
                self.assertEqual(request.call_args.kwargs[argument][parameter], expected)
                self.assertEqual(len(records), 1)
                self.assertTrue(records[0]["title"].endswith("paper"))

    def test_provider_section_is_sent_in_the_request(self):
        sources = load_sources()
        response = {"total_records": 1, "articles": [{"article_number": 3, "title": "IEEE paper"}]}
        with patch("synthly.services.provider_search._json", return_value=response) as request:
            records, _ = search_provider(sources["ieee"], ["code generation"], 5, "test-key", section="abstract")
        params = request.call_args.kwargs["params"]
        self.assertEqual(params["abstract"], '"code generation"')
        self.assertNotIn("querytext", params)
        self.assertEqual(len(records), 1)

    def test_unsupported_section_does_not_submit_a_broader_query(self):
        sources = load_sources()
        with patch("synthly.services.provider_search._json") as request:
            with self.assertRaisesRegex(SearchUnavailable, "Abstract search is unavailable"):
                search_provider(sources["sciencedirect"], ["code generation"], 5, "test-key", section="abstract")
        request.assert_not_called()

    def test_crossref_title_filter_is_local_and_preserves_source_label(self):
        source = load_sources()["acm"]
        response = {"message": {"items": [{"title": ["Analysis of software"]},
                                          {"title": ["Code generation for software"], "DOI": "10.1145/123"}]}}
        with patch("synthly.services.provider_search._json", return_value=response):
            papers, method = search_provider(source, ["code generation"], 5, section="title")
        self.assertEqual([paper["title"] for paper in papers], ["Code generation for software"])
        self.assertIn("title-filtered", method)

    def test_crossref_pages_are_fetched_only_when_requested(self):
        source = load_sources()["acm"]

        def response(_, *, params):
            if params["cursor"] == "*":
                return {"message": {"items": [{"title": ["Code Generation"]}] * params["rows"],
                                    "total-results": 501, "next-cursor": "next"}}
            self.assertEqual(params["cursor"], "next")
            return {"message": {"items": [{"title": ["Final paper"]}], "total-results": 501}}

        with (
            patch("synthly.services.provider_search._json", side_effect=response) as request,
            patch("synthly.services.provider_search.sleep"),
        ):
            pages, _ = open_provider_search(source, ["code generation"])
            request.assert_not_called()
            first = next(pages)
            request.assert_called_once()
            self.assertEqual((len(first.records), first.scanned, first.total), (500, 500, 501))
            self.assertTrue(first.has_more)
            second = next(pages)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(second.records[0]["title"], "Final paper")
        self.assertFalse(second.has_more)

    def test_streamlit_keeps_and_exports_citations_from_interrupted_search(self):
        paper = dict(title="First paper", authors="", year="2025", venue="", doi="10.1145/123",
                     url="", abstract="", sources="ACM via Crossref")
        app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py").run()
        app.sidebar.multiselect[0].set_value(["acm"]).run()
        app.text_area[0].set_value("code generation")

        release = Event()
        self.addCleanup(release.set)

        def slow_search():
            yield SearchPage([paper], scanned=500, total=19000)
            release.wait(5)

        with patch("synthly.services.provider_search.open_provider_search", return_value=(slow_search(), "ACM")):
            app.button[0].click().run()
            self.poll_search(app, lambda search: bool(search["papers"]))
        self.assertFalse(app.exception)
        self.assertIn("500 / 19,000 candidates checked", app.dataframe[0].value.iloc[0]["Status"])
        self.assertEqual(app.dataframe[1].value.iloc[0]["title"], "First paper")
        stop = next(button for button in app.button if button.label == "Stop and keep results")
        with patch("streamlit.download_button", wraps=st.download_button) as download:
            stop.click().run()
        release.set()
        self.assertFalse(app.exception)
        self.assertIn("Search stopped", app.info[0].value)
        self.assertEqual(app.dataframe[0].value.iloc[0]["Records"], 1)
        self.assertIn(b"First paper", download.call_args.args[1]())

    def test_streamlit_fetches_automatically_while_browsing_loaded_pages(self):
        app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py").run()
        app.sidebar.multiselect[0].set_value(["acm"]).run()
        app.text_area[0].set_value("code generation")

        release = Event()
        self.addCleanup(release.set)

        def response(_, *, params):
            cursor = params["cursor"]
            if cursor in {"*", "second"}:
                start = 0 if cursor == "*" else 500
                items = [{"title": [f"Paper {i}"], "DOI": f"10.1145/{i}"} for i in range(start, start + 500)]
                return {"message": {"items": items, "next-cursor": "second" if start == 0 else "third"}}
            release.wait(5)
            return {"message": {"items": [{"title": ["Last paper"], "DOI": "10.1145/last"}]}}

        with (
            patch("synthly.services.provider_search._json", side_effect=response) as request,
            patch("synthly.services.provider_search.sleep"),
            patch("streamlit.download_button", wraps=st.download_button) as download,
        ):
            app.button[0].click().run()
            self.poll_search(app, lambda search: len(search["papers"]) == 1000)
            self.assertEqual(len(app.dataframe[1].value), 500)
            self.assertEqual(app.dataframe[1].value.iloc[0]["title"], "Paper 0")
            self.assertIn("Stop and keep results", [button.label for button in app.button])
            page_selector = app.selectbox(key="display_page")
            self.assertEqual(page_selector.options, ["Page 1 of 2", "Page 2 of 2"])
            page_selector.set_value(2).run()
            self.assertEqual(app.dataframe[1].value.iloc[0]["title"], "Paper 500")
            release.set()
            self.poll_search(app)
        self.assertFalse(app.exception)
        self.assertEqual([call.kwargs["params"]["cursor"] for call in request.call_args_list], ["*", "second", "third"])
        self.assertEqual(app.dataframe[0].value.iloc[0]["Records"], 1001)
        self.assertEqual(app.selectbox(key="display_page").value, 2)
        self.assertEqual(app.dataframe[1].value.iloc[0]["title"], "Paper 500")
        exported = download.call_args.args[1]().decode("utf-8-sig")
        self.assertIn("Paper 0,", exported)
        self.assertIn("Last paper,", exported)

    def test_streamlit_offers_sections_supported_by_selected_sources(self):
        app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py").run()
        self.assertEqual(app.sidebar.multiselect[0].value, [])
        self.assertTrue(app.button[0].proto.disabled)
        self.assertFalse(app.number_input)

        app.sidebar.multiselect[0].set_value(["acm"]).run()
        self.assertEqual(app.selectbox[0].options, ["Database default", "Title"])
        app.text_area[0].set_value("code generation")
        response = {"message": {"items": [{"title": ["Code Generation"], "DOI": "10.1145/123"}]}}
        with patch("synthly.services.provider_search._json", return_value=response) as request:
            app.button[0].click().run()
            self.poll_search(app)
        request.assert_called_once()
        self.assertEqual(app.dataframe[1].value.iloc[0]["title"], "Code Generation")

        app.sidebar.multiselect[0].set_value(["acm", "arxiv"]).run()
        self.assertIn("Abstract", app.selectbox[0].options)
        app.sidebar.multiselect[0].set_value([]).run()
        self.assertTrue(app.button[0].proto.disabled)
        self.assertFalse(app.exception)

    def test_streamlit_sends_fresh_query_and_section_to_all_six_sources(self):
        app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py", default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.multiselect[0].options), 6)
        self.assertFalse(app.radio)
        app.sidebar.multiselect[0].set_value(list(load_sources())).run()
        app.text_area[0].set_value("code generation\ninterpretability")
        app.selectbox[0].set_value("title")
        self.assertFalse(app.text_input)
        paper = dict(title="A sample paper", authors="", year="", venue="", doi="", url="", abstract="", sources="arXiv")
        with TemporaryDirectory() as directory, patch.dict(os.environ):
            fixture = Path(directory) / ".env"
            fixture.write_text("ELSEVIER_API_KEY=test-elsevier-key\n", encoding="utf-8")
            os.environ.pop("ELSEVIER_API_KEY", None)
            with (
                patch("synthly.services.provider_search.dotenv_values", return_value=dotenv_values(fixture)) as read_env,
                patch("synthly.services.provider_search.open_provider_search",
                      side_effect=lambda *args, **kwargs: (iter([SearchPage([paper], False)]), "API")) as search,
            ):
                app.button[0].click().run()
                self.poll_search(app)
        read_env.assert_called_once_with(".env", interpolate=False)
        self.assertEqual({call.args[0]["id"] for call in search.call_args_list}, set(load_sources()))
        for call in search.call_args_list:
            self.assertEqual(call.args[1], ["code generation", "interpretability"])
            self.assertEqual(len(call.args), 2)
            self.assertEqual(call.kwargs["section"], "title")
            if call.args[0]["id"] in {"scopus", "sciencedirect"}:
                self.assertEqual(call.kwargs["key"], "test-elsevier-key")
        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe[0].value), 6)
        self.assertEqual(app.dataframe[1].value.iloc[0]["title"], "A sample paper")

    def test_streamlit_uses_deployed_secrets_for_publisher_access(self):
        app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py")
        app.secrets["ELSEVIER_API_KEY"] = "example-cloud-secret"
        app.run()
        app.sidebar.multiselect[0].set_value(["scopus"]).run()
        app.text_area[0].set_value("code generation")
        with patch("synthly.services.provider_search.open_provider_search", return_value=(iter(()), "Scopus API")) as search:
            app.button[0].click().run()
            self.poll_search(app)
        self.assertFalse(app.exception)
        self.assertEqual(search.call_args.kwargs["key"], "example-cloud-secret")

    def test_unlimited_search_fetches_later_pages_for_offset_providers(self):
        cases = {
            "ieee": ("params", "start_record", [1, 31], lambda titles: {
                "total_records": 31, "articles": [{"title": title} for title in titles],
            }),
            "sciencedirect": ("body", "display", [0, 30], lambda titles: {
                "resultsFound": 31, "results": [{"title": title} for title in titles],
            }),
            "springer": ("params", "s", [1, 26], lambda titles: {
                "result": [{"total": "31"}], "records": [{"title": title} for title in titles],
            }),
        }
        for source, (argument, parameter, expected, response) in cases.items():
            with self.subTest(source=source):
                first_size = expected[1] - expected[0]
                titles = [f"Paper {i}" for i in range(30)] + ["Last paper"]
                pages = [response(titles[:first_size]), response(titles[first_size:])]
                with (
                    patch("synthly.services.provider_search._json", side_effect=pages) as request,
                    patch("synthly.services.provider_search.sleep"),
                ):
                    records, _ = search_provider(load_sources()[source], ["code generation"], key="test-key")
                positions = [call.kwargs[argument][parameter] for call in request.call_args_list]
                if source == "sciencedirect":
                    positions = [display["offset"] for display in positions]
                self.assertEqual(positions, expected)
                self.assertEqual(len(records), 31)
                self.assertEqual(records[-1]["title"], "Last paper")

    def test_unlimited_scopus_search_follows_cursor_or_falls_back_to_offsets(self):
        def response(titles, next_cursor=None):
            result = {"opensearch:totalResults": "2", "entry": [{"dc:title": title} for title in titles]}
            if next_cursor:
                result["cursor"] = {"@next": next_cursor}
            return {"search-results": result}

        source = load_sources()["scopus"]
        with patch("synthly.services.provider_search.sleep"):
            with patch("synthly.services.provider_search._json", side_effect=[
                response(["First"], "next"), response(["Second"]),
            ]) as request:
                records, _ = search_provider(source, ["code generation"], key="test-key")
                self.assertEqual([call.kwargs["params"]["cursor"] for call in request.call_args_list], ["*", "next"])
                self.assertEqual([row["title"] for row in records], ["First", "Second"])
            with patch("synthly.services.provider_search._json", side_effect=[
                HTTPError(source["endpoint"], 403, "Forbidden", {}, None), response(["First"]), response(["Second"]),
            ]) as request:
                records, _ = search_provider(source, ["code generation"], key="test-key")
                self.assertEqual([call.kwargs["params"]["start"] for call in request.call_args_list[1:]], [0, 1])
                self.assertEqual([row["title"] for row in records], ["First", "Second"])

    def test_unlimited_acm_title_search_checks_later_cursor_pages(self):
        source = load_sources()["acm"]
        def response(_, *, params):
            if params["cursor"] == "*":
                return {"message": {"items": [{"title": ["Unrelated paper"]}] * params["rows"], "next-cursor": "next"}}
            return {"message": {"items": [{"title": ["Code Generation Methods"]}]}}

        with (
            patch("synthly.services.provider_search._json", side_effect=response) as request,
            patch("synthly.services.provider_search.sleep"),
        ):
            records, _ = search_provider(source, ["code generation"], section="title")
        self.assertEqual([call.kwargs["params"]["cursor"] for call in request.call_args_list], ["*", "next"])
        self.assertEqual([row["title"] for row in records], ["Code Generation Methods"])

    def test_later_page_failure_keeps_records_and_reports_partial_results(self):
        source = load_sources()["ieee"]
        with patch("synthly.services.provider_search._json", side_effect=[
            {"total_records": 2, "articles": [{"title": "First page"}]},
            HTTPError(source["endpoint"], 429, "Too many requests", {}, None),
        ]):
            records, status = search_provider(source, ["code generation"], key="test-key")
        self.assertEqual([record["title"] for record in records], ["First page"])
        self.assertIn("Partial results", status)
        self.assertIn("rate limit", status)

    def test_streamlit_filters_only_returned_sources_and_resets_for_new_search(self):
        paper = dict(title="Shared paper", authors="", year="", venue="", doi="10.1145/123",
                     url="", abstract="", sources="ACM via Crossref")
        app = AppTest.from_file(Path(__file__).resolve().parents[1] / "streamlit_app.py").run()
        app.sidebar.multiselect[0].set_value(["acm", "arxiv", "ieee"]).run()
        app.text_area[0].set_value("first query")
        with patch("synthly.services.provider_search.open_provider_search", side_effect=[
            (iter([SearchPage([paper, {**paper, "title": "ACM paper", "doi": ""}], False)]), "ACM"),
            (iter([SearchPage([{**paper, "sources": "arXiv"}], False)]), "arXiv API"),
            SearchUnavailable("Missing key"),
        ]):
            app.button[0].click().run()
            self.poll_search(app)
        result_filter = app.multiselect(key="result_sources")
        self.assertEqual(result_filter.options, ["ACM via Crossref", "arXiv"])
        self.assertEqual(len(app.dataframe[1].value), 2)
        with patch("streamlit.download_button", wraps=st.download_button) as download:
            result_filter.set_value(["arXiv"]).run()
        self.assertEqual(app.dataframe[1].value["title"].tolist(), ["Shared paper"])
        exported = download.call_args.args[1]()
        self.assertIn(b"Shared paper", exported)
        self.assertNotIn(b"ACM paper", exported)

        app.sidebar.multiselect[0].set_value(["acm"]).run()
        app.text_area[0].set_value("second query")
        with patch("synthly.services.provider_search.open_provider_search",
                   return_value=(iter([SearchPage([paper], False)]), "ACM")):
            app.button[0].click().run()
            self.poll_search(app)
        self.assertFalse(app.exception)
        result_filter = app.multiselect(key="result_sources")
        self.assertEqual(result_filter.options, ["ACM via Crossref"])
        self.assertEqual(result_filter.value, [])
