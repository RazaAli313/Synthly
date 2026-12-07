import csv
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from synthly.services.paper_search import arxiv_papers, consolidate, export_papers, keyword_query, write_csv


def atom_page(identifier: str, doi: str = "") -> BytesIO:
    return BytesIO(f"""<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:arxiv="http://arxiv.org/schemas/atom"
        xmlns:os="http://a9.com/-/spec/opensearch/1.1/">
      <os:totalResults>2</os:totalResults>
      <entry><id>http://arxiv.org/abs/{identifier}</id><title>Sample paper</title>
        <author><name>Example Author</name></author><published>2025-01-01</published>
        <arxiv:doi>{doi}</arxiv:doi>
      </entry>
    </feed>""".encode())


class PaperSearchTests(TestCase):
    def test_arxiv_queries_fields_and_paginates(self):
        query = keyword_query(["code generation", "interpretability"])
        self.assertEqual(query, '(ti:"code generation" OR abs:"code generation") '
                                'AND (ti:"interpretability" OR abs:"interpretability")')
        self.assertEqual(keyword_query(["code generation"], ("ti",)), 'ti:"code generation"')
        with patch("synthly.services.paper_search.urlopen", side_effect=[atom_page("2501.00001"),
                                                                      atom_page("2501.00002")]) as fetch:
            with patch("synthly.services.paper_search.sleep") as delay:
                papers = list(arxiv_papers("https://export.arxiv.org/api/query", query, None))
        self.assertEqual(len(papers), 2)
        self.assertEqual(papers[0]["authors"], "Example Author")
        self.assertEqual(papers[0]["url"], "https://arxiv.org/abs/2501.00001")
        second_query = parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)
        self.assertEqual(second_query["start"], ["1"])
        delay.assert_called_once_with(3)

    def test_arxiv_prefers_publication_doi_and_uses_preprint_doi_when_missing(self):
        query = keyword_query(["code generation"])
        cases = (
            ("2501.00001v3", "https://doi.org/10.1234/ABC", "10.1234/abc"),
            ("2501.00001v3", "", "10.48550/arxiv.2501.00001"),
            ("hep-th/9711200v2", "", "10.48550/arxiv.hep-th/9711200"),
            ("unexpected", "", ""),
        )
        for identifier, supplied, expected in cases:
            with self.subTest(identifier=identifier, supplied=supplied):
                with patch("synthly.services.paper_search.urlopen", return_value=atom_page(identifier, supplied)):
                    papers = list(arxiv_papers("https://export.arxiv.org/api/query", query, 1))
                self.assertEqual(papers[0]["doi"], expected)

    def test_export_merges_doi_and_retains_all_without_doi(self):
        with TemporaryDirectory() as temp:
            csv_path = Path(temp) / "results.csv"
            bib_path = Path(temp) / "results.bib"
            csv_path.write_text("Document Title,DOI,Publication Year\n"
                                "A paper,https://doi.org/10.1234%2FABC,2025\n"
                                "Unidentified,,2025\n", encoding="utf-8")
            bib_path.write_text("@article{paper, title={A paper}, doi={10.1234/abc}}\n"
                                "@article{other, title={Unidentified}}", encoding="utf-8")
            results = consolidate([*export_papers(csv_path, "IEEE Xplore"), *export_papers(bib_path, "ACM")])
            self.assertEqual([row["doi"] for row in results], ["10.1234/abc", "", ""])
            self.assertEqual(results[0]["sources"], "IEEE Xplore; ACM")
            output = Path(temp) / "combined.csv"
            write_csv(output, results)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 3)
            with self.assertRaises(FileExistsError):
                write_csv(output, results)
