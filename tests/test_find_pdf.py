import json

import pytest
import requests

import find_pdf as fp

PDF = b"%PDF-1.7 paper"


def yes(pdf):
    return True


def web(pages):
    """A stand-in for fetch() that serves fixed pages and records what was asked for."""
    def get(url, params=None):
        get.calls.append(url)
        return fp.Page(url, pages[url]) if url in pages else None
    get.calls = []
    return get


def test_direct_pdf_link():
    assert fp.find_pdf("T", ["https://a/x"], yes, web({"https://a/x": PDF})) == PDF


@pytest.mark.parametrize("tag", [
    '<meta name="citation_pdf_url" content="/x.pdf?a=1&amp;b=2">',
    '<meta content="/x.pdf?a=1&amp;b=2" name="citation_pdf_url"/>'])
def test_landing_page_pdf_address(tag):
    get = web({"https://a/x": tag.encode(), "https://a/x.pdf?a=1&b=2": PDF})
    assert fp.find_pdf("T", ["https://a/x"], yes, get) == PDF


def test_rejected_pdf_is_skipped_for_the_next_link():
    get = web({"https://a/1": b"%PDF wrong", "https://a/2": PDF})
    assert fp.find_pdf("T", ["https://a/1", "https://a/2"], lambda p: p == PDF, get) == PDF


def openalex(title, author):
    return json.dumps({"results": [{
        "title": title,
        "authorships": [{"author": {"display_name": author}}],
        "locations": [{"pdf_url": None}, {"pdf_url": "https://oa/x.pdf"}]}]}).encode()


@pytest.mark.parametrize("title,author,found", [
    ("Framing the Canon: A Long Subtitle", "Pascale Feldkamp", True),
    ("Framing the Canon", "Pascale Feldkamp Moreira", True),
    ("Framing the Canonical", "Pascale Feldkamp", False),
    ("Framing the Canon", "Someone Else", False),
    ("Another Paper", "Pascale Feldkamp", False)])
def test_openalex_needs_title_and_author(title, author, found):
    get = web({fp.OPENALEX: openalex(title, author), "https://oa/x.pdf": PDF})
    assert (fp.find_pdf("Framing the Canon", [], yes, get) == PDF) is found


@pytest.mark.parametrize("body", [b"not json", b"{}", b"[]", b'{"results": [{}]}'])
def test_unexpected_openalex_answer_is_not_an_error(body):
    assert fp.find_pdf("T", [], yes, web({fp.OPENALEX: body})) is None


def test_scopus_is_not_contacted():
    get = web({})
    fp.find_pdf("T", ["http://www.scopus.com/x"], yes, get)
    assert not any("scopus" in u for u in get.calls)


class Stream:
    """The parts of a streaming requests response that fetch() relies on."""
    url = "https://a/final"

    def __init__(self, chunks, ok=True):
        self.chunks, self.ok = chunks, ok

    def __enter__(self): return self
    def __exit__(self, *exc): pass
    def iter_content(self, size): return iter(self.chunks)


def serve(monkeypatch, response):
    monkeypatch.setattr(fp.requests, "get", lambda *a, **k: response)


def test_fetch_returns_final_url_and_whole_body(monkeypatch):
    serve(monkeypatch, Stream([b"ab", b"cd"]))
    assert fp.fetch("https://a") == fp.Page("https://a/final", b"abcd")


def test_fetch_gives_up_on_oversized_downloads(monkeypatch):
    monkeypatch.setattr(fp, "MAX_BYTES", 10)
    serve(monkeypatch, Stream([b"123456"] * 2))
    assert fp.fetch("https://a") is None


def test_fetch_gives_up_on_endless_downloads(monkeypatch):
    def forever():
        while True:
            yield b""
    monkeypatch.setattr(fp, "MAX_SECONDS", 0)
    serve(monkeypatch, Stream(forever()))
    assert fp.fetch("https://a") is None


def test_fetch_returns_none_on_error_status(monkeypatch):
    serve(monkeypatch, Stream([b"no"], ok=False))
    assert fp.fetch("https://a") is None


@pytest.mark.parametrize("error", [requests.ConnectionError("down"), ValueError("bad address")])
def test_fetch_returns_none_when_the_request_fails(monkeypatch, error):
    def fail(*a, **k): raise error
    monkeypatch.setattr(fp.requests, "get", fail)
    assert fp.fetch("https://a") is None
