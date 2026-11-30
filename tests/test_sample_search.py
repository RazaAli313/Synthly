import unittest

from athena.models.literature import SearchRequest
from athena.services.sample_search import search_sample


class SampleSearchTests(unittest.TestCase):
    def test_boolean_precedence_and_filters(self):
        results = search_sample(SearchRequest(
            query='("code generation" OR attribution) AND NOT software',
            sources=["arxiv"],
            year_from=2024,
        ))
        self.assertEqual([(result.id, result.doi) for result in results], [("sample-2", None)])

    def test_rejects_incomplete_group(self):
        with self.assertRaisesRegex(ValueError, "Close each parenthesized group"):
            search_sample(SearchRequest(query="(code OR repair"))
