# Search sources

Synthly builds a new request from the keywords and search section entered for each run. [Source configuration](../config/sources.json) contains provider endpoints and credential names.

| Source | Database default | Additional search sections | Access |
| --- | --- | --- | --- |
| arXiv | Title and abstract | Title, abstract | Public [arXiv API](https://info.arxiv.org/help/api/user-manual.html) |
| ACM Digital Library | ACM publisher metadata via Crossref | Title, filtered across Crossref search pages | Public [Crossref API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) |
| IEEE Xplore | Configured metadata and abstract | Title, abstract, publication keywords | Approved [IEEE Metadata API](https://developer.ieee.org/docs/read/Metadata_API_details) key |
| Scopus | Title, abstract, and keywords | Title, abstract, publication keywords | Authorized [Scopus Search API](https://dev.elsevier.com/documentation/SCOPUSSearchAPI.wadl) access |
| ScienceDirect | Article and chapter content, excluding references | Title, full article | Authorized [ScienceDirect Search API v2](https://dev.elsevier.com/tecdoc_sdsearch_migration.html) access |
| Springer Nature | General metadata search | Title, publication keywords | [Springer Nature Meta API](https://dev.springernature.com/docs/supported-query-params/) key |

ACM results are labeled **ACM via Crossref**. In title searches, Synthly checks the titles returned by Crossref's bibliographic search. Databases with unavailable sections, missing credentials, or request errors are reported in the source status table.
