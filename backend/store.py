"""Local catalog and durable personal tracking."""
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from threading import RLock
import json
import sqlite3
from uuid import uuid4

import duckdb

from .metadata import CATEGORIES, fingerprint, identity_keys, normalize_doi, normalize_text

DEFAULT_PORTAL = "https://ut.mapmyaccess.com/"
SOURCES = ("Not Downloaded", "Open Access", "University Access", "Publisher Website", "External Source", "Other")
READING = ("Unread", "Reading", "Read")
FIELDS = {
    "id": "VARCHAR PRIMARY KEY", "openalex_id": "VARCHAR UNIQUE", "doi": "VARCHAR UNIQUE",
    "isbn": "VARCHAR[]", "edition": "VARCHAR", "title": "VARCHAR NOT NULL", "authors": "VARCHAR[]",
    "abstract": "VARCHAR", "publication_date": "DATE", "publication_year": "INTEGER",
    "category": "VARCHAR NOT NULL", "topics": "VARCHAR[]", "cohort": "VARCHAR",
    "type": "VARCHAR NOT NULL", "source_type": "VARCHAR", "raw_type": "VARCHAR",
    "journal": "VARCHAR", "publisher": "VARCHAR", "issn": "VARCHAR[]", "language": "VARCHAR",
    "citations": "BIGINT", "references": "BIGINT", "fwci": "DOUBLE", "percentile": "DOUBLE",
    "is_oa": "BOOLEAN", "oa_status": "VARCHAR", "license": "VARCHAR", "official_url": "VARCHAR",
    "oa_pdf_url": "VARCHAR", "source_provider": "VARCHAR NOT NULL", "versions": "JSON",
    "first_collected": "VARCHAR NOT NULL", "last_updated": "VARCHAR NOT NULL",
    "search_text": "VARCHAR NOT NULL",
}
TRACK = {
    "publication_id": "TEXT PRIMARY KEY", "downloaded": "BOOLEAN NOT NULL",
    "download_source": "TEXT NOT NULL", "first_download": "TEXT", "latest_download": "TEXT",
    "reading": "TEXT NOT NULL", "started_reading": "TEXT", "completed_reading": "TEXT",
    "bookmarked": "BOOLEAN NOT NULL", "category_override": "TEXT", "activity_at": "TEXT",
}
DEFAULT_TRACK = {"downloaded": False, "download_source": SOURCES[0], "reading": READING[0], "bookmarked": False}
VELOCITY = "p.citations / greatest(date_diff('day', p.publication_date, current_date) / 365.2425, 1)"
VELOCITY = f"CASE WHEN p.publication_date IS NOT NULL THEN {VELOCITY} END"
IMPACT = """CASE WHEN p.percentile IS NULL THEN 'N/A' WHEN p.percentile >= .99 THEN 'Exceptional'
 WHEN p.percentile >= .90 THEN 'Very High' WHEN p.percentile >= .75 THEN 'High'
 WHEN p.percentile >= .50 THEN 'Moderate' ELSE 'Low' END"""
FROM = "FROM publications p LEFT JOIN tracking t ON t.publication_id=p.id"
TRACK_COLUMNS = """coalesce(t.category_override,p.category) AS category,
 coalesce(t.downloaded,false) AS downloaded, coalesce(t.download_source,'Not Downloaded') AS download_source,
 coalesce(t.reading,'Unread') AS reading, coalesce(t.bookmarked,false) AS bookmarked,
 t.first_download,t.latest_download,t.started_reading,t.completed_reading,t.activity_at,t.category_override"""
LIST = f"""p.id,p.title,p.authors,p.type,p.publication_year,p.publication_date,p.journal,p.publisher,
 p.citations,p.fwci,p.percentile,p.is_oa,p.oa_status,p.doi,p.source_provider,p.cohort,
 {TRACK_COLUMNS}, {VELOCITY} AS citations_per_year, {IMPACT} AS impact"""
EXPORT_COLUMNS = ("id", "title", "authors", "doi", "publication_year", "type", "category",
                  "journal", "publisher", "citations", "citations_per_year", "percentile", "fwci",
                  "impact", "is_oa", "downloaded", "download_source", "first_download", "latest_download",
                  "reading", "started_reading", "completed_reading", "bookmarked", "category_override")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def table_fields(fields):
    return ", ".join(f'"{key}" {value}' for key, value in fields.items())


def rows(cursor):
    keys = [column[0] for column in cursor.description]
    return [dict(zip(keys, row)) for row in cursor.fetchall()]


def bulk(connection, sql_start, entries, sql_end=""):
    if entries:
        marks = "(" + ",".join(["?"] * len(entries[0])) + ")"
        connection.execute(sql_start + ",".join([marks] * len(entries)) + sql_end,
                           [value for entry in entries for value in entry])


def refresh_record(current, incoming):
    merged = dict(current or {})
    authoritative = incoming.get("source_provider") == "OpenAlex"
    for key, value in incoming.items():
        if key in {"id", "first_collected", "last_updated", "search_text"}:
            continue
        if authoritative and key in {"citations", "fwci", "percentile", "cohort", "is_oa", "oa_status", "oa_pdf_url"}:
            if key in incoming:
                merged[key] = value
        elif value is not None and (authoritative or merged.get(key) is None):
            merged[key] = value
    if authoritative or not merged.get("source_provider"):
        merged["source_provider"] = incoming.get("source_provider", "Manual")
    if current and current.get("source_provider") == "Manual" and incoming.get("source_provider") == "Crossref":
        merged["source_provider"] = "Crossref"
    if merged.get("type") == "Book":
        merged["isbn"] = sorted(set((current or {}).get("isbn") or []) | set(incoming.get("isbn") or [])) or None
    first = (current or {}).get("first_collected") or incoming.get("first_collected") or now()
    merged.update(id=(current or {}).get("id") or incoming.get("id") or str(uuid4()),
                  first_collected=first, last_updated=now())
    pieces = [merged.get(key) or "" for key in ("title", "abstract", "doi", "journal", "publisher")]
    pieces.extend((merged.get("authors") or []) + (merged.get("topics") or []))
    merged["search_text"] = "\n".join(pieces).casefold()
    return merged


def compatible(old, new):
    if old["type"] != new["type"]:
        return False
    if old.get("doi") and new.get("doi") and old["doi"] != new["doi"]:
        return False
    if old.get("openalex_id") and new.get("openalex_id") and old["openalex_id"] != new["openalex_id"]:
        return False
    if old.get("source_type") and new.get("source_type") and (
        (old["source_type"] == "preprint") != (new["source_type"] == "preprint")
    ):
        return False
    if new["type"] == "Book":
        for field in ("edition", "publication_year"):
            if old.get(field) and new.get(field) and old[field] != new[field]:
                return False
        if old.get("isbn") and new.get("isbn") and not set(old["isbn"]).intersection(new["isbn"]):
            return False
    return True


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.db = duckdb.connect(str(self.directory / "catalog.duckdb"), config={"memory_limit": "2GB", "threads": "4"})
        self.user = sqlite3.connect(self.directory / "personal.sqlite3", check_same_thread=False)
        self.user.row_factory = sqlite3.Row
        self.user.execute("PRAGMA journal_mode=WAL")
        self.db.execute(f"CREATE TABLE IF NOT EXISTS publications ({table_fields(FIELDS)})")
        self.db.execute("""CREATE TABLE IF NOT EXISTS identity
                        (key VARCHAR, id VARCHAR, PRIMARY KEY (key,id))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS publication_redirects
                        (previous_id VARCHAR PRIMARY KEY, canonical_id VARCHAR NOT NULL)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS identity_key_index ON identity(key)")
        self.db.execute("CREATE INDEX IF NOT EXISTS catalog_year_index ON publications(publication_year)")
        self.user.executescript(f"""
            CREATE TABLE IF NOT EXISTS tracking ({table_fields(TRACK)});
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS manual (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tracked_identity (id TEXT PRIMARY KEY, data TEXT NOT NULL);
        """)
        self.db.execute(f"CREATE TEMP TABLE tracking ({table_fields(TRACK)})")
        self.reconcile_redirects()
        stored_manual = [json.loads(row[0]) for row in self.user.execute("SELECT data FROM manual")]
        for start in range(0, len(stored_manual), 100):
            self.upsert(stored_manual[start:start + 100])
        self.rebuild_tracking()

    def close(self):
        with self.lock:
            self.user.close()
            self.db.close()

    def rebuild_tracking(self):
        self.db.execute("DELETE FROM tracking")
        cursor = self.user.execute(f"SELECT {','.join(TRACK)} FROM tracking")
        while batch := cursor.fetchmany(200):
            bulk(self.db, "INSERT INTO tracking VALUES ", batch)

    @contextmanager
    def catalog_transaction(self):
        self.db.execute("BEGIN")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def upsert(self, records):
        records = [record for record in records if record and record.get("category") in CATEGORIES]
        if not records:
            return [], {"inserted": 0, "updated": 0, "duplicates": 0}
        with self.lock:
            with self.catalog_transaction():
                identifiers, counts, redirects = self.write_records(records)
            if redirects:
                self.reconcile_redirects(redirects)
                identifiers = [self.canonical_id(identifier) for identifier in identifiers]
            return identifiers, counts

    def write_records(self, records):
        keys_by_record = [
            [*identity_keys(record), *([f"fp:{value}"] if (value := fingerprint(record)) else [])]
            for record in records
        ]
        keys = list(dict.fromkeys(key for group in keys_by_record for key in group))
        index = {}
        if keys:
            for key, identifier in self.db.execute(
                "SELECT key,id FROM identity WHERE key IN (SELECT unnest(?::VARCHAR[]))", [keys]
            ).fetchall():
                index.setdefault(key, set()).add(identifier)
        ids = list({identifier for matches in index.values() for identifier in matches} |
                   {record["id"] for record in records if record.get("id")})
        existing = {row["id"]: row for row in rows(self.db.execute(
            "SELECT * FROM publications WHERE id IN (SELECT unnest(?::VARCHAR[]))", [ids]
        ))} if ids else {}
        touched, output, aliases, redirects = {}, [], set(), {}
        counts = {"inserted": 0, "updated": 0, "duplicates": 0}
        for incoming, keys in zip(records, keys_by_record):
            current = existing.get(incoming.get("id"))
            for key in keys:
                if current:
                    break
                matches = [existing[identifier] for identifier in index.get(key, ())
                           if key.startswith(("doi:", "openalex_id:", "url:"))
                           or compatible(existing[identifier], incoming)]
                if len(matches) == 1:
                    current = matches[0]
            if current:
                # A record carrying both known identifiers can connect two partial entries.
                # Keep editions and versions distinct when either existing identity conflicts.
                targets = {identifier for key in keys if key.startswith(("doi:", "openalex_id:"))
                           for identifier in index.get(key, ())}
                for duplicate in targets - {current["id"]}:
                    other = existing[duplicate]
                    if compatible(current, other) and compatible(current, incoming) and compatible(other, incoming):
                        canonical = current["id"]
                        current = {**other, **{key: value for key, value in current.items() if value is not None}}
                        current["first_collected"] = min(current["first_collected"], other["first_collected"])
                        redirects[duplicate] = canonical
                        self.db.execute("INSERT OR REPLACE INTO publication_redirects VALUES (?,?)", [duplicate, canonical])
                        self.db.execute("UPDATE publication_redirects SET canonical_id=? WHERE canonical_id=?",
                                        [canonical, duplicate])
                        self.db.execute("INSERT INTO identity SELECT key,? FROM identity WHERE id=? ON CONFLICT DO NOTHING",
                                        [canonical, duplicate])
                        self.db.execute("DELETE FROM identity WHERE id=?", [duplicate])
                        self.db.execute("DELETE FROM publications WHERE id=?", [duplicate])
                        existing.pop(duplicate)
                        touched.pop(duplicate, None)
                        for indexed in index.values():
                            if duplicate in indexed:
                                indexed.remove(duplicate)
                                indexed.add(canonical)
                        aliases = {(key, canonical if identifier == duplicate else identifier) for key, identifier in aliases}
            next_record = refresh_record(current, incoming)
            identifier = next_record["id"]
            all_keys = set(keys) | set(identity_keys(next_record))
            for key in all_keys:
                if key.startswith(("doi:", "openalex_id:")) and index.get(key, set()) - {identifier}:
                    # Conflicting provider identifiers are retained on their original records.
                    # Do not let an inconsistent provider payload move an identity or a tracking row.
                    field = key.partition(":")[0]
                    next_record[field] = (current or {}).get(field)
                    continue
                index.setdefault(key, set()).add(identifier)
                aliases.add((key, identifier))
            existing[identifier] = touched[identifier] = next_record
            output.append(identifier)
            if current:
                counts["duplicates"] += 1
                counts["updated"] += 1
            else:
                counts["inserted"] += 1
        names = ",".join(f'"{key}"' for key in FIELDS)
        assignments = ",".join(f'"{key}"=excluded."{key}"' for key in FIELDS if key != "id")
        entries = [tuple(json.dumps(record[key]) if key == "versions" and isinstance(record.get(key), list)
                         else record.get(key) for key in FIELDS) for record in touched.values()]
        bulk(self.db, f"INSERT INTO publications ({names}) VALUES ", entries,
             " ON CONFLICT(id) DO UPDATE SET " + assignments)
        bulk(self.db, "INSERT INTO identity VALUES ", sorted(aliases), " ON CONFLICT DO NOTHING")
        return output, counts, redirects

    def canonical_id(self, identifier):
        target = self.db.execute(
            "SELECT canonical_id FROM publication_redirects WHERE previous_id=?", [identifier]
        ).fetchone()
        return target[0] if target else identifier

    def reconcile_redirects(self, redirects=None):
        if redirects is None:
            redirects = dict(self.db.execute("SELECT * FROM publication_redirects").fetchall())
        if not redirects:
            return
        with self.user:
            for prior in redirects:
                current = self.canonical_id(prior)
                removed = self.user.execute("SELECT * FROM tracking WHERE publication_id=?", [prior]).fetchone()
                self.user.execute("DELETE FROM manual WHERE id=?", [prior])
                self.user.execute("DELETE FROM tracked_identity WHERE id=?", [prior])
                if not removed:
                    continue
                old = dict(removed)
                existing = self.user.execute("SELECT * FROM tracking WHERE publication_id=?", [current]).fetchone()
                merged = dict(existing) if existing else dict(old)
                merged["publication_id"] = current
                merged["downloaded"] = bool(merged["downloaded"] or old["downloaded"])
                merged["bookmarked"] = bool(merged["bookmarked"] or old["bookmarked"])
                merged["category_override"] = merged["category_override"] or old["category_override"]
                merged["reading"] = max(merged["reading"], old["reading"], key=READING.index)
                if merged["download_source"] in (SOURCES[0], "Other") and old["download_source"] != SOURCES[0]:
                    merged["download_source"] = old["download_source"]
                for field in ("first_download", "latest_download", "started_reading", "completed_reading", "activity_at"):
                    dates = [value for value in (merged[field], old[field]) if value]
                    combine = max if field in {"latest_download", "activity_at"} else min
                    merged[field] = combine(dates) if dates else None
                marks = ",".join(["?"] * len(TRACK))
                self.user.execute(f"INSERT OR REPLACE INTO tracking VALUES ({marks})",
                                  tuple(merged[key] for key in TRACK))
                record = self.raw(current)
                self.user.execute("INSERT OR REPLACE INTO tracked_identity VALUES (?,?)",
                                  [current, json.dumps(record, default=str)])
                self.user.execute("DELETE FROM tracking WHERE publication_id=?", [prior])
        self.rebuild_tracking()

    def find(self, key):
        with self.lock:
            found = self.db.execute("SELECT id FROM identity WHERE key=? ORDER BY id LIMIT 2", [key]).fetchall()
            return found[0][0] if len(found) == 1 else None

    def lookup_records(self, keys):
        if not keys:
            return {}
        with self.lock:
            matched = self.db.execute(
                "SELECT key,id FROM identity WHERE key IN (SELECT unnest(?::VARCHAR[]))", [list(keys)]
            ).fetchall()
            if not matched:
                return {}
            originals = {row["id"]: row for row in rows(self.db.execute(
                "SELECT * EXCLUDE(search_text) FROM publications WHERE id IN (SELECT unnest(?::VARCHAR[]))",
                [list({identifier for _, identifier in matched})]
            ))}
            records = {}
            for key, identifier in matched:
                records.setdefault(key, []).append(originals[identifier])
            return records

    def find_url(self, url):
        with self.lock:
            found = self.db.execute("SELECT id FROM publications WHERE official_url=? LIMIT 2", [url]).fetchall()
            return found[0][0] if len(found) == 1 else None

    def find_title(self, record):
        with self.lock:
            complete = bool(record.get("publication_year") and record.get("authors"))
            candidates = rows(self.db.execute("""
                SELECT id,title,authors,edition,publication_year FROM publications
                WHERE trim(regexp_replace(lower(title), '[^\\p{L}\\p{N}]+', ' ', 'g'))=?
                AND type=? AND publication_year IS NOT DISTINCT FROM ?
                AND (? OR source_provider='Manual') LIMIT 200
            """, [normalize_text(record["title"]), record["type"],
                  record.get("publication_year"), complete]))
            names = [normalize_text(author) for author in record.get("authors") or []]
            candidates = [row for row in candidates if [normalize_text(author) for author in row["authors"] or []] == names]
            if record.get("edition"):
                candidates = [row for row in candidates if normalize_text(row["edition"]) == normalize_text(record["edition"])]
            if len(candidates) > 1:
                raise ValueError("Several publications match this title. Include the year and authors or use an identifier.")
            return candidates[0]["id"] if candidates else None

    def add_manual(self, record):
        with self.lock:
            if record["type"] == "Paper" and not (
                record.get("id") or record.get("doi") or record.get("official_url") or record.get("openalex_id")
            ) and (existing := self.find_title(record)):
                return existing
            if record["type"] == "Book" and record.get("edition") and not (
                record.get("id") or record.get("doi") or record.get("isbn") or record.get("official_url")
            ) and (existing := self.find_title(record)):
                return existing
            ids, _ = self.upsert([record])
            identifier = ids[0]
            saved = self.raw(identifier)
            if saved.get("source_provider") == "Manual":
                with self.user:
                    self.user.execute("INSERT OR REPLACE INTO manual VALUES (?,?)",
                                      (identifier, json.dumps(saved, default=str)))
            return identifier

    def raw(self, identifier):
        with self.lock:
            identifier = self.canonical_id(identifier)
            data = rows(self.db.execute("SELECT * EXCLUDE(search_text) FROM publications WHERE id=?", [identifier]))
            return data[0] if data else None

    def detail(self, identifier):
        with self.lock:
            identifier = self.canonical_id(identifier)
            data = rows(self.db.execute(
                f"""SELECT p.* EXCLUDE(category,search_text), p.category AS source_category,
                {TRACK_COLUMNS}, {VELOCITY} AS citations_per_year, {IMPACT} AS impact {FROM} WHERE p.id=?""",
                [identifier]
            ))
            if not data:
                return None
            record = data[0]
            record["versions"] = json.loads(record["versions"]) if record["versions"] else []
            for version in record["versions"]:
                key = "doi:" + version["doi"] if version.get("doi") else "openalex_id:" + version["openalex_id"]
                version["id"] = self.find(key)
            return record

    def patch_tracking(self, ids, patch, merge=False):
        with self.lock:
            prepared, identities = [], []
            today = date.today().isoformat()
            for identifier in dict.fromkeys(self.canonical_id(key) for key in ids):
                record = self.raw(identifier)
                if record is None:
                    raise KeyError(identifier)
                old = self.user.execute("SELECT * FROM tracking WHERE publication_id=?", [identifier]).fetchone()
                person = {"publication_id": identifier, **DEFAULT_TRACK, **(dict(old) if old else {})}
                changes = dict(patch)
                if merge:
                    if person["downloaded"] and changes.get("downloaded") is False:
                        changes.pop("downloaded", None)
                        changes.pop("download_source", None)
                    if "reading" in changes and READING.index(changes["reading"]) < READING.index(person["reading"]):
                        changes.pop("reading")
                    if person.get("download_source") not in {SOURCES[0], "Other"}:
                        changes.pop("download_source", None)
                    for key in ("first_download", "started_reading", "completed_reading", "latest_download"):
                        if key in changes and person.get(key):
                            combine = max if key == "latest_download" else min
                            changes[key] = combine(changes[key], person[key])
                if changes.get("download_source") and "downloaded" not in changes:
                    changes["downloaded"] = changes["download_source"] != SOURCES[0]
                if changes.get("downloaded") is False:
                    changes["download_source"] = SOURCES[0]
                if changes.get("downloaded") is True:
                    if changes.get("download_source", person["download_source"]) == SOURCES[0]:
                        changes["download_source"] = "Other"
                    if not person.get("first_download"):
                        changes.setdefault("first_download", changes.get("latest_download") or today)
                    if not merge or not person.get("latest_download"):
                        changes.setdefault("latest_download", changes.get("first_download") or today)
                if changes.get("reading") in {"Reading", "Read"} and not person.get("started_reading"):
                    changes.setdefault("started_reading", changes.get("completed_reading") or today)
                if changes.get("reading") == "Read" and not person.get("completed_reading"):
                    changes.setdefault("completed_reading", today)
                person.update(changes, activity_at=now())
                prepared.append(tuple(person.get(key) for key in TRACK))
                identities.append((identifier, json.dumps(record, default=str)))
            marks = ",".join(["?"] * len(TRACK))
            with self.user:
                self.user.executemany(f"INSERT OR REPLACE INTO tracking VALUES ({marks})", prepared)
                self.user.executemany("INSERT OR REPLACE INTO tracked_identity VALUES (?,?)", identities)
            assignments = ",".join(f"{key}=excluded.{key}" for key in TRACK if key != "publication_id")
            bulk(self.db, "INSERT INTO tracking VALUES ", prepared,
                 " ON CONFLICT(publication_id) DO UPDATE SET " + assignments)
            return len(prepared)

    def filters(self, query):
        conditions, values = [], []

        def add(sql, value=None):
            conditions.append(sql)
            if value is not None:
                values.append(value)

        search = query.get("q", "").strip().casefold()[:500]
        if doi := normalize_doi(search):
            add("p.doi = ?", doi)
        elif search:
            for token in search.split()[:12]:
                add("contains(p.search_text, ?)", token)
        for param, expression in {
            "category": "coalesce(t.category_override,p.category)", "type": "p.type",
            "impact": IMPACT, "reading": "coalesce(t.reading,'Unread')",
            "download_source": "coalesce(t.download_source,'Not Downloaded')",
        }.items():
            if value := query.get(param):
                add(f"({expression}) = ?", value)
        for param, expression in {"journal": "p.journal", "publisher": "p.publisher"}.items():
            if value := query.get(param):
                add(f"contains(lower({expression}), lower(?))", value)
        for param, expression in {"from_year": "p.publication_year >= ?", "to_year": "p.publication_year <= ?",
                                  "min_citations": "p.citations >= ?", "max_citations": "p.citations <= ?"}.items():
            if query.get(param) not in (None, ""):
                add(expression, int(query[param]))
        for param, expression in {"access": "p.is_oa", "downloaded": "coalesce(t.downloaded,false)",
                                  "bookmarked": "coalesce(t.bookmarked,false)"}.items():
            value = query.get(param)
            if value in {"true", "false"}:
                add(f"{expression} = ?", value == "true")
            elif value == "unknown" and param == "access":
                add("p.is_oa IS NULL")
        if query.get("scope") == "library":
            add("(t.downloaded OR t.reading <> 'Unread' OR t.bookmarked OR t.first_download IS NOT NULL OR t.started_reading IS NOT NULL OR t.completed_reading IS NOT NULL)")
        if query.get("scope") == "bookmarks":
            add("t.bookmarked")
        return (" WHERE " + " AND ".join(conditions) if conditions else ""), values

    def order(self, query):
        name = {
            "date": "p.publication_date", "citations": "p.citations", "velocity": "citations_per_year",
            "percentile": "p.percentile", "fwci": "p.fwci", "title": "p.title", "year": "p.publication_year",
        }.get(query.get("sort"), "p.publication_date")
        direction = "ASC" if query.get("direction") == "asc" else "DESC"
        if name == "p.publication_date":
            return f" ORDER BY p.publication_year {direction} NULLS LAST,{name} {direction} NULLS LAST,p.id"
        return f" ORDER BY {name} {direction} NULLS LAST,p.id"

    def search(self, query, page, size):
        where, args = self.filters(query)
        with self.lock:
            total = self.db.execute(f"SELECT count(*) {FROM}{where}", args).fetchone()[0]
            page = min(page, max(1, (total + size - 1) // size))
            result = rows(self.db.execute(
                f"SELECT {LIST} {FROM}{where}{self.order(query)} LIMIT ? OFFSET ?", [*args, size, (page - 1) * size]
            ))
            return {"items": result, "total": total, "page": page, "size": size}

    def export_rows(self, query):
        where, args = self.filters(query)
        last = ""
        while True:
            conjunction = " AND " if where else " WHERE "
            with self.lock:
                batch = rows(self.db.execute(
                    f"SELECT {LIST} {FROM}{where}{conjunction}p.id > ? ORDER BY p.id LIMIT 1000", [*args, last]
                ))
            if not batch:
                break
            yield from batch
            last = batch[-1]["id"]

    def overview(self):
        with self.lock:
            stats = self.db.execute(f"""SELECT count(*),count_if(p.type='Paper'),count_if(p.type='Book'),
                count_if(t.downloaded),count_if(t.reading='Read'),count_if(coalesce(t.reading,'Unread')='Unread'),
                count_if(t.bookmarked) {FROM}""").fetchone()
            grouped = rows(self.db.execute(f"""SELECT coalesce(t.category_override,p.category) AS category,
                count(*) AS count {FROM} GROUP BY 1 ORDER BY 1"""))
            years = rows(self.db.execute("""SELECT publication_year AS year,count(*) AS count
                FROM publications GROUP BY 1 ORDER BY 1 DESC NULLS LAST"""))
            recent = rows(self.db.execute(f"""SELECT p.id,p.title,t.reading,t.completed_reading,t.started_reading
                {FROM} WHERE t.started_reading IS NOT NULL OR t.completed_reading IS NOT NULL
                ORDER BY greatest(t.completed_reading,t.started_reading) DESC,p.id LIMIT 8"""))
            return {**dict(zip(("total", "papers", "books", "downloaded", "read", "unread", "bookmarked"),
                               [number or 0 for number in stats])),
                    "categories": grouped, "years": years, "recent": recent}

    def settings(self):
        with self.lock:
            return {"start_year": 2022, "library_url": DEFAULT_PORTAL, "theme": "system",
                    **{row[0]: json.loads(row[1]) for row in self.user.execute("SELECT key,value FROM settings")}}

    def set_settings(self, changes):
        with self.lock, self.user:
            self.user.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)",
                                  [(key, json.dumps(value)) for key, value in changes.items()])

    def save_job(self, job):
        with self.lock, self.user:
            self.user.execute("INSERT OR REPLACE INTO jobs VALUES (?,?)", (job["id"], json.dumps(job)))

    def jobs(self):
        with self.lock:
            return [json.loads(row[0]) for row in self.user.execute("SELECT data FROM jobs ORDER BY rowid DESC")]

    def refresh_keys(self, categories, start, end, last):
        with self.lock:
            return self.db.execute(f"""SELECT p.id,p.openalex_id,p.doi {FROM}
                WHERE p.id>? AND coalesce(t.category_override,p.category) IN (SELECT unnest(?::VARCHAR[]))
                AND p.publication_year BETWEEN ? AND ? AND (p.openalex_id IS NOT NULL OR p.doi IS NOT NULL)
                ORDER BY p.id LIMIT 50""", [last, categories, start, end]).fetchall()

    def backup(self):
        with self.lock:
            tracking = [dict(row) for row in self.user.execute("SELECT * FROM tracking")]
            publications = {}
            for record in self.user.execute("SELECT id,data FROM tracked_identity UNION ALL SELECT id,data FROM manual"):
                publications[record[0]] = self.raw(record[0]) or json.loads(record[1])
            return {"version": 1, "settings": self.settings(), "tracking": tracking,
                    "publications": list(publications.values())}
