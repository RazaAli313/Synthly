# Source lock v1

The [source manifest](../config/sources.json) fixes the six providers and the initial offline corpus profiles. It uses the latest explicit query for each provider in *TOSEM Search Queries.pdf*, pages 11–15. Earlier ABC and ABD runs remain part of the supplied research record. They are outside this pilot profile. Historical counts identify the chosen variants and may differ from future runs.

| Source | Locked pilot profile | Acquisition |
| --- | --- | --- |
| IEEE Xplore | ABC in all metadata, all dates, conferences and journals. Historical count 1,278 after filters. | [IEEE Metadata API](https://developer.ieee.org/docs/read/Searching_the_IEEE_Xplore_Metadata_API) with a key. |
| ACM Digital Library | ABC in abstracts, all dates. Historical count 388. | Authorized CSV or BibTeX export for the pilot. Automated acquisition depends on access to an ACM-approved interface. [ACM features](https://libraries.acm.org/binaries/content/assets/libraries/acmo/tbi-an-acm-digital-library-flyer-a4-mar25.pdf). |
| Scopus | Two Boolean blocks over title, abstract and keywords. Historical count 92. | [Scopus Search API](https://dev.elsevier.com/documentation/ScopusSearchAPI.wadl) with an Elsevier key and any applicable access entitlement. |
| ScienceDirect | Explainability terms AND code. Research articles and conference abstracts in three listed venues, English, Computer Science. Historical count 237. | [ScienceDirect Search API v2](https://dev.elsevier.com/tecdoc_sdsearch_migration.html) with applicable entitlement. An authorized export can supply filters the API cannot reproduce. |
| arXiv | ABC in abstracts using the final script variant. Historical count 800. | [arXiv query API](https://info.arxiv.org/help/api/user-manual.html) with paginated Atom responses. |
| Springer Nature | Two Boolean blocks, conferences and research articles, with AI, CS and Software Engineering criteria. Historical count 76. | [Springer Nature Meta API v2](https://dev.springernature.com/docs/api-endpoints/meta-api/) with a key. Verify the plan's taxonomy and document-type options. |

## Reproduction notes

- The IEEE query has three wildcard terms. IEEE documents a two-wildcard limit for `querytext`. The adapter must partition the first OR group across requests, retain the other groups and filters in every request, and union results by IEEE record ID. [IEEE search parameters](https://developer.ieee.org/docs/read/Metadata_API_details).
- ScienceDirect's displayed 2002–2007 range is recorded as an observation. The supplied brief lists the venue, language, subject, and article-type filters explicitly.
- The ScienceDirect line has an unmatched closing parenthesis in the PDF. The manifest adds the opening parenthesis around the OR group. The final arXiv excerpt ends within its third block. The manifest closes that block and omits commented-out terms.
- Springer Nature taxonomy labels and content types must be checked against the account's actual access. Several search constraints require a premium plan. [Springer Nature supported query parameters](https://dev.springernature.com/docs/supported-query-params/).
- Each acquisition records the effective query, applied criteria, raw response or export, source record counts, and status. If the required field or filter cannot be applied, the source is incomplete until a matching export or an approved equivalent is available.
