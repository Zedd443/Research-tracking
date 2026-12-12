"""FastAPI entry point. Use one loopback process for the local catalog."""
import csv
from contextlib import asynccontextmanager
from datetime import date
import io
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Literal
from urllib.parse import unquote, urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .metadata import CATEGORIES, normalize_doi, normalize_isbn, normalize_openalex, openalex_record, safe_url
from .providers import ProviderError, Providers, QuotaStop, SELECT
from .store import EXPORT_COLUMNS, FIELDS, SOURCES, TRACK, Store
from .sync import Sync

ROOT = Path(__file__).resolve().parents[1]
Category = Literal["Finance", "Mathematics & Statistics", "Quantitative Finance & Trading", "Medicine & Health"]
Source = Literal["Not Downloaded", "Open Access", "University Access", "Publisher Website", "External Source", "Other"]
Reading = Literal["Unread", "Reading", "Read"]


class Tracking(BaseModel):
    downloaded: bool | None = None
    download_source: Source | None = None
    reading: Reading | None = None
    bookmarked: bool | None = None
    category_override: Category | None = None
    first_download: date | None = None
    latest_download: date | None = None
    started_reading: date | None = None
    completed_reading: date | None = None

    def changes(self):
        return {key: value for key, value in self.model_dump(exclude_unset=True, mode="json").items()
                if value is not None or key == "category_override"}


class Bulk(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)
    tracking: Tracking


class Settings(BaseModel):
    start_year: int | None = Field(default=None, ge=1, le=date.max.year)
    library_url: str | None = None
    theme: Literal["light", "dark", "system"] | None = None

    @field_validator("library_url")
    @classmethod
    def portal(cls, value):
        if value is not None and not safe_url(value):
            raise ValueError("Enter a complete HTTP or HTTPS URL.")
        return value


class SyncRequest(BaseModel):
    mode: Literal["historical", "incremental", "refresh"]
    categories: list[Category] = Field(min_length=1, max_length=4)
    start_year: int = Field(ge=1, le=date.max.year)
    end_year: int = Field(ge=1, le=date.max.year)


class ImportRequest(BaseModel):
    method: Literal["doi", "openalex", "isbn", "url", "manual"]
    value: str = Field(min_length=1, max_length=2000)
    title: str | None = Field(default=None, max_length=2000)
    category: Category | None = None
    type: Literal["Paper", "Book"] | None = None
    authors: list[str] | None = None
    year: int | None = Field(default=None, ge=1, le=date.max.year)
    edition: str | None = Field(default=None, max_length=100)


def import_publication(store, providers, payload):
    value = payload.value.strip()
    record, key, isbn, url, doi = None, None, None, None, None
    if not value:
        raise ValueError("Enter a publication identifier or title.")
    method = payload.method
    if method == "url":
        url = safe_url(value)
        if not url:
            raise ValueError("Enter a complete HTTP or HTTPS publication URL.")
        parsed = urlsplit(url)
        if normalize_doi(url):
            method = "doi"
        elif normalize_openalex(url):
            method = "openalex"
        else:
            embedded = re.search(r"10\.\d{4,9}/[^?#]+", unquote(parsed.path))
            if embedded and (embedded_doi := normalize_doi(embedded.group())):
                method, value = "doi", embedded_doi
            else:
                key = "url:" + url
    if method == "doi":
        doi = normalize_doi(value)
        if not doi:
            raise ValueError("Enter a valid DOI.")
        key = "doi:" + doi
    elif method == "openalex":
        identifier = normalize_openalex(value)
        if not identifier:
            raise ValueError("Enter an OpenAlex work ID such as W2741809807.")
        key = "openalex_id:" + identifier
    elif method == "isbn":
        isbn = normalize_isbn(value)
        if not isbn:
            raise ValueError("Enter an ISBN-10 or ISBN-13 with a valid check digit.")
        key = "isbn:" + isbn
    if method == "isbn" and payload.edition:
        local = store.lookup_records([key]).get(key, [])
        exact = [book["id"] for book in local if book["edition"] == payload.edition]
        if len(exact) == 1:
            return exact[0]
        if local and payload.title and payload.category:
            return store.add_manual({"title": payload.title, "isbn": [isbn], "edition": payload.edition,
                                     "publication_year": payload.year, "source_provider": "Manual", "type": "Book",
                                     "category": payload.category, "authors": payload.authors})
    elif key and (existing := store.find(key)):
        return existing
    if method == "url" and (existing := store.find_url(url)):
        return existing
    if method == "doi":
        try:
            record = providers.by_doi(doi)
        except ProviderError:
            if not (payload.title and payload.category and payload.type):
                raise
    elif method == "openalex":
        work = providers.alex("works/" + identifier)
        record = openalex_record(work) if work else None
        if work and not record:
            raise ValueError("OpenAlex classified this publication as an excluded type.")
    elif method == "isbn":
        record = providers.by_isbn(isbn)
    elif method == "url" and providers.key:
        if any(char in url for char in ',|"'):
            raise ValueError("URL contains reserved filter characters. Use a DOI or add the URL manually in the form.")
        try:
            works = providers.alex("works", {"filter": f'locations.landing_page_url:"{url}"',
                                             "per_page": 10, "select": SELECT}, "list")
        except ProviderError:
            if not (payload.title and payload.category):
                raise
            works = None
        matches = [openalex_record(work) for work in (works or {}).get("results", [])]
        matches = [item for item in matches if item]
        if len(matches) == 1:
            record = matches[0]
        elif len(matches) > 1:
            raise ValueError("Several works have this URL. Use the specific DOI or OpenAlex ID.")
    if record:
        metadata_category = record.get("category")
        record["category"] = metadata_category or payload.category
        if not record["category"]:
            raise ValueError("Choose a primary category for this publication.")
        ids, _ = store.upsert([record])
        if payload.category and metadata_category and payload.category != metadata_category:
            store.patch_tracking(ids, {"category_override": payload.category})
        return ids[0]
    title = value if method == "manual" else (payload.title or "").strip()
    if method == "openalex":
        raise ValueError("No eligible work was found with this OpenAlex ID.")
    if not (title and payload.category and (payload.type or isbn)):
        raise ValueError("No matching metadata found. Enter a title, primary category and publication type to add it manually.")
    manual = {"source_provider": "Manual", "title": title, "category": payload.category,
              "type": "Book" if isbn else payload.type, "publication_year": payload.year,
              "authors": [item.strip() for item in payload.authors or [] if item.strip()] or None,
              "edition": payload.edition, "doi": doi, "isbn": [isbn] if isbn else None, "official_url": url}
    return store.add_manual(manual)


def csv_buffer(records):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_COLUMNS)
    yield buffer.getvalue()
    for record in records:
        buffer.seek(0)
        buffer.truncate()
        values = []
        for key in EXPORT_COLUMNS:
            value = record.get(key)
            if isinstance(value, list):
                value = "; ".join(value)
            if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
                value = "'" + value
            values.append(value)
        writer.writerow(values)
        yield buffer.getvalue()


def csv_import(store, payload, category, kind):
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig")), strict=True)
    headings = {re.sub(r"[ -]+", "_", field.strip().lower()) for field in reader.fieldnames or []}
    if not {"doi", "title"}.intersection(headings):
        raise ValueError("The CSV must have a DOI or title column.")
    accepted, errors = 0, []
    for index, raw in enumerate(reader, 2):
        data = {re.sub(r"[ -]+", "_", name.strip().lower()): (value or "").strip()
                for name, value in raw.items() if name is not None}
        try:
            doi = normalize_doi(data.get("doi"))
            if data.get("doi") and not doi:
                raise ValueError("Invalid DOI.")
            identifier = store.find("doi:" + doi) if doi else None
            target_category = data.get("category") or category
            target_type = data.get("type") or kind
            if target_category not in CATEGORIES or target_type not in {"Paper", "Book"}:
                raise ValueError("Invalid category or type.")
            year = data.get("publication_year") or data.get("year")
            if year and not 1 <= int(year) <= date.max.year:
                raise ValueError("Invalid publication year.")
            status = (data.get("download_status") or data.get("downloaded") or "").lower()
            reading = (data.get("reading_status") or data.get("reading") or "").title()
            patch = {}
            if status:
                if status not in {"downloaded", "not downloaded", "true", "false", "yes", "no", "1", "0"}:
                    raise ValueError("Invalid download status.")
                patch["downloaded"] = status in {"downloaded", "true", "yes", "1"}
            if reading:
                patch["reading"] = reading
            if source := data.get("download_source"):
                patch["download_source"] = source.title().replace("Not Downloaded", SOURCES[0])
            if value := data.get("bookmarked"):
                if value.lower() not in {"true", "false", "1", "0", "yes", "no"}:
                    raise ValueError("Invalid bookmarked status.")
                if value.lower() in {"true", "1", "yes"}:
                    patch["bookmarked"] = True
            for field in ("first_download", "latest_download", "started_reading", "completed_reading"):
                if data.get(field):
                    patch[field] = date.fromisoformat(data[field]).isoformat()
            patch = Tracking(**patch).changes()
            if not identifier:
                if not data.get("title"):
                    raise ValueError("A title is required for a DOI that is not already in the catalog.")
                identifier = store.add_manual({"title": data["title"], "doi": doi, "type": target_type,
                                               "category": target_category, "publication_year": int(year) if year else None,
                                               "authors": [a.strip() for a in data.get("authors", "").split(";") if a.strip()] or None,
                                               "source_provider": "Manual"})
            if patch:
                store.patch_tracking([identifier], patch, merge=True)
            accepted += 1
        except (ValueError, KeyError) as error:
            if len(errors) < 50:
                errors.append({"row": index, "message": str(error).splitlines()[0]})
    return {"accepted": accepted, "errors": errors}


async def read_upload(file):
    payload = await file.read(32 * 1024 * 1024 + 1)
    if len(payload) > 32 * 1024 * 1024:
        raise HTTPException(413, "File exceeds 32 MB.")
    return payload


def restore(store, backup):
    if not isinstance(backup, dict) or backup.get("version") != 1:
        raise ValueError("Unrecognized backup format.")
    settings = Settings(**backup["settings"]).model_dump(exclude_none=True)
    prepared = {}
    for person in backup["tracking"]:
        changes = {key: value for key, value in person.items() if key in TRACK and key != "activity_at" and value is not None}
        prepared[person["publication_id"]] = Tracking(**changes).changes()
    publications = backup["publications"]
    if not isinstance(publications, list):
        raise ValueError("Invalid publications in backup.")
    supported = {}
    for record in publications:
        identifier = record["id"]
        if not isinstance(identifier, str) or not record.get("title") or record.get("category") not in CATEGORIES:
            raise ValueError("Invalid publication in backup.")
        if record.get("type") not in {"Paper", "Book"} or record.get("source_provider") not in {"Manual", "OpenAlex", "Crossref"}:
            raise ValueError("Invalid publication type or provider in backup.")
        normalized = {key: value for key, value in record.items() if key in FIELDS and key != "search_text"}
        for field in ("official_url", "oa_pdf_url"):
            normalized[field] = safe_url(record.get(field))
        supported[identifier] = normalized
    if not prepared.keys() <= supported.keys():
        raise ValueError("Backup contains tracking without a corresponding publication.")
    with store.lock:
        for identifier, record in supported.items():
            if record["source_provider"] == "Manual":
                actual = store.add_manual(record)
            else:
                # Restore snapshots without replacing newer local provider metrics.
                current = store.find("doi:" + record["doi"]) if record.get("doi") else None
                if not current and record.get("openalex_id"):
                    current = store.find("openalex_id:" + record["openalex_id"])
                actual = current or (store.upsert([record])[0][0])
            if identifier in prepared:
                store.patch_tracking([actual], prepared[identifier], merge=True)
        store.set_settings(settings)
    return {"restored": len(supported)}


def create_app(directory=None, provider=None, dist=None):
    load_dotenv(ROOT / ".env")
    folder = Path(directory or os.getenv("RESEARCH_DATA_DIR") or ROOT / "data")
    if not folder.is_absolute():
        folder = ROOT / folder
    frontend = Path(dist or ROOT / "frontend" / "dist")

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(folder)
        app.state.provider = provider or Providers(os.getenv("OPENALEX_API_KEY", ""), os.getenv("CROSSREF_MAILTO", ""))
        app.state.sync = Sync(app.state.store, app.state.provider)
        try:
            yield
        finally:
            app.state.sync.close()
            app.state.provider.close()
            app.state.store.close()

    app = FastAPI(title="Research Library", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"])

    @app.middleware("http")
    async def local_writes(request, call_next):
        origin = request.headers.get("origin")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
            if urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
                return JSONResponse({"detail": "This device only accepts local app writes."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(QuotaStop)
    async def quota_error(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=429)

    @app.exception_handler(ProviderError)
    async def provider_error(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=502)

    @app.exception_handler(ValueError)
    async def invalid(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(KeyError)
    async def missing(_request, _error):
        return JSONResponse({"detail": "Record not found."}, status_code=404)

    @app.get("/api/publications")
    def search(request: Request, page: int = 1, size: int = 25):
        if size not in {25, 50, 100, 200}:
            raise ValueError("Page size must be 25, 50, 100 or 200.")
        return app.state.store.search(request.query_params, max(1, page), size)

    @app.get("/api/publications/{identifier}")
    def detail(identifier: str):
        result = app.state.store.detail(identifier)
        if not result:
            raise KeyError(identifier)
        return result

    @app.patch("/api/publications/{identifier}/tracking")
    def track(identifier: str, patch: Tracking):
        app.state.store.patch_tracking([identifier], patch.changes())
        return detail(identifier)

    @app.patch("/api/tracking")
    def bulk_track(payload: Bulk):
        return {"updated": app.state.store.patch_tracking(payload.ids, payload.tracking.changes())}

    @app.post("/api/import")
    def add(payload: ImportRequest):
        return {"id": import_publication(app.state.store, app.state.provider, payload)}

    @app.post("/api/import/csv")
    def add_csv(file: UploadFile, category: Category, type: Literal["Paper", "Book"]):
        payload = file.file.read(32 * 1024 * 1024 + 1)
        if len(payload) > 32 * 1024 * 1024:
            raise HTTPException(413, "File exceeds 32 MB.")
        try:
            return csv_import(app.state.store, payload, category, type)
        except (UnicodeDecodeError, csv.Error) as error:
            raise ValueError("Use a valid UTF-8 CSV file.") from error

    @app.get("/api/export/csv")
    def export_csv(request: Request):
        app.state.store.filters(request.query_params)
        return StreamingResponse(csv_buffer(app.state.store.export_rows(request.query_params)), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="research-tracking.csv"'})

    @app.get("/api/overview")
    def overview():
        result = app.state.store.overview()
        completed = [job["completed_at"] for job in app.state.store.jobs() if job["completed_at"]]
        result["last_sync"] = max(completed, default=None)
        return result

    @app.get("/api/settings")
    def get_settings():
        return app.state.store.settings() | {"openalex_key_configured": bool(app.state.provider.key)}

    @app.patch("/api/settings")
    def change_settings(payload: Settings):
        app.state.store.set_settings(payload.model_dump(exclude_none=True))
        return get_settings()

    @app.get("/api/backup")
    def backup():
        return JSONResponse(json.loads(json.dumps(app.state.store.backup(), default=str)),
                            headers={"Content-Disposition": 'attachment; filename="research-backup.json"'})

    @app.post("/api/restore")
    async def load_backup(file: UploadFile):
        payload = await read_upload(file)
        try:
            return restore(app.state.store, json.loads(payload))
        except (TypeError, AttributeError, KeyError, ValidationError) as error:
            raise ValueError("Invalid backup content.") from error

    @app.get("/api/export/parquet")
    def export_parquet():
        with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as target:
            path = Path(target.name)
        try:
            with app.state.store.lock:
                app.state.store.db.execute("COPY (SELECT * EXCLUDE(search_text) FROM publications) TO ? (FORMAT PARQUET)",
                                           [str(path)])
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return FileResponse(path, filename="publication-metadata.parquet", background=BackgroundTask(path.unlink))

    @app.get("/api/sync")
    def sync_history():
        result = app.state.sync.history()
        result["jobs"] = [Sync.summary(job) for job in result["jobs"]]
        return result

    @app.post("/api/sync")
    def start_sync(payload: SyncRequest):
        if not payload.start_year <= payload.end_year <= date.today().year:
            raise ValueError("Select a year range ending in or before the current year.")
        return app.state.sync.create(payload.mode, list(dict.fromkeys(payload.categories)),
                                     payload.start_year, payload.end_year)

    @app.post("/api/sync/{identifier}/{action}")
    def control_sync(identifier: str, action: Literal["pause", "resume"]):
        return getattr(app.state.sync, action)(identifier)

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        asset = (frontend / path).resolve()
        if frontend.resolve() in asset.parents and asset.is_file():
            return FileResponse(asset)
        index = frontend / "index.html"
        if not index.is_file():
            raise HTTPException(503, "Build the frontend with npm run build or use the launch script.")
        return FileResponse(index)

    return app


app = create_app()
