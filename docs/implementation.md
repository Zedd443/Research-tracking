# Implementation notes

## Storage and identity

- `catalog.duckdb` stores provider metadata, a separate lookup table of identity keys, and redirects for reconciled internal IDs. It enforces uniqueness on normalized DOI and OpenAlex ID. ISBNs are checksum-validated and compared alongside known edition and year information. Fallback title, year and author fingerprints are conservative. An ambiguous match stays separate. Different DOIs for a preprint and its journal article are preserved, with links when a source explicitly supplies the relationship.
- `personal.sqlite3` stores tracking, settings, job checkpoints and bibliographic snapshots for personal backups. A temporary DuckDB projection joins those fields for search and reporting. SQLite remains authoritative and the projection is rebuilt on startup. Metadata upserts use stable IDs and leave the tracking rows alone. When two partial records are proven to be the same publication, the old detail URL resolves to the survivor and the tracking state is reconciled.
- Publication dates with only month/year precision are represented as a publication year and a missing exact date. Citation velocity uses the exact date when known. A missing normalized citation percentile yields N/A independently of citation count. When a provider refresh removes a normalized score or an open-access link, the catalog reflects the missing value.
- Full text, university credentials, local PDF paths and test fixtures are outside production storage. Available external PDF links are taken from open locations reported by OpenAlex.

## Collection

Historical work is paged by category scope and quarter. A single background worker processes a page at a time and writes metadata in batches. The SQLite checkpoint retains the scope, cursor or refresh position, and counts. If the process ends during a page, the page can be replayed safely. A replay after a crash between the DuckDB commit and SQLite checkpoint can count a previously inserted row as an update.

OpenAlex offers a free daily metered budget. The implementation checks the account budget and endpoint cost through `/rate-limit` for keyed work and rejects prepaid balances or larger paid budgets. It uses cursor paging with 100 rows per request. Transient errors back off exponentially and honor `Retry-After`. Lookups through Crossref take place one at a time and stay at or below one request per second. OpenAlex content download endpoints are outside the ingestion flow.

The synchronized catalog reflects provider coverage and the configured topic selectors. Records that lack a defensible category or eligible type are skipped. Manual category selection can be used for an otherwise eligible identifier import. When a publisher URL lookup is unavailable, it can be saved with explicitly entered title, category and type.

## Search benchmark

The benchmark invokes the same DuckDB search method as the API. The generated catalog contains title tokens, author-like strings, skewed topics and search entries around 800–900 bytes. Each query ran five times through the application's filtered count, sort and paginated retrieval. Results below are median milliseconds from this development environment. Hardware and actual abstracts affect timings.

| Search | 100,000 rows | 1,000,000 rows | 3,000,000 rows |
|---|---:|---:|---:|
| Latest publications | 17 | 34 | 146 |
| Two-term title/abstract query | 107 | 222 | 772 |
| Rare topic | 95 | 202 | 760 |
| Category, year and impact | 20 | 55 | 155 |
| Three terms sorted by citations | 137 | 302 | 1,063 |
| Deep pagination sorted by citations | 52 | 220 | 818 |

The catalog uses indexed identifier lookups, a denormalized searchable text column, bounded text queries, vectorized columnar scans and SQL top-N sorting. The DuckDB memory limit is 2 GB with four worker threads. Benchmark rows exercise the search path and omit production identity/alias storage, so benchmark disk size is not a forecast for a full catalog. This measured latency keeps full-text search inside DuckDB and avoids extension installation and index rebuilds during synchronization. Large catalog CSV exports stream in bounded batches, and Parquet export writes directly to a temporary file.
