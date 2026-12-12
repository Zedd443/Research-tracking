"""Benchmark the app's actual search path on generated data in a temporary catalog."""
import argparse
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.store import Store

SCENARIOS = {
    "latest": {},
    "title / abstract": {"q": "portfolio optimization"},
    "rare topic": {"q": "term99104"},
    "category + year + impact": {"category": "Finance", "from_year": "2024", "impact": "High"},
    "multiple terms + sort": {"q": "risk credit volatility", "sort": "citations"},
    "deep pagination": {"sort": "citations"},
}


def catalog(store, count):
    store.db.execute("""
        INSERT INTO publications (
            id, title, category, type, publication_year, publication_date, source_provider,
            first_collected, last_updated, citations, percentile, search_text
        )
        SELECT 'bench-' || lpad(CAST(i AS VARCHAR), 9, '0'),
            'Benchmark publication ' || i,
            (['Finance','Mathematics & Statistics','Quantitative Finance & Trading','Medicine & Health'])[1+(i%4)],
            CASE WHEN i%15=0 THEN 'Book' ELSE 'Paper' END, 2022+(i%5), DATE '2022-01-01'+CAST(i%1700 AS INTEGER),
            'Manual','2026-01-01','2026-01-01',hash(i)%1500,CASE WHEN i%5=0 THEN NULL ELSE (i%1003)/1003.0 END,
            'benchmark by ' || substr(md5(CAST(i%29000 AS VARCHAR)), 1, 10) ||
            CASE WHEN i%9=0 THEN ' portfolio optimization market research' ELSE ' credit health methods' END ||
            CASE WHEN i%13=0 THEN ' risk credit volatility' ELSE ' evaluation of empirical results' END ||
            ' term' || CAST(i%100000 AS VARCHAR) ||
            repeat(' performance, comparison, factors, sample variation, analysis using measured outcome. ', 9) ||
            md5(CAST(i AS VARCHAR))
        FROM range(?) t(i)
    """, [count])
    store.db.execute("CHECKPOINT")


def run(count, repeats):
    with TemporaryDirectory(prefix="research-benchmark-") as path:
        store = Store(path)
        try:
            catalog(store, count)
            print(f"{count:,} rows, disk {Path(path, 'catalog.duckdb').stat().st_size / 2**20:.1f} MiB")
            for label, query in SCENARIOS.items():
                page = max(1, count // 50) if label == "deep pagination" else 1
                durations = []
                for _ in range(repeats):
                    start = perf_counter()
                    store.search(query, page, 25)
                    durations.append((perf_counter() - start) * 1000)
                print(f"  {label:26} median {statistics.median(durations):7.1f} ms  max {max(durations):7.1f} ms")
        finally:
            store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[100_000, 1_000_000, 3_000_000])
    parser.add_argument("--repeats", type=int, default=5)
    config = parser.parse_args()
    for size in config.rows:
        run(size, config.repeats)
