# Synthly

Synthly searches scholarly databases with keywords you enter for each run. It combines returned citations into a downloadable bibliography, merges matching DOIs, and retains records without a DOI.

## Search in Streamlit

Run from the repository root with Python 3.12 and uv.

```bash
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Open [Synthly](http://127.0.0.1:8501), select databases, then enter one keyword or phrase per line. Choose **Search in** and click **Find papers** to retrieve the first batch from each supported source. Use **Results page** to select a loaded page of up to 500 citations. Use **Load more from databases** for the next batches, or **Fetch all remaining** to continue within each provider’s search window and quota. **Stop and keep results** preserves the records already retrieved. The source filter applies to the table and the CSV, which includes all loaded citations matching that filter across display pages.

Copy [`.env.example`](.env.example) to `.env` in the repository root, then put your Elsevier Developer Portal key after `ELSEVIER_API_KEY=`. Synthly uses that key for Scopus and ScienceDirect. If Elsevier issued an institutional token, set `ELSEVIER_INST_TOKEN` as well. The app reads `.env` when you search. Variables already set in the process take precedence.

**Database default** uses each provider's usual search scope. Choose **Title**, **Abstract**, **Publication keywords**, or **Full article** when you need a specific section. [Source coverage and access](docs/sources.md) lists the available sections and required credentials.

## Deploy on Streamlit Community Cloud

Deploy `streamlit_app.py` from the `stage` branch with Python 3.12. Community Cloud installs the project from `uv.lock`.

Set the API credentials you have in **Advanced settings → Secrets** during deployment, or **App settings → Secrets** after deployment. Use top-level TOML keys so Streamlit exposes them as environment variables. The optional Elsevier institutional token is only needed if Elsevier issued one for your account.

```toml
ELSEVIER_API_KEY = ""
SPRINGER_NATURE_API_KEY = ""
IEEE_XPLORE_API_KEY = ""
ELSEVIER_INST_TOKEN = ""
```

## Command line

```bash
uv run --locked synthly-papers --source all --section title "code generation" interpretability -o data/papers.csv
```

Use `--section default`, `title`, `abstract`, `keywords`, or `full-text`. The CLI defaults to arXiv, accepts multiple `--source` arguments, and reads credentials from the same `.env` file. Pass `--limit` only if you want a smaller number of results per source.

To combine a local citation file with a CLI search, pass `--import SOURCE=FILE`. CSV and BibTeX are supported. Choose a new output path for each run.

On macOS, prefix the command with `SSL_CERT_FILE=/etc/ssl/cert.pem` when your Python installation is missing a trusted CA bundle.

## Tests

```bash
uv run --locked python -m unittest discover -s tests -v
```
