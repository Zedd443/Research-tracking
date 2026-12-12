import csv
from datetime import date
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.metadata import (
    FINANCE, HEALTH, MATH, QUANT, classify, normalize_doi, normalize_isbn, openalex_record,
)
from backend.store import Store


def make_work(identifier="W701", title="Portfolio Optimization", **overrides):
    return {
        "id": "https://openalex.org/" + identifier, "doi": "https://doi.org/10.7777/" + identifier.lower(),
        "title": title, "type": "article", "publication_year": 2023, "publication_date": "2023-01-04",
        "publication_date_precision": "day",
        "primary_topic": {"display_name": "Risk and Portfolio Optimization", "subfield": {"id": "1803"}},
        "topics": [{"display_name": "Financial Markets"}],
        "primary_location": {"landing_page_url": "https://example.org/work", "source": {"type": "journal", "display_name": "Test Journal"}},
        "authorships": [{"author": {"display_name": "Test Author"}}],
        "abstract_inverted_index": {"forecasts": [1], "return": [0, 2]}, "cited_by_count": 25,
        "citation_normalized_percentile": {"value": .90}, "fwci": 2.5, "open_access": {"is_oa": False},
        **overrides,
    }


@pytest.fixture
def store(tmp_path):
    with_store = Store(tmp_path)
    yield with_store
    with_store.close()


@pytest.mark.parametrize(("source", "normalized"), [
    (" https://doi.org/10.1234/TeST%2F2023 ", "10.1234/test/2023"),
    ("DOI:10.1234/Hi", "10.1234/hi"),
    ("https://dx.doi.org/10.1234/hi", "10.1234/hi"),
    ("https://example.org/10.1234/hi", None), ("10.1234", None),
])
def test_normalize_doi(source, normalized):
    assert normalize_doi(source) == normalized


@pytest.mark.parametrize(("kind", "expected"), [
    ("article", "Paper"), ("review", "Paper"), ("preprint", "Paper"), ("book", "Book"),
    ("book-chapter", None), ("editorial", None), ("letter", None),
    ("conference-abstract", None), ("patent", None), ("other", None),
])
def test_type_mapping(kind, expected):
    record = openalex_record(make_work(type=kind))
    assert (record["type"] if record else None) == expected
    if record:
        assert record["source_type"] == kind


def test_primary_topic_precedence_and_overlap(store):
    assert classify({"field": {"id": "26"}, "display_name": "Stochastic equations"}, title="Mathematical methods for asset pricing") == MATH
    assert classify({"field": {"id": "27"}, "display_name": "Radiology"}, title="Machine learning diagnostics") == HEALTH
    assert classify({"subfield": {"id": "2003"}, "display_name": "Corporate Finance"}, title="Corporate capital structure") == FINANCE
    primary = openalex_record(make_work())
    assert primary["category"] == QUANT
    assert "Financial Markets" in primary["topics"]
    ids, counts = store.upsert([primary, primary | {"category": FINANCE}])
    assert ids[0] == ids[1]
    assert counts == {"inserted": 1, "updated": 1, "duplicates": 1}
    assert store.search({}, 1, 25)["total"] == 1
    assert store.detail(ids[0])["abstract"] == "return forecasts return"


def test_strong_doi_openalex_and_conservative_fallback(store):
    record = openalex_record(make_work())
    initial = store.add_manual({
        "title": record["title"], "authors": record["authors"], "publication_year": 2023,
        "category": FINANCE, "type": "Paper", "source_provider": "Manual",
    })
    assert store.upsert([record])[0] == [initial]
    assert store.upsert([record | {"openalex_id": None}])[0] == [initial]
    assert store.upsert([record | {"doi": None}])[0] == [initial]
    preprint = record | {"doi": "10.7777/preprint", "openalex_id": "W999", "source_type": "preprint"}
    assert store.upsert([preprint])[0] != [initial]
    assert store.detail(initial)["openalex_id"] == record["openalex_id"]
    assert store.detail(initial)["doi"] == record["doi"]


def test_book_editions_remain_distinct(store):
    isbn = normalize_isbn("0-306-40615-2")
    assert isbn == "9780306406157"
    assert normalize_isbn("9780306406158") is None
    key = {"title": "Academic book", "authors": ["A. Author"], "publication_year": 2023, "category": MATH,
           "type": "Book", "source_provider": "Manual"}
    first, second = store.upsert([key | {"edition": "1", "isbn": [isbn]},
                                  key | {"edition": "2", "isbn": [isbn]}])[0]
    assert first != second
    assert store.upsert([key | {"edition": "2", "isbn": [isbn]}])[0] == [second]


def test_late_identifiers_reconcile_without_losing_tracking(tmp_path):
    store = Store(tmp_path)
    complete = openalex_record(make_work())
    sibling = complete | {"title": "Older title", "doi": None}
    manual = {"title": complete["title"], "doi": complete["doi"], "type": "Paper",
              "category": FINANCE, "source_provider": "Manual"}
    preferred = store.add_manual(manual)
    older = store.upsert([sibling])[0][0]
    store.patch_tracking([preferred], {"reading": "Reading", "category_override": FINANCE})
    store.patch_tracking([older], {"reading": "Read", "download_source": "External Source", "bookmarked": True})
    assert store.upsert([complete])[0] == [preferred]
    assert store.search({}, 1, 25)["total"] == 1
    assert store.detail(older)["id"] == preferred
    assert store.detail(preferred)["category"] == FINANCE
    assert store.detail(preferred)["reading"] == "Read"
    assert store.detail(preferred)["download_source"] == "External Source"
    assert store.detail(preferred)["bookmarked"] is True
    store.close()
    with_restart = Store(tmp_path)
    assert with_restart.search({}, 1, 25)["total"] == 1
    assert with_restart.detail(older)["reading"] == "Read"
    with_restart.close()


def test_repeated_manual_titles_reopen_existing_record(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        publication = {"method": "manual", "value": "Portfolio Risk, Compared", "category": QUANT,
                       "year": 2022, "type": "Paper"}
        initial = client.post("/api/import", json=publication)
        repeated = client.post("/api/import", json=publication | {"value": "portfolio risk compared"})
        assert initial.status_code == repeated.status_code == 200
        assert initial.json() == repeated.json()
        assert client.get("/api/publications").json()["total"] == 1


def test_search_filters_sort_pagination_and_impact(store):
    template = openalex_record(make_work())
    records = [template | {"doi": f"10.7777/{index}", "openalex_id": f"W{index + 1}",
                           "title": f"Applied Methods {index}", "citations": index} for index in range(70)]
    records.append(template | {"doi": "10.7777/none", "openalex_id": "W9001", "percentile": None,
                               "publication_date": None, "title": "Missing normalized metrics"})
    ids = store.upsert(records)[0]
    store.patch_tracking([ids[-2]], {"downloaded": True, "download_source": "External Source", "reading": "Read"})
    params = {"q": "return journal test", "category": QUANT, "from_year": "2022",
              "to_year": "2023", "access": "false", "type": "Paper", "min_citations": "0",
              "max_citations": "69", "impact": "Very High", "sort": "citations", "journal": "test"}
    result = store.search(params, 2, 25)
    assert result["total"] == 70 and len(result["items"]) == 25
    assert result["items"][0]["citations"] == 44
    params |= {"reading": "Read", "downloaded": "true", "download_source": "External Source"}
    assert store.search(params, 1, 25)["items"][0]["id"] == ids[-2]
    unknown = store.detail(ids[-1])
    assert unknown["impact"] == "N/A" and unknown["citations_per_year"] is None
    yesterday = date.today().replace(day=1)
    recently = store.upsert([template | {"id": None, "doi": "10.7777/new", "openalex_id": "W9002",
                                         "publication_date": yesterday.isoformat(), "title": "Recent"}])[0][0]
    assert store.detail(recently)["citations_per_year"] == 25


def test_tracking_persists_on_restart_refresh_and_backup(tmp_path):
    app = create_app(tmp_path / "primary")
    with TestClient(app) as client:
        publication = app.state.store.upsert([openalex_record(make_work())])[0][0]
        path = "/api/publications/" + publication
        response = client.patch(path + "/tracking", json={
            "download_source": "External Source", "reading": "Read", "bookmarked": True,
            "first_download": "2024-06-02", "latest_download": "2024-06-18",
            "started_reading": "2024-06-03", "completed_reading": "2024-06-06", "category_override": FINANCE,
        })
        assert response.status_code == 200
        client.patch("/api/settings", json={"start_year": 2018})
        journal = client.post("/api/import", json={"method": "manual", "value": "Local title", "type": "Paper", "category": FINANCE})
        assert journal.status_code == 200
        assert client.get("/api/export/parquet").content.startswith(b"PAR1")
    with TestClient(app) as client:
        app.state.store.upsert([openalex_record(make_work(cited_by_count=95, citation_normalized_percentile=None))])
        saved = client.get(path).json()
        assert saved["reading"] == "Read"
        assert saved["download_source"] == "External Source" and saved["latest_download"] == "2024-06-18"
        assert saved["completed_reading"] == "2024-06-06" and saved["bookmarked"]
        assert saved["citations"] == 95 and saved["impact"] == "N/A" and saved["category"] == FINANCE
        backup = client.get("/api/backup")
    with TestClient(create_app(tmp_path / "restored")) as restored:
        result = restored.post("/api/restore", files={"file": ("backup.json", backup.content, "application/json")})
        assert result.status_code == 200 and result.json()["restored"] == 2
        assert restored.get(path).json()["first_download"] == "2024-06-02"
        assert restored.get("/api/settings").json()["start_year"] == 2018
        assert restored.get("/api/overview").json()["total"] == 2


def test_csv_import_merge_and_export(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        path = "/api/import/csv"
        params = {"category": FINANCE, "type": "Paper"}
        first = b"DOI,title,year,Download Status,Reading Status,download_source,completed_reading\n10.7777/csv,One title,2022,Downloaded,Read,External Source,2023-04-09\n"
        second = b"doi,title,publication_year,downloaded,reading\n10.7777/CSV,One title,2022,false,Unread\n10.7777/csv,,,,\nbad,Invalid,,,\n"
        assert client.post(path, params=params, files={"file": ("history.csv", first)}).json()["accepted"] == 1
        imported = client.post(path, params=params, files={"file": ("history.csv", second)}).json()
        assert imported["accepted"] == 2 and imported["errors"][0]["row"] == 4
        exported = client.get("/api/export/csv", params={"scope": "library"})
        [row] = list(csv.DictReader(StringIO(exported.text)))
        assert row["doi"] == "10.7777/csv" and row["reading"] == "Read" and row["completed_reading"] == "2023-04-09"
        assert row["downloaded"] == "True" and row["download_source"] == "External Source"


def test_direct_api_routes_and_errors(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        for route in ("/api/overview", "/api/sync", "/api/settings", "/api/publications"):
            assert client.get(route).status_code == 200
        assert client.get("/api/publications/absent").status_code == 404
        assert client.get("/api/missing").status_code == 404
        assert client.get("/api/publications", params={"size": 999}).status_code == 400
        assert client.get("/api/publications", params={"min_citations": "x"}).status_code == 400
