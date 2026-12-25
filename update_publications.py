import requests
import re
from collections import defaultdict

ORCID = "0000-0002-2434-4268"
HTML_FILE = "publications.html"

API = f"https://pub.orcid.org/v3.0/{ORCID}/works"

HEADERS = {
    "Accept": "application/vnd.orcid+json"
}


class UpdateError(Exception):
    """The publications page cannot be updated."""


# --- safe navigation helpers ---

def get(d, *keys, default=None):
    """Traverse nested dicts safely."""
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
        if d is None:
            return default
    return d


def safe_year(summary):
    y = get(summary, "publication-date", "year", "value")
    return str(y) if y else ""

def safe_title(summary):
    return get(summary, "title", "title", "value") or ""

def normalize_doi(doi):
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)\s*", "", doi.strip(), flags=re.I)

def resolve_url(summary):
    ext_ids = get(summary, "external-ids", "external-id", default=[])

    doi = None

    if isinstance(ext_ids, list):
        for ext in ext_ids:
            if (ext.get("external-id-type") or "").lower() == "doi":
                doi = ext.get("external-id-value")
                if doi:
                    # return immediately: DOI is absolute priority
                    return f"https://doi.org/{normalize_doi(doi)}"

    # fallback 1: ORCID/PURE canonical URL
    url = get(summary, "url", "value")
    if url:
        return url.strip()

    # fallback 2: nothing else reliable
    return ""


def safe_type(summary):
    return (summary.get("type") or "").replace("-", " ").title()

def safe_journal_title(summary):
    return get(summary, "journal-title", "value") or ""


# --- checking ---

def missing_fields(pub):
    """Names of the required fields that are absent or malformed."""
    checks = {
        "title": pub["title"].strip(),
        "year": re.fullmatch(r"[0-9]{4}", pub["year"]),
        "url": re.match(r"https?://\S", pub["url"], flags=re.I),
        "type": pub["type"].strip(),
        "journal title": pub["journal_title"].strip(),
    }
    return [name for name, ok in checks.items() if not ok]


def pick_version(summaries):
    """ORCID can hold several versions of one work: prefer the first complete one."""
    versions = [
        {
            "title": safe_title(s),
            "year": safe_year(s),
            "url": resolve_url(s),
            "type": safe_type(s),
            "journal_title": safe_journal_title(s),
        }
        for s in summaries
    ]
    return next((v for v in versions if not missing_fields(v)), versions[0])


def split_valid(pubs):
    """Separate publishable records from incomplete ones."""
    valid, incomplete = [], []
    for pub in pubs:
        missing = missing_fields(pub)
        if missing:
            incomplete.append({"title": pub["title"], "url": pub["url"], "missing": missing})
        else:
            valid.append(pub)
    return valid, incomplete


# --- fetching ---

def fetch_publications():
    try:
        r = requests.get(API, headers=HEADERS, timeout=30)
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        raise UpdateError(f"Could not read publications from ORCID: {e}") from e

    groups = [g["work-summary"] for g in data.get("group", []) if g.get("work-summary")]
    if not groups:
        raise UpdateError("ORCID returned no publications.")
    return [pick_version(summaries) for summaries in groups]


# --- rendering ---

def build_html(publications):
    years = defaultdict(list)

    for pub in publications:
        years[pub["year"]].append(pub)


    html = []

    for year in sorted(years.keys(), reverse=True):

        html.append(f"""
<div id="content_breaker">
    <h3>{year}</h3>
</div>
""")

        for pub in years[year]:
            title = pub["title"]

            # add emoji
            if pub["type"].lower() == "conference paper":
                use_emoji = "📄 "
            elif pub["type"].lower() == "conference output":
                use_emoji = "📄 "
                pub["type"] = "Conference Paper"
            elif pub["type"].lower() == "journal article":
                use_emoji = "🗞️ "
            elif pub["type"].lower() == "book chapter":
                use_emoji = "📖 "
                if pub["journal_title"].lower() == "anthology of computers and the humanities" or pub["journal_title"].lower() == "ceur workshop proceedings":
                    pub["type"] = "Conference Paper"
                    use_emoji = "📄 "
            elif pub["type"].lower() == "book":
                use_emoji = "📚 "
            else:
                use_emoji = "📝 "

            if pub["url"]:
                title_html = f'<a href="{pub["url"]}">"{title}"</a>'
                link = f'<a href="{pub["url"]}">{pub["type"]}</a>'
            else:
                title_html = title
                link = pub["type"]
            if pub["journal_title"]:
                link += f', <em>{pub["journal_title"]}</em>'

            html.append(f"""
<div class="row">
    <div class="col-md-10 mx-auto">
        <h6> {use_emoji}{title_html}</h6>
        <p class="description opacity-8" style="margin-left: 30px;">
        {year}. {link}
        </p>
    </div>
</div>
""")

    return "\n".join(html)


# --- file update ---

def update_page(new_html):
    with open(HTML_FILE, encoding="utf8") as f:
        page = f.read()

    updated = re.sub(
        r"<!-- START PUBLICATIONS -->.*<!-- END PUBLICATIONS -->",
        f"<!-- START PUBLICATIONS -->\n{new_html}\n<!-- END PUBLICATIONS -->",
        page,
        flags=re.S,
    )

    with open(HTML_FILE, "w", encoding="utf8") as f:
        f.write(updated)


def main():
    pubs = fetch_publications()

    if not pubs:
        print("No publications found.")
        return

    html = build_html(pubs)
    update_page(html)

    print(f"Updated {len(pubs)} publications.")

if __name__ == "__main__":
    main()