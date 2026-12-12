"""Publication mapping and conservative bibliographic identity rules."""
import hashlib
import re
import unicodedata
from datetime import date
from urllib.parse import unquote, urlsplit

CATEGORIES = ("Finance", "Mathematics & Statistics", "Quantitative Finance & Trading", "Medicine & Health")
FINANCE, MATH, QUANT, HEALTH = CATEGORIES
PAPER_TYPES = {"article", "journal-article", "research-article", "review", "review-article", "preprint"}
BOOK_TYPES = {"book", "monograph", "textbook"}
EXCLUDED = re.compile(r"\b(editorial|correction|erratum|corrigendum|letter|news|abstract|patent|proceedings|book.chapter|retraction)\b", re.I)
HEALTH_FIELDS = {"27", "29", "30", "35", "36"}
QUANT_SUBJECT = re.compile(
    r"portfolio (optim|selection|strateg|allocat)|algorithmic trad|quantitative trad|microstructure|"
    r"financial forecast|stock (market )?(prediction|forecast)|cryptocurrenc|bitcoin|"
    r"statistical arbitrage|trading strateg|high.frequency trad|financial machine learning|option pricing|"
    r"predicting stock|market making|order book|price discovery|financial volatility forecast", re.I
)
FINANCE_SUBJECT = re.compile(
    r"finance|financial|accounting|bank(ing|s)?\b|asset pricing|capital structure|investment|"
    r"monetary polic|credit risk|stock market|corporate governance|audit(ing)?\b|pension|fintech", re.I
)
HEALTH_SUBJECT = re.compile(r"clinical|health|patient|diagnos|nutrition|exerci[sz]e|pharmac|physiolog|dermatolog|medical|disease", re.I)
MATH_SUBJECT = re.compile(r"mathemat|stochastic|probability|statistic|optimization|time.series|econometric", re.I)


def normalize_doi(value):
    value = unquote(str(value or "").strip()).lower()
    value = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", value)
    return value if re.fullmatch(r"10\.\d{4,9}/[^\s]+", value) else None


def normalize_openalex(value):
    value = re.sub(r"^https?://(?:api\.)?openalex\.org/(?:works/)?", "", str(value or "").strip(), flags=re.I).upper()
    return value if re.fullmatch(r"W\d+", value) else None


def normalize_isbn(value):
    value = re.sub(r"^ISBN(?:-1[03])?:?\s*", "", str(value or "").strip(), flags=re.I)
    value = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"\d{9}[\dX]", value) and sum(
        (10 - index) * (10 if digit == "X" else int(digit)) for index, digit in enumerate(value)
    ) % 11 == 0:
        value = "978" + value[:9]
        value += str((-sum((1, 3)[index % 2] * int(digit) for index, digit in enumerate(value))) % 10)
    if re.fullmatch(r"97[89]\d{10}", value) and sum(
        (1, 3)[index % 2] * int(digit) for index, digit in enumerate(value)
    ) % 10 == 0:
        return value
    return None


def safe_url(value):
    try:
        url = urlsplit(str(value or "").strip())
        if url.scheme in {"https", "http"} and url.hostname and not url.username and not url.password:
            return url.geturl()
    except ValueError:
        pass
    return None


def normalize_text(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value or "").casefold()))


def fingerprint(record):
    authors = record.get("authors")
    year = record.get("publication_year")
    title = normalize_text(record.get("title"))
    if not (authors and year and title):
        return None
    kind = record.get("type")
    edition = normalize_text(record.get("edition"))
    if kind == "Book" and not edition:
        return None
    author_key = "|".join(normalize_text(author) for author in authors)
    material = f"{kind}|{title}|{year}|{author_key}|{edition}"
    return hashlib.sha256(material.encode()).hexdigest()


def identity_keys(record):
    strong = [f"{key}:{record[key]}" for key in ("doi", "openalex_id") if record.get(key)]
    if record.get("type") == "Book":
        strong.extend(f"isbn:{isbn}" for isbn in record.get("isbn") or [])
    # The explicit URL is an identity for manually supplied publisher links, never repository homepages.
    if record.get("source_provider") == "Manual" and record.get("official_url"):
        strong.append("url:" + record["official_url"])
    return strong


def topic_id(topic, group=None):
    value = (topic.get(group) or {}) if group else topic
    return str(value.get("id") or "").rsplit("/", 1)[-1]


def classify(primary=None, topics=(), title=""):
    primary = primary or (topics[0] if topics else {})
    field, subfield = topic_id(primary, "field"), topic_id(primary, "subfield")
    subject = primary.get("display_name") or ""
    if field in HEALTH_FIELDS or HEALTH_SUBJECT.search(subject):
        return HEALTH
    if QUANT_SUBJECT.search(subject):
        return QUANT
    if field == "26":
        return MATH
    if subfield == "2002" or MATH_SUBJECT.search(subject) and field in {"18", "20"}:
        return MATH
    if FINANCE_SUBJECT.search(subject) or subfield in {"1402", "2003"}:
        if QUANT_SUBJECT.search(title):
            return QUANT
        return FINANCE
    if QUANT_SUBJECT.search(title):
        return QUANT
    if HEALTH_SUBJECT.search(title) and field in {"", "11", "13", "17", "24", "28"}:
        return HEALTH
    if FINANCE_SUBJECT.search(title):
        return FINANCE
    if MATH_SUBJECT.search(title) and field in {"", "18", "20", "26"}:
        return MATH
    return None


def abstract_text(index):
    if not isinstance(index, dict):
        return None
    pairs = ((position, word) for word, positions in index.items() for position in positions)
    return " ".join(word for _, word in sorted(pairs)) or None


def openalex_record(work):
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    raw = str(location.get("raw_type") or "")
    original = work.get("type")
    title = work.get("title") or work.get("display_name")
    if not title or EXCLUDED.search(raw) or work.get("is_paratext"):
        return None
    if original in PAPER_TYPES:
        if original not in {"preprint", "review", "review-article"} and source.get("type") in {
            "conference", "book series", "ebook platform", "other"
        }:
            return None
        kind = "Paper"
    elif original in BOOK_TYPES:
        kind = "Book"
    else:
        return None
    topics = work.get("topics") or []
    primary = work.get("primary_topic")
    access = work.get("open_access") or {}
    oa_location = work.get("best_oa_location") or {}
    pdf = next((url for loc in [oa_location, location, *(work.get("locations") or [])]
                if loc.get("is_oa") and (url := safe_url(loc.get("pdf_url")))
                and (urlsplit(url).hostname or "") not in {"content.openalex.org", "api.openalex.org"}), None)
    author_names = [item.get("raw_author_name") or (item.get("author") or {}).get("display_name")
                    for item in work.get("authorships") or []]
    ids = work.get("ids") or {}
    isbn = ids.get("isbn") or []
    if isinstance(isbn, str):
        isbn = [isbn]
    related = []
    for parent in work.get("parent_works") or []:
        relation = str(parent.get("relationship") or parent.get("link_type") or "").rsplit("/", 1)[-1]
        if any(label in relation.lower() for label in ("version", "preprint")):
            identifier = normalize_openalex(parent.get("id"))
            if identifier:
                related.append({"openalex_id": identifier, "relation": relation})
    return {
        "openalex_id": normalize_openalex(work.get("id")), "doi": normalize_doi(work.get("doi")),
        "isbn": sorted({number for item in isbn if (number := normalize_isbn(item))}) or None,
        "title": title, "authors": [name for name in author_names if name] or None,
        "abstract": abstract_text(work.get("abstract_inverted_index")),
        "publication_date": work.get("publication_date") if work.get("publication_date_precision") in (None, "day") else None,
        "publication_year": work.get("publication_year"),
        "category": classify(primary, topics, title),
        "topics": list(dict.fromkeys(t["display_name"] for t in [primary or {}, *topics] if t.get("display_name"))) or None,
        "cohort": topic_id(primary or {}, "subfield") or None,
        "type": kind, "source_type": original, "raw_type": raw or None,
        "journal": source.get("display_name") if source.get("type") == "journal" else None,
        "publisher": source.get("host_organization_name"),
        "issn": source.get("issn") or None, "language": work.get("language"),
        "citations": work.get("cited_by_count"), "references": work.get("referenced_works_count"),
        "fwci": work.get("fwci"), "percentile": (work.get("citation_normalized_percentile") or {}).get("value"),
        "is_oa": access.get("is_oa"), "oa_status": access.get("oa_status"),
        "license": oa_location.get("license") or location.get("license"),
        "official_url": next((url for loc in [location, *(work.get("locations") or [])]
                              if (url := safe_url(loc.get("landing_page_url")))
                              and (loc.get("source") or {}).get("type") != "repository"), None),
        "oa_pdf_url": pdf,
        "source_provider": "OpenAlex", "versions": related or None,
    }


def crossref_record(work):
    original = work.get("type")
    if original in {"journal-article", "review-article"}:
        kind = "Paper"
    elif original == "posted-content" and work.get("subtype") == "preprint":
        kind = "Paper"
    elif original in BOOK_TYPES:
        kind = "Book"
    else:
        return None
    if not work.get("title") or EXCLUDED.search(str(work.get("subtype") or "")):
        return None
    title = work["title"][0]
    parts = (work.get("published") or work.get("issued") or {}).get("date-parts") or [[]]
    day = None
    if len(parts[0]) == 3:
        try:
            day = date(*parts[0]).isoformat()
        except (ValueError, TypeError):
            pass
    authors = [" ".join(filter(None, [name.get("given"), name.get("family")])) or name.get("name")
               for name in work.get("author") or []]
    relations = work.get("relation") or {}
    versions = [{"doi": doi, "relation": relation} for relation in ("is-preprint-of", "has-preprint", "is-version-of", "has-version")
                for item in relations.get(relation, []) if (doi := normalize_doi(item.get("id")))]
    if isinstance(work.get("edition-number"), int):
        edition = str(work["edition-number"])
    else:
        edition = work.get("edition-number")
    return {
        "doi": normalize_doi(work.get("DOI")), "title": title, "type": kind, "source_type": original,
        "category": classify(title=title), "authors": [author for author in authors if author] or None,
        "publication_year": next(iter(parts[0]), None), "publication_date": day,
        "isbn": sorted({isbn for raw in work.get("ISBN") or [] if (isbn := normalize_isbn(raw))}) or None,
        "edition": edition, "journal": next(iter(work.get("container-title") or []), None) if kind == "Paper" else None,
        "publisher": work.get("publisher"), "issn": work.get("ISSN") or None,
        "language": work.get("language"), "references": work.get("reference-count"),
        "official_url": safe_url((work.get("resource") or {}).get("primary", {}).get("URL") or work.get("URL")),
        "source_provider": "Crossref", "versions": versions or None,
    }
