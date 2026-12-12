from datetime import date
import threading

import httpx
import pytest

from backend.metadata import QUANT
from backend.providers import Providers, QuotaStop, retry_after
from backend.store import Store
from backend.sync import Sync, date_scopes
from test_catalog import make_work


def quota(remaining=1, prepaid=0, daily=1):
    return {"rate_limit": {"daily_budget_usd": daily, "daily_remaining_usd": remaining,
            "prepaid_balance_usd": prepaid, "resets_at": "2027-01-01T00:00:00Z",
            "endpoint_costs_usd": {"list": 0.0001, "singleton": 0, "search": 0.001}}}


@pytest.mark.parametrize("payload", [quota(0), quota(prepaid=0.5), quota(daily=5), {"unknown": True}])
def test_free_quota_rejects_before_request(payload):
    requested = []
    def handler(request):
        requested.append(request.url.path)
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json=payload)
    provider = Providers("test-key", transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(QuotaStop):
            provider.alex(kind="list")
        assert requested == ["/rate-limit"]
    finally:
        provider.close()


def test_quota_and_retry_after():
    assert retry_after("7.5") == 7.5
    assert retry_after("garbage") == 0
    seen = []
    class NoSleep:
        def is_set(self):
            return False
        def wait(self, seconds):
            seen.append(seconds)
            return False
    paths = []
    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/rate-limit":
            return httpx.Response(200, json=quota())
        if paths.count("/works") == 1:
            return httpx.Response(429, headers={"Retry-After": "6"}, json={"reason": "requests_per_second"})
        return httpx.Response(200, headers={"X-RateLimit-Remaining-USD": "0.9999"}, json={"results": []})
    provider = Providers("test-key", transport=httpx.MockTransport(handler))
    try:
        failed = []
        result = provider.alex(kind="list", stop=NoSleep(), failure=lambda: failed.append(True))
        assert result == {"results": []} and seen == [6]
        assert failed == [True] and provider.remaining == 0.9999
    finally:
        provider.close()


def test_dated_scopes_roll_into_future_and_avoid_paid_filters():
    current_year = date.today().year
    scopes = list(date_scopes([QUANT], current_year, current_year, {}))
    assert scopes and all(scope["end"] <= date.today().isoformat() for scope in scopes)
    assert all("medicine" not in scope["name"] for scope in scopes)
    assert not list(date_scopes([QUANT], current_year + 1, current_year + 1, {}))


def test_pause_resume_checkpoint_sync_and_refresh(tmp_path):
    reached = threading.Event()
    wait = threading.Event()
    paths = []
    stopped_once = False
    refreshed = False
    def handler(req):
        nonlocal stopped_once, refreshed
        if req.url.path == "/rate-limit":
            return httpx.Response(200, json=quota())
        filters = req.url.params["filter"]
        assert "from_updated_date" not in filters and "from_created_date" not in filters
        cursor = req.url.params.get("cursor")
        paths.append(cursor)
        if "ids.openalex:" in filters:
            refreshed = True
            return httpx.Response(200, json={"results": [make_work(cited_by_count=99)]})
        if cursor == "two" and not stopped_once:
            stopped_once = True
            reached.set()
            wait.wait(5)
            return httpx.Response(503)
        if len(paths) == 1:
            return httpx.Response(200, json={"results": [make_work()], "meta": {"next_cursor": "two"}})
        return httpx.Response(200, json={"results": [], "meta": {"next_cursor": None}})

    store = Store(tmp_path)
    provider = Providers("test-key", transport=httpx.MockTransport(handler))
    manager = Sync(store, provider)
    year = date.today().year
    job = manager.create("historical", [QUANT], year, year)
    assert reached.wait(5)
    manager.pause(job["id"])
    wait.set()
    manager.thread.join(5)
    record = manager.get(job["id"])
    assert record["status"] == "paused" and record["cursor"] == "two"
    assert record["processed"] == 1 and record["checkpoint"]
    publication = store.find("openalex_id:W701")
    store.upsert([{"id": publication, "title": "Portfolio Optimization", "category": QUANT,
                   "type": "Paper", "publication_year": year, "source_provider": "OpenAlex"}])
    store.patch_tracking([publication], {"reading": "Reading"})
    manager.close()
    store.close()

    reopened = Store(tmp_path)
    manager = Sync(reopened, provider)
    manager.resume(job["id"])
    manager.thread.join(5)
    assert manager.get(job["id"])["status"] == "completed"
    assert paths[:3] == ["*", "two", "two"]
    refresh = manager.create("refresh", [QUANT], year, year)
    manager.thread.join(5)
    assert manager.get(refresh["id"])["status"] == "completed" and refreshed
    assert reopened.detail(publication)["citations"] == 99 and reopened.detail(publication)["reading"] == "Reading"
    assert reopened.search({}, 1, 25)["total"] == 1
    manager.close()
    provider.close()
    reopened.close()
