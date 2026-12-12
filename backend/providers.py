"""Official metadata APIs. All OpenAlex list calls are protected by a free-budget preflight."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from threading import Event, Lock
import time
from urllib.parse import quote

import httpx

from .metadata import BOOK_TYPES, crossref_record, normalize_isbn, openalex_record

SELECT = (
    "id,doi,title,publication_year,publication_date,publication_date_precision,ids,language,"
    "primary_location,parent_works,type,open_access,authorships,fwci,cited_by_count,"
    "citation_normalized_percentile,primary_topic,topics,locations,best_oa_location,"
    "referenced_works_count,abstract_inverted_index"
)


class ProviderError(Exception):
    pass


class QuotaStop(ProviderError):
    pass


class Stopped(ProviderError):
    pass


def retry_after(value):
    try:
        return max(0, float(value))
    except (ValueError, TypeError):
        try:
            when = parsedate_to_datetime(value)
            return max(0, (when - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


class Providers:
    def __init__(self, key="", mailto="", transport=None):
        self.key = key.strip()
        self.mailto = mailto.strip()
        self.client = httpx.Client(timeout=25, transport=transport, follow_redirects=False,
                                   headers={"User-Agent": "LocalResearchLibrary/1.0"})
        self.openalex_lock = Lock()
        self.crossref_lock = Lock()
        self.last_crossref = 0.0
        self.remaining = None
        self.reset = None

    def close(self):
        self.client.close()

    def request(self, url, params, headers, stop, failure):
        for attempt in range(5):
            if stop.is_set():
                raise Stopped("Paused by user.")
            delay = 0
            try:
                response = self.client.get(url, params=params, headers=headers)
            except httpx.RequestError:
                response = None
            if response is not None:
                if response.status_code in {200, 404, 301, 302, 307, 308}:
                    return response
                if response.status_code == 429:
                    try:
                        reason = response.json().get("reason")
                    except ValueError:
                        reason = None
                    if reason == "daily_budget":
                        failure()
                        self.remaining = 0
                        raise QuotaStop("OpenAlex daily free budget reached. Resume after the UTC reset.")
                if response.status_code not in {429, 500, 502, 503, 504}:
                    failure()
                    raise ProviderError(f"Metadata provider returned HTTP {response.status_code}.")
                delay = retry_after(response.headers.get("Retry-After"))
            failure()
            if attempt == 4:
                if delay:
                    raise ProviderError(f"Provider is busy. Retry after {round(delay)} seconds.")
                raise ProviderError("Metadata service unavailable after several attempts.")
            if stop.wait(max(delay, 2 ** attempt)):
                raise Stopped("Paused by user.")

    def budget(self, kind, headers, stop, failure):
        response = self.request("https://api.openalex.org/rate-limit", {}, headers, stop, failure)
        try:
            quota = response.json()["rate_limit"]
            daily = Decimal(str(quota["daily_budget_usd"]))
            remaining = Decimal(str(quota["daily_remaining_usd"]))
            prepaid = Decimal(str(quota["prepaid_balance_usd"]))
            price = Decimal(str(quota["endpoint_costs_usd"][kind]))
            if not all(value.is_finite() and value >= 0 for value in (daily, remaining, prepaid, price)):
                raise ValueError
        except (KeyError, ValueError, TypeError, InvalidOperation):
            raise QuotaStop("OpenAlex did not confirm the free balance and request cost.")
        self.remaining = float(remaining)
        self.reset = quota.get("resets_at")
        if daily > 1 or prepaid > 0:
            raise QuotaStop("Use a free OpenAlex key with no prepaid balance.")
        if price > remaining:
            raise QuotaStop("OpenAlex daily free budget reached. Resume after the UTC reset.")

    def alex(self, endpoint="works", params=None, kind="singleton", stop=None, failure=lambda: None):
        params = params or {}
        stop = stop or Event()
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        if not self.key and kind != "singleton":
            raise QuotaStop("Set a free OpenAlex API key in .env to use list queries and synchronization.")
        with self.openalex_lock:
            if self.key:
                self.budget(kind, headers, stop, failure)
            path = endpoint
            for _ in range(3):
                response = self.request("https://api.openalex.org/" + path, params, headers, stop, failure)
                if response.status_code == 404:
                    return None
                if response.is_redirect:
                    from urllib.parse import urlsplit
                    target = urlsplit(response.headers.get("Location", ""))
                    target_path = target.path.strip("/")
                    if target.netloc not in {"", "api.openalex.org"} or not target_path.startswith("works/"):
                        raise ProviderError("Unexpected redirect from OpenAlex.")
                    path = target_path
                    continue
                if "x-ratelimit-remaining-usd" in response.headers:
                    try:
                        self.remaining = float(response.headers["x-ratelimit-remaining-usd"])
                    except ValueError:
                        pass
                return response.json()
            raise ProviderError("Too many OpenAlex redirects.")

    def crossref(self, endpoint, params=None):
        params = dict(params or {})
        if self.mailto:
            params["mailto"] = self.mailto
        with self.crossref_lock:
            time.sleep(max(0, 1 - (time.monotonic() - self.last_crossref)))
            response = self.request("https://api.crossref.org/" + endpoint, params, {}, Event(), lambda: None)
            self.last_crossref = time.monotonic()
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ProviderError("Unexpected response from Crossref.")
        return response.json().get("message")

    def by_doi(self, doi):
        doi_path = quote(doi, safe="/")
        work = self.alex(f"works/https://doi.org/{doi_path}")
        record = openalex_record(work) if work else None
        if work and not record:
            raise ValueError("The provider classified this publication as an excluded type.")
        if record and (record.get("publisher") or not record.get("doi")) and (
            record["type"] == "Paper" or record.get("isbn")
        ):
            return record
        try:
            extra = self.crossref(f"works/{doi_path}")
        except ProviderError:
            if record:
                return record
            raise
        supplemental = crossref_record(extra) if extra else None
        if not record:
            if extra and not supplemental:
                raise ValueError("The provider classified this publication as an excluded type.")
            return supplemental
        if supplemental:
            for field in ("publisher", "edition", "isbn", "issn", "journal"):
                record[field] = record.get(field) or supplemental.get(field)
            if supplemental.get("versions"):
                record["versions"] = list(record.get("versions") or []) + supplemental["versions"]
        return record

    def by_isbn(self, isbn):
        works = self.alex("works", {"filter": f"ids.isbn:{isbn},type:book", "per_page": 10, "select": SELECT},
                          kind="list") if self.key else None
        candidates = [openalex_record(work) for work in (works or {}).get("results", [])]
        candidates = [record for record in candidates if record and isbn in (record.get("isbn") or [])]
        if len(candidates) == 1:
            return candidates[0]
        if not candidates:
            result = self.crossref("works", {"query.bibliographic": isbn, "rows": 20})
            for work in (result or {}).get("items", []):
                if work.get("type") in BOOK_TYPES and isbn in [normalize_isbn(x) for x in work.get("ISBN", [])]:
                    if record := crossref_record(work):
                        candidates.append(record)
        if len(candidates) > 1:
            raise ValueError("Multiple editions or records match this ISBN. Import the desired DOI or OpenAlex ID.")
        return candidates[0] if candidates else None
