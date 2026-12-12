"""Resumable, bounded OpenAlex cursor and citation-refresh jobs."""
from datetime import date, timedelta
from threading import Event, RLock, Thread
from uuid import uuid4

from .metadata import FINANCE, HEALTH, MATH, QUANT, openalex_record
from .providers import SELECT, ProviderError, QuotaStop, Stopped
from .store import now

SCOPES = {
    "finance": ("Finance and accounting topics", "primary_topic.subfield.id:1402|2003|2001", {FINANCE, QUANT}),
    "math": ("Mathematics", "primary_topic.field.id:26", {MATH, QUANT}),
    "econometrics": ("Econometrics", "primary_topic.subfield.id:2002", {MATH, FINANCE, QUANT}),
    "market": ("Trading and portfolio topics", "primary_topic.id:T11413|T11326|T10270|T11995", {QUANT}),
    "medicine": ("Medicine and health", "primary_topic.field.id:27|29|30|35|36", {HEALTH}),
}


def date_scopes(categories, start, end, lower_limits):
    for first_year in range(start, end + 1):
        for month in range(1, 13, 3):
            first = date(first_year, month, 1)
            if first > date.today():
                continue
            next_quarter = date(first_year + 1, 1, 1) if month == 10 else date(first_year, month + 3, 1)
            last = min(next_quarter - timedelta(days=1), date.today())
            for name, (_, _, covered) in SCOPES.items():
                selected = covered.intersection(categories)
                if not selected:
                    continue
                minimum = min(lower_limits.get(category, first) for category in selected)
                if minimum <= last:
                    yield {"name": name, "start": max(first, minimum).isoformat(), "end": last.isoformat()}


class Sync:
    def __init__(self, store, provider):
        self.store = store
        self.provider = provider
        self.lock = RLock()
        self.stop = Event()
        self.thread = None
        for job in self.store.jobs():
            if job["status"] in {"running", "pausing"}:
                job.update(status="paused", message="Application restarted. Resume from the saved checkpoint.")
                self.store.save_job(job)

    def history(self):
        return {"jobs": self.store.jobs(), "remaining": self.provider.remaining,
                "resets_at": self.provider.reset, "key_configured": bool(self.provider.key)}

    def create(self, mode, categories, start, end):
        with self.lock:
            self.ensure_idle()
            if not self.provider.key:
                raise ValueError("Set OPENALEX_API_KEY in .env and restart to start synchronization.")
            lower_limits = {}
            if mode == "incremental":
                history = self.store.jobs()
                for category in categories:
                    # Revisit at least four months to catch late indexing in recent publication dates.
                    recent = date.today() - timedelta(days=120)
                    prior = [
                        date.fromisoformat(max(scope["end"] for scope in job["scopes"]))
                        for job in history
                        if job["completed_at"] and category in job["categories"] and job["scopes"]
                    ]
                    lower_limits[category] = min(recent, max(prior) - timedelta(days=30)) if prior else recent
            scopes = list(date_scopes(categories, start, end, lower_limits)) if mode != "refresh" else []
            timestamp = now()
            job = {
                "id": str(uuid4()), "mode": mode, "categories": categories, "start_year": start, "end_year": end,
                "scopes": scopes, "position": 0, "cursor": "*", "last_id": "",
                "status": "running", "created_at": timestamp, "updated_at": timestamp, "completed_at": None,
                "processed": 0, "inserted": 0, "updated": 0, "duplicates": 0, "failed": 0,
                "checkpoint": None, "scope": None, "message": None,
            }
            self.store.save_job(job)
            self.launch(job)
            return self.summary(job)

    @staticmethod
    def summary(job):
        return {key: value for key, value in job.items() if key not in {"scopes", "cursor", "last_id"}} | {
            "scope_count": len(job["scopes"])
        }

    def ensure_idle(self):
        if self.thread and self.thread.is_alive():
            raise ValueError("A synchronization job is running.")

    def launch(self, job):
        self.stop.clear()
        self.thread = Thread(target=self.run, args=(job,), name="research-sync", daemon=True)
        self.thread.start()

    def resume(self, identifier):
        with self.lock:
            self.ensure_idle()
            job = self.get(identifier)
            if job["status"] not in {"paused", "quota", "failed"}:
                raise ValueError("Only paused or interrupted jobs can be resumed.")
            job.update(status="running", message=None, updated_at=now())
            self.store.save_job(job)
            self.launch(job)
            return self.summary(job)

    def get(self, identifier):
        for job in self.store.jobs():
            if job["id"] == identifier:
                return job
        raise KeyError(identifier)

    def pause(self, identifier):
        with self.lock:
            job = self.get(identifier)
            if job["status"] != "running":
                raise ValueError("The job is already paused or finished.")
            self.stop.set()
            return self.summary(job)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join()

    def saved(self, job):
        job["updated_at"] = now()
        self.store.save_job(job)

    def run(self, job):
        def failure():
            job["failed"] += 1
            self.saved(job)

        try:
            if job["mode"] == "refresh":
                self.refresh(job, failure)
            else:
                self.discover(job, failure)
            job.update(status="completed", completed_at=now(), message=None)
        except Stopped as error:
            job.update(status="paused", message=str(error))
        except QuotaStop as error:
            job.update(status="quota", message=str(error))
        except ProviderError as error:
            job.update(status="failed", message=str(error))
        except Exception:
            import logging
            logging.exception("Synchronization failed")
            job.update(status="failed", message="Could not save or process this page. The last checkpoint is available.")
        finally:
            self.saved(job)

    def apply(self, job, works, allowed, refresh=False):
        candidates = [record for work in works if (record := openalex_record(work))]
        lookup = self.store.lookup_records({
            f"{field}:{record[field]}"
            for record in candidates if refresh or not record["category"]
            for field in ("doi", "openalex_id") if record.get(field)
        })
        records = []
        for record in candidates:
            match = lookup.get(f"doi:{record['doi']}") or lookup.get(f"openalex_id:{record['openalex_id']}")
            if match:
                existing = match[0]
                if not record.get("category") or refresh:
                    record["category"] = existing["category"]
                if refresh:
                    record["id"] = existing["id"]
            if (refresh and match) or record["category"] in allowed:
                records.append(record)
        _, counts = self.store.upsert(records)
        job["processed"] += len(works)
        for field, value in counts.items():
            job[field] += value

    def discover(self, job, failure):
        while job["position"] < len(job["scopes"]):
            if self.stop.is_set():
                raise Stopped("Paused by user.")
            scope = job["scopes"][job["position"]]
            name, selector, covered = SCOPES[scope["name"]]
            job["scope"] = f'{name} · {scope["start"]} to {scope["end"]}'
            self.saved(job)
            filters = ",".join([selector, "type:article|review|preprint|book",
                                "from_publication_date:" + scope["start"], "to_publication_date:" + scope["end"]])
            data = self.provider.alex("works", {"filter": filters, "select": SELECT, "per_page": 100,
                                                "cursor": job["cursor"], "sort": "publication_date:asc"},
                                      "list", self.stop, failure)
            if not data:
                raise ProviderError("OpenAlex returned no page data.")
            items = data.get("results") or []
            self.apply(job, items, covered.intersection(job["categories"]))
            cursor = (data.get("meta") or {}).get("next_cursor")
            if not items or not cursor or cursor == job["cursor"]:
                job.update(position=job["position"] + 1, cursor="*")
            else:
                job["cursor"] = cursor
            job["checkpoint"] = now()
            self.saved(job)

    def refresh(self, job, failure):
        job["scope"] = "Citation refresh for locally indexed publications"
        while not self.stop.is_set():
            batch = self.store.refresh_keys(job["categories"], job["start_year"], job["end_year"], job["last_id"])
            if not batch:
                return
            for field, values in [
                ("ids.openalex", [identifier for _, identifier, _ in batch if identifier]),
                ("doi", [f"https://doi.org/{doi}" for _, identifier, doi in batch if doi and not identifier]),
            ]:
                if not values:
                    continue
                data = self.provider.alex("works", {"filter": f'{field}:{"|".join(values)}', "select": SELECT,
                                                    "per_page": 100}, "list", self.stop, failure)
                if not data:
                    raise ProviderError("OpenAlex returned no refresh data.")
                self.apply(job, data.get("results") or [], set(), refresh=True)
            job.update(last_id=batch[-1][0], checkpoint=now())
            self.saved(job)
        raise Stopped("Paused by user.")
