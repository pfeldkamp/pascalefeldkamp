import json

import pytest

import thumbnails
import update_publications as up

NO_PDF = "no open PDF was found"


def pub(title, year="2025"):
    return {"title": title, "year": year, "urls": ["https://a/x"]}


class Maker:
    """Stands in for make_thumbnail: succeeds for the given titles, records what was tried."""

    def __init__(self, *succeeds, crashes=()):
        self.succeeds, self.crashes, self.tried = succeeds, crashes, []

    def __call__(self, pub, folder):
        self.tried.append(pub["title"])
        if pub["title"] in self.crashes:
            raise RuntimeError("broken")
        if pub["title"] not in self.succeeds:
            return NO_PDF
        (folder / up.thumbnail_name(pub)).write_bytes(b"made")


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "thumbnails"


def reported(folder):
    return json.loads((folder / "reported.json").read_text(encoding="utf8"))


def test_existing_image_is_never_touched(folder):
    folder.mkdir()
    image = folder / "2025-A-Title.PNG"
    image.write_bytes(b"the client's own")
    make = Maker("A Title")
    assert thumbnails.fill([pub("A Title")], folder, make) == {"new": [], "outstanding": 0}
    assert make.tried == [] and image.read_bytes() == b"the client's own"


def test_missing_image_is_made(folder):
    assert thumbnails.fill([pub("A")], folder, Maker("A")) == {"new": [], "outstanding": 0}
    assert (folder / "2025-a.png").read_bytes() == b"made"


def test_new_missing_figure_is_reported_once(folder):
    first = thumbnails.fill([pub("A")], folder, Maker())
    assert first == {"new": [{"title": "A", "file": "2025-a.png", "reason": NO_PDF}], "outstanding": 1}
    assert thumbnails.fill([pub("A")], folder, Maker()) == {"new": [], "outstanding": 1}
    assert reported(folder) == ["2025-a.png"]


def test_uploaded_image_clears_the_report_and_deleting_it_reports_again(folder):
    thumbnails.fill([pub("A")], folder, Maker())
    image = folder / "2025-a.png"
    image.write_bytes(b"uploaded")
    assert thumbnails.fill([pub("A")], folder, Maker())["outstanding"] == 0
    assert reported(folder) == []
    image.unlink()
    assert len(thumbnails.fill([pub("A")], folder, Maker())["new"]) == 1


def test_new_papers_are_tried_before_reported_ones(folder):
    thumbnails.fill([pub("Old")], folder, Maker())
    make = Maker()
    thumbnails.fill([pub("Old"), pub("New")], folder, make)
    assert make.tried == ["New", "Old"]


def test_time_limit(folder):
    thumbnails.fill([pub("Old")], folder, Maker())
    times = iter([0, 0, 301, 301, 301])
    make = Maker()
    result = thumbnails.fill([pub("Old"), pub("B"), pub("C")], folder, make, clock=lambda: next(times))
    assert make.tried == ["B"]
    assert [item["title"] for item in result["new"]] == ["B"] and result["outstanding"] == 3
    assert reported(folder) == ["2025-b.png", "2025-old.png"]


def test_one_crash_does_not_stop_the_others(folder):
    result = thumbnails.fill([pub("A"), pub("B")], folder, Maker("B", crashes=["A"]))
    assert (folder / "2025-b.png").exists()
    assert result["new"] == [{"title": "A", "file": "2025-a.png", "reason": "the PDF could not be read"}]


def test_same_title_and_year_is_tried_once(folder):
    make = Maker()
    result = thumbnails.fill([pub("A"), pub("A")], folder, make)
    assert make.tried == ["A"] and result["outstanding"] == len(result["new"]) == 1


@pytest.mark.parametrize("content", ["not json", '{"a": 1}', "[1, null]"])
def test_damaged_reported_file_counts_as_empty(folder, content):
    folder.mkdir()
    (folder / "reported.json").write_text(content, encoding="utf8")
    assert len(thumbnails.fill([pub("A")], folder, Maker())["new"]) == 1


# --- make_thumbnail ---

def paper(monkeypatch, pdf, figure):
    def find_pdf(title, urls, accept):
        assert (title, urls) == ("A", ["https://a/x"])
        return pdf if pdf and accept(pdf) else None
    monkeypatch.setattr(thumbnails, "find_pdf", find_pdf)
    monkeypatch.setattr(thumbnails, "is_paper", lambda pdf, title: pdf == b"right" and title == "A")
    monkeypatch.setattr(thumbnails, "extract_figure", lambda pdf: figure)


@pytest.mark.parametrize("pdf,figure,reason", [
    (b"right", b"png", None),
    (b"right", None, "no figure was found in the PDF"),
    (b"wrong", b"png", NO_PDF),
    (None, b"png", NO_PDF)])
def test_make_thumbnail(monkeypatch, tmp_path, pdf, figure, reason):
    paper(monkeypatch, pdf, figure)
    assert thumbnails.make_thumbnail(pub("A"), tmp_path) == reason
    assert [f.name for f in tmp_path.iterdir()] == ([] if reason else ["2025-a.png"])


def test_make_thumbnail_writes_whole_files_only(monkeypatch, tmp_path):
    paper(monkeypatch, b"right", b"png")

    def fail(*a): raise OSError("disk")
    monkeypatch.setattr(thumbnails.os, "replace", fail)
    with pytest.raises(OSError):
        thumbnails.make_thumbnail(pub("A"), tmp_path)
    assert not list(tmp_path.glob("*.png"))


# --- main ---

def test_main_writes_the_result_for_valid_publications_only(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    good = pub("Good") | {"url": "https://a/x", "type": "Book", "journal_title": "J"}
    monkeypatch.setattr(up, "fetch_publications", lambda: [good, good | {"title": "Bad", "journal_title": ""}])
    monkeypatch.setattr(thumbnails, "make_thumbnail", Maker())
    assert thumbnails.main(["--output", "out.json"]) == 0
    result = json.loads((tmp_path / "out.json").read_text(encoding="utf8"))
    assert [item["title"] for item in result["new"]] == ["Good"]


def test_main_exits_1_without_output_when_orcid_is_down(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    def down(): raise up.UpdateError("ORCID is down")
    monkeypatch.setattr(up, "fetch_publications", down)
    assert thumbnails.main(["--output", "out.json"]) == 1
    assert not (tmp_path / "out.json").exists()
