"""Find an openly available PDF of one publication."""

import difflib
import html
import json
import re
import time
from typing import NamedTuple
from urllib.parse import urljoin, urlparse

import requests

OPENALEX = "https://api.openalex.org/works"
AUTHOR = re.compile("Feldkamp|Moreira")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; pdf-finder/0.1)"}
MAX_BYTES = 50 * 1024 * 1024
MAX_SECONDS = 30


class Page(NamedTuple):
    url: str  # after redirects
    body: bytes


def fetch(url, params=None):
    """Download a page or file, or None if it fails, is too large or takes too long."""
    deadline = time.monotonic() + MAX_SECONDS
    try:
        with requests.get(url, params=params, headers=HEADERS, timeout=15, stream=True) as r:
            if not r.ok:
                return None
            body = bytearray()
            for chunk in r.iter_content(64 * 1024):
                body += chunk
                if len(body) > MAX_BYTES or time.monotonic() > deadline:
                    return None
            return Page(r.url, bytes(body))
    except (requests.RequestException, ValueError):  # ValueError: malformed address
        return None


def is_pdf(body):
    return b"%PDF" in body[:1024]


def pdf_addresses(page):
    """PDF links that a publisher's landing page declares for search engines."""
    addresses = []
    for tag in re.findall(r"<meta\b[^>]*>", page.body.decode("utf8", "replace"), flags=re.I):
        content = re.search(r"""content=(["'])(.*?)\1""", tag, flags=re.I | re.S)
        if "citation_pdf_url" in tag and content:
            addresses.append(urljoin(page.url, html.unescape(content[2])))
    return addresses


def same_title(ours, found):
    """Whether two titles match, allowing for a subtitle that ORCID leaves out."""
    a, b = (" ".join(re.findall(r"\w+", t.lower())) for t in (ours, found))
    if not a or not b:
        return False
    return a == b or b.startswith(a + " ") or difflib.SequenceMatcher(None, a, b).ratio() > 0.92


def openalex_addresses(title, get):
    """PDF links from OpenAlex for works with this title by the site's owner."""
    page = get(OPENALEX, {"search": title, "per-page": 5})
    try:
        works = json.loads(page.body)["results"] if page else []
        return [
            location["pdf_url"]
            for work in works
            if same_title(title, work["title"] or "")
            and any(AUTHOR.search(a["author"]["display_name"]) for a in work["authorships"])
            for location in work["locations"]
            if location.get("pdf_url")
        ]
    except (ValueError, KeyError, TypeError):  # not the format we know
        return []


def candidates(title, urls, get):
    """Downloaded files that may be the paper, most trustworthy source first."""
    for url in urls:
        # Scopus only has abstracts, behind a login.
        if not url.lower().startswith("http") or "scopus.com" in urlparse(url).netloc:
            continue
        page = get(url)
        if page is None:
            continue
        if is_pdf(page.body):
            yield page.body
            continue
        for address in pdf_addresses(page):
            if (file := get(address)) and is_pdf(file.body):
                yield file.body
    for address in openalex_addresses(title, get):
        if (file := get(address)) and is_pdf(file.body):
            yield file.body


def find_pdf(title, urls, accept, get=fetch):
    """The first PDF that `accept` recognises as this publication, or None."""
    return next((pdf for pdf in candidates(title, urls, get) if accept(pdf)), None)
