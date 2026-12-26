import argparse
import hashlib
import html
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone

import requests

ORCID = "0000-0002-2434-4268"
HTML_FILE = "publications.html"
LAST_CHECKED_FILE = "last_checked.txt"
THUMBNAILS_DIR = "thumbnails"
MAX_NAME = 120  # letters in an image's file name, without year and ending
DANISH = str.maketrans({"æ": "ae", "ø": "oe", "å": "aa"})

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
    """The bare DOI, whatever prefix it was stored with, or "" if there is none."""
    match = re.search(r"10\.[\d.]+/\S+", doi)
    return match[0] if match else ""

def resolve_url(summary):
    ext_ids = get(summary, "external-ids", "external-id", default=[])

    if isinstance(ext_ids, list):
        for ext in ext_ids:
            if (ext.get("external-id-type") or "").lower() == "doi":
                doi = normalize_doi(ext.get("external-id-value") or "")
                if doi:
                    # return immediately: DOI is absolute priority
                    return f"https://doi.org/{doi}"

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
    chosen = next((v for v in versions if not missing_fields(v)), versions[0])
    # Every version's links, because only some of them may lead to a PDF.
    links = [chosen["url"]]
    for summary, version in zip(summaries, versions):
        links += [version["url"], (get(summary, "url", "value") or "").strip()]
    return chosen | {"urls": [url for url in dict.fromkeys(links) if url]}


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


# --- thumbnails ---

def thumbnail_name(pub):
    """The file name a publication's image must have, e.g. 2025-happily-ever-after.png."""
    title = html.unescape(pub["title"])
    text = re.sub("['’]", "", title).lower().translate(DANISH)
    letters = unicodedata.normalize("NFKD", re.sub(r"[\W_]+", "-", text))
    letters = "".join(c for c in letters if not unicodedata.combining(c))
    slug = re.sub(r"-+", "-", letters.encode("ascii", "ignore").decode()).strip("-")
    # A name that leaves something out gets a code, so that no other title can share it.
    if len(slug) > MAX_NAME or not letters.isascii() or not slug:
        code = hashlib.sha256(title.encode()).hexdigest()[:8]
        room = MAX_NAME - len(code) - 1
        if len(slug) > room:
            slug = slug[:room + 1].rpartition("-")[0] or slug[:room]
        slug = f"{slug}-{code}".strip("-")
    return f"{pub['year']}-{slug}.png"


def find_thumbnail(pub, folder=THUMBNAILS_DIR):
    """The publication's image file in the folder, ignoring case, or None."""
    try:
        files = os.listdir(folder)
    except FileNotFoundError:
        return None
    wanted = thumbnail_name(pub)
    return next((name for name in sorted(files) if name.lower() == wanted), None)


# --- rendering ---

def escape_text(value):
    """Escape for HTML once, even if ORCID already holds escaped text."""
    return html.escape(html.unescape(value))


def thumbnail_html(pub, emoji):
    name = find_thumbnail(pub)
    if name is None:
        return f'<div class="thumb thumb-default" aria-hidden="true">{emoji.strip()}</div>'
    return (f'<button type="button" class="thumb" aria-expanded="false" '
            f'aria-label="Enlarge figure from {escape_text(pub["title"])}">'
            f'<img src="{THUMBNAILS_DIR}/{html.escape(name)}" alt="" loading="lazy"></button>')


def build_html(publications):
    years = defaultdict(list)

    for pub in publications:
        years[pub["year"]].append(pub)


    parts = []

    for year in sorted(years.keys(), reverse=True):

        parts.append(f"""
<div id="content_breaker">
    <h3>{year}</h3>
</div>
""")

        for pub in years[year]:
            title = escape_text(pub["title"])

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

            url = html.escape(pub["url"])
            title_html = f'<a href="{url}">"{title}"</a>'
            link = f'<a href="{url}">{escape_text(pub["type"])}</a>'
            link += f', <em>{escape_text(pub["journal_title"])}</em>'

            parts.append(f"""
<div class="row">
    <div class="col-md-10 mx-auto pub">
        {thumbnail_html(pub, use_emoji)}
        <div class="pub-text">
        <h6> {use_emoji}{title_html}</h6>
        <p class="description opacity-8" style="margin-left: 30px;">
        {year}. {link}
        </p>
        </div>
    </div>
</div>
""")

    return "\n".join(parts)


# --- file update ---

def update_page(new_html, path=HTML_FILE):
    with open(path, encoding="utf8") as f:
        page = f.read()

    block = f"<!-- START PUBLICATIONS -->\n{new_html}\n<!-- END PUBLICATIONS -->"
    # A function replacement keeps backslashes in titles literal.
    updated, count = re.subn(
        r"<!-- START PUBLICATIONS -->.*<!-- END PUBLICATIONS -->",
        lambda _: block,
        page,
        flags=re.S,
    )
    if not count:
        raise UpdateError(f"The publication markers are missing from {path}.")

    with open(path, "w", encoding="utf8") as f:
        f.write(updated)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Update the publications page from ORCID.")
    parser.add_argument("--problems-file", default="problems.json")
    args = parser.parse_args(argv)

    problems = {"error": None, "incomplete": []}
    try:
        valid, problems["incomplete"] = split_valid(fetch_publications())
        if not valid:
            raise UpdateError("ORCID returned no valid publications.")
        update_page(build_html(valid))
        with open(LAST_CHECKED_FILE, "w", encoding="utf8") as f:
            f.write(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
        print(f"Updated {len(valid)} publications, left out {len(problems['incomplete'])}.")
    except UpdateError as e:
        problems["error"] = str(e)
        print(f"Error: {e}", file=sys.stderr)

    with open(args.problems_file, "w", encoding="utf8") as f:
        json.dump(problems, f, ensure_ascii=False, indent=2)
    return 1 if problems["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
