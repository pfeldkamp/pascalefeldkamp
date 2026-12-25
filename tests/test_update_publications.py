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
    "https://dx.doi.org/10.1/x", "doi:10.1/x", "DOI: 10.1/x"])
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
