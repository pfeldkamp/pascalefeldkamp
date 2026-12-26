import json
import re

import pytest
import requests
import update_publications as up


def work(title="A Title", year="2026", doi="10.1/x", type_="journal-article", journal="A Journal"):
    return {
        "title": {"title": {"value": title}} if title else None,
        "publication-date": {"year": {"value": year}} if year else None,
        "external-ids": {"external-id": [
            {"external-id-type": "doi", "external-id-value": doi}] if doi else []},
        "url": None,
        "type": type_,
        "journal-title": {"value": journal} if journal else None,
    }


def test_complete_record_has_no_missing_fields():
    assert up.missing_fields(up.pick_version([work()])) == []


def test_all_missing_fields_are_named_in_order():
    pub = up.pick_version([work(None, None, None, None, None)])
    assert up.missing_fields(pub) == ["title", "year", "url", "type", "journal title"]


@pytest.mark.parametrize("field,value,name", [
    ("year", "26", "year"), ("url", "ftp://x", "url"), ("title", "  ", "title")])
def test_malformed_values_count_as_missing(field, value, name):
    pub = up.pick_version([work()]) | {field: value}
    assert up.missing_fields(pub) == [name]


def test_other_type_is_valid():
    assert up.missing_fields(up.pick_version([work(type_="other")])) == []


def test_complete_version_wins_over_incomplete_first_version():
    assert up.pick_version([work(journal=None), work(journal="J")])["journal_title"] == "J"


def test_first_version_wins_when_both_are_complete():
    assert up.pick_version([work("First"), work("Second")])["title"] == "First"


def test_split_valid_keeps_url_of_untitled_record():
    pubs = [up.pick_version([work()]), up.pick_version([work(title=None)])]
    valid, incomplete = up.split_valid(pubs)
    assert len(valid) == 1
    assert incomplete == [{"title": "", "url": "https://doi.org/10.1/x", "missing": ["title"]}]


@pytest.mark.parametrize("raw", [
    "10.1/x", "https://doi.org/10.1/x", "http://dx.doi.org/10.1/x",
    "https://dx.doi.org/10.1/x", "doi:10.1/x", "DOI: 10.1/x",
    "doi.org/10.1/x", "https://www.doi.org/10.1/x", "DOI 10.1/x"])
def test_doi_formats(raw):
    assert up.normalize_doi(raw) == "10.1/x"


class Response:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data


def test_fetch_raises_when_orcid_returns_no_works(monkeypatch):
    monkeypatch.setattr(up.requests, "get", lambda *a, **k: Response({"group": []}))
    with pytest.raises(up.UpdateError, match="no publications"):
        up.fetch_publications()


def test_fetch_raises_when_orcid_is_unreachable(monkeypatch):
    def fail(*a, **k): raise requests.ConnectionError("down")
    monkeypatch.setattr(up.requests, "get", fail)
    with pytest.raises(up.UpdateError, match="ORCID"):
        up.fetch_publications()


PAGE = "top\n<!-- START PUBLICATIONS -->\nold\n<!-- END PUBLICATIONS -->\nbottom"


@pytest.mark.parametrize("raw", ["Mining & <Digital>", "Mining &amp; &lt;Digital&gt;"])
def test_text_is_escaped_once(raw):
    html = up.build_html([up.pick_version([work(title=raw, journal=raw)])])
    assert html.count("Mining &amp; &lt;Digital&gt;") == 2
    assert "&amp;amp;" not in html


def test_update_page_keeps_backslashes_and_surroundings(tmp_path):
    page = tmp_path / "p.html"
    page.write_text(PAGE, encoding="utf8")
    up.update_page(r"new \d \1", str(page))
    text = page.read_text(encoding="utf8")
    assert r"new \d \1" in text and "old" not in text
    assert text.startswith("top\n") and text.endswith("\nbottom")


def test_update_page_raises_without_markers(tmp_path):
    page = tmp_path / "p.html"
    page.write_text("no markers", encoding="utf8")
    with pytest.raises(up.UpdateError, match="markers"):
        up.update_page("new", str(page))
    assert page.read_text(encoding="utf8") == "no markers"


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "publications.html").write_text(PAGE, encoding="utf8")
    return tmp_path


def run_main(site, monkeypatch, pubs):
    monkeypatch.setattr(up, "fetch_publications", lambda: pubs)
    code = up.main(["--problems-file", "out.json"])
    return code, json.loads((site / "out.json").read_text(encoding="utf8"))


def test_main_publishes_valid_and_reports_incomplete(site, monkeypatch):
    pubs = [up.pick_version([work("Good")]), up.pick_version([work("Bad", journal=None)])]
    code, problems = run_main(site, monkeypatch, pubs)
    page = (site / "publications.html").read_text(encoding="utf8")
    assert code == 0 and "Good" in page and "Bad" not in page
    assert problems["error"] is None
    assert problems["incomplete"][0]["missing"] == ["journal title"]
    stamp = (site / "last_checked.txt").read_text(encoding="utf8").strip()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp)


def test_main_leaves_page_unchanged_when_nothing_is_valid(site, monkeypatch):
    code, problems = run_main(site, monkeypatch, [up.pick_version([work(journal=None)])])
    assert code == 1
    assert "no valid publications" in problems["error"]
    assert len(problems["incomplete"]) == 1
    assert (site / "publications.html").read_text(encoding="utf8") == PAGE
    assert not (site / "last_checked.txt").exists()


def test_url_query_is_not_corrupted():
    pub = up.pick_version([work()]) | {"url": "https://x.org/?a=1&copy=2"}
    assert 'href="https://x.org/?a=1&amp;copy=2"' in up.build_html([pub])


@pytest.mark.parametrize("raw", [" ", "not a doi"])
def test_unusable_doi_falls_back_to_record_url(raw):
    record = work(doi=raw) | {"url": {"value": "https://pure.au.dk/1"}}
    assert up.pick_version([record])["url"] == "https://pure.au.dk/1"


def test_urls_cover_all_versions_chosen_first():
    a = work(journal=None, doi="10.1/a") | {"url": {"value": "https://pure.au.dk/1"}}
    pub = up.pick_version([a, work(doi="10.1/b"), work(doi="10.1/b")])
    assert pub["urls"] == ["https://doi.org/10.1/b", "https://doi.org/10.1/a", "https://pure.au.dk/1"]


def pub(title, year="2025"):
    return up.pick_version([work(title, year)])


@pytest.mark.parametrize("title,name", [
    ("Happily Ever After", "2025-happily-ever-after.png"),
    ("Why Novels (Don't) Break Through", "2025-why-novels-dont-break-through.png"),
    ("The Goodreads’ ›Mediocre‹", "2025-the-goodreads-mediocre.png"),
    ("Mining &amp; Café", "2025-mining-cafe.png"),
    ("Newspapers, 1666–1849", "2025-newspapers-1666-1849.png"),
    ("Kærlighed og Rødgrød på Ærø", "2025-kaerlighed-og-roedgroed-paa-aeroe.png")])
def test_thumbnail_name(title, name):
    assert up.thumbnail_name(pub(title)) == name


def test_long_name_is_cut_between_words():
    name = up.thumbnail_name(pub("word " * 80))
    assert re.fullmatch(r"2025-word(-word)*-[0-9a-f]{8}\.png", name)
    assert len(name) <= len("2025-.png") + 120


def test_one_very_long_word_still_fits():
    assert len(up.thumbnail_name(pub("x" * 300))) == len("2025-.png") + 120


@pytest.mark.parametrize("first,second", [
    ("word " * 40 + "Part One", "word " * 40 + "Part Two"), ("文学", "音楽"), ("文学 2", "音楽 2")])
def test_different_titles_get_distinct_stable_names(first, second):
    names = [up.thumbnail_name(pub(first)), up.thumbnail_name(pub(second))]
    assert names[0] != names[1]
    assert names == [up.thumbnail_name(pub(first)), up.thumbnail_name(pub(second))]
    assert all(re.fullmatch(r"2025-[a-z0-9-]+\.png", name) for name in names)


def add_image(site, name):
    (site / "thumbnails").mkdir(exist_ok=True)
    (site / "thumbnails" / name).write_bytes(b"png")


def test_no_thumbnail_without_folder(site):
    assert up.find_thumbnail(pub("A Title")) is None


def test_uploaded_name_matches_ignoring_case(site):
    add_image(site, "2025-Happily-Ever-After.PNG")
    assert up.find_thumbnail(pub("Happily Ever After")) == "2025-Happily-Ever-After.PNG"
    assert up.find_thumbnail(pub("Happily")) is None


def test_entry_with_image(site):
    add_image(site, "2025-a-title.png")
    page = up.build_html([pub('A "Title"')])
    assert '<img src="thumbnails/2025-a-title.png" alt="" loading="lazy">' in page
    assert 'aria-label="Enlarge figure from A &quot;Title&quot;"' in page
    assert "thumb-default" not in page


def test_entry_without_image_shows_default(site):
    page = up.build_html([pub("A Title")])
    assert 'class="thumb thumb-default"' in page
    assert "<img" not in page and "<button" not in page
