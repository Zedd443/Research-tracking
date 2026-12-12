# Research Library

Research Library is a local academic catalog and reading tracker for Finance, Mathematics & Statistics, Quantitative Finance & Trading, and Medicine & Health. It indexes papers and academic books from OpenAlex, and keeps downloads, reading history, bookmarks, and category corrections in a separate local database.

## Start the app

Install **Python 3.11+** and **Node.js 22+**. On Windows, run `start.bat`. On macOS or Linux, run `./start.sh`. The first launch installs dependencies and builds the frontend. Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). Stop the server with Ctrl+C. The launch scripts reuse installed dependencies after setup. Set `RESEARCH_PORT` in the shell to change the port.

Manual title entry, CSV import, local search, and tracking work offline. OpenAlex ID and DOI lookups can start without an API key. For bulk collection and refresh, copy `.env.example` to `.env`, set `OPENALEX_API_KEY` to a [free OpenAlex API key](https://openalex.org/settings/api), and restart. A free account requires no payment method. `CROSSREF_MAILTO` is optional for public Crossref lookups. Set `RESEARCH_DATA_DIR` to use a different local data directory.

## Collect and track publications

1. In **Metadata Sync**, choose **Historical collection / backfill**, your categories, and a year range. The default start is 2022. The end defaults to the current year, including in future years.
2. Search the catalog while pages arrive. Category, date, source, impact, access and personal status filters can be combined. The URL preserves the search, filters, sort order and page. Use the checkboxes for page-level bulk edits.
3. Use **Recent publication update** to revisit overlapping date windows. Use historical backfill to revisit older years and **Refresh citation counts** to refresh existing records by identifier.
4. Open access links go to available external copies. The university library portal is configurable and defaults to [Universitas Terbuka Library](https://ut.mapmyaccess.com/). Record downloaded publications using the download source dropdown, including copies obtained outside the app. Opening a link leaves the tracking history unchanged.
5. Use **Settings → Download personal backup** for a JSON backup of settings, tracking, manual imports and metadata for tracked works. **Restore backup** merges it into the current catalog and applies the saved preferences. For a full data-directory copy, close the app first. The catalog can also be exported as Parquet, and filtered results or tracking history as CSV.

### CSV import

Use UTF-8 with a header. A previously unknown DOI needs a title. To fill metadata from an identifier, use **Add publication**. Choose a default category and type for new CSV rows. Columns `category` and `type` can set a different value for a row.

```csv
doi,title,publication_year,download_status,reading_status,download_source
```

Fill in the actual title, DOI, or both before importing. Download values include `Downloaded` and `Not Downloaded`. Reading values are `Unread`, `Reading`, and `Read`. Optional date columns `first_download`, `latest_download`, `started_reading`, and `completed_reading` use ISO dates. A repeated CSV import keeps existing history and can advance tracking statuses.

## Data sources and sync

- OpenAlex is the catalog source. Crossref provides fallback identifier lookup and fills missing bibliographic fields for manual imports. No paid integrations are used.
- The app checks OpenAlex's reported balance, request cost and plan limits before keyed metadata requests. It refuses keys with prepaid credit or a daily budget above the free tier, serializes requests, and pauses at the provider limit. A checkpoint saves after each page. Use **Resume** after the reset or an interrupted request.
- Collection uses publication dates, primary topic fields, subfields, and selected topics. Recent sync revisits at least 120 days within the selected year range, and overlaps earlier successful coverage when available. Older late-indexed works can be picked up by revisiting their publication years. OpenAlex's exact created/updated-date sync is a paid feature and is disabled in this app.
- Classification uses the provider's primary topic, its hierarchy, and deterministic title rules. The app keeps one main category per work. Category corrections are personal settings. Provider coverage and topic assignment affect which publications are discoverable.
- Normalized percentile and FWCI are provided by OpenAlex. The impact label describes citation performance in the provider's reference cohort. Citations per year divides citations by publication age in years, with a one-year minimum. Missing dates or metrics appear as unavailable. See the [OpenAlex authentication docs](https://help.openalex.org/api/authentication/), [filter reference](https://help.openalex.org/api/filtering/), and [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/).

## Development and verification

Use one server process for the data directory. React Router handles browser routes and FastAPI serves the built SPA and the API. DuckDB stores the indexed catalog and runs analytical and paginated queries. SQLite stores tracking, settings, and sync state. The app opens on the loopback interface.

After running the launch script once, run the following from the repository root on macOS/Linux. On Windows, use `.venv\Scripts\python.exe`.

```sh
.venv/bin/python -m pip install -r tests/requirements.txt
.venv/bin/python -m pytest -q
.venv/bin/python scripts/benchmark.py
cd frontend
npm run build
npx playwright install chromium
npm run test:e2e
```

Playwright uses a separate temporary catalog. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` if using an installed Chromium binary. Vite's optional dev server proxies API calls to port 8765. See [implementation and benchmarks](docs/implementation.md) for storage, collection and performance details.
