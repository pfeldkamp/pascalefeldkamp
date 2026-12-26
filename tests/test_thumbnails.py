import http.server
import io
import json
import sys
import threading
import time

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


def fill(pubs, folder, make, **options):
    """One monthly run in which the client is told about the result."""
    result = thumbnails.fill(pubs, folder, make, **options)
    (folder / "reported.json").write_text(json.dumps(result["reported"]), encoding="utf8")
    return result


def test_existing_image_is_never_touched(folder):
    folder.mkdir()
    image = folder / "2025-A-Title.PNG"
    image.write_bytes(b"the client's own")
    make = Maker("A Title")
    assert fill([pub("A Title")], folder, make) == {"new": [], "outstanding": 0, "reported": []}
    assert make.tried == [] and image.read_bytes() == b"the client's own"


def test_missing_image_is_made(folder):
    assert fill([pub("A")], folder, Maker("A")) == {"new": [], "outstanding": 0, "reported": []}
    assert (folder / "2025-a.png").read_bytes() == b"made"


def test_new_missing_figure_is_reported_once(folder):
    first = fill([pub("A")], folder, Maker())
    assert first == {"new": [{"title": "A", "file": "2025-a.png", "reason": NO_PDF}],
                     "outstanding": 1, "reported": ["2025-a.png"]}
    assert fill([pub("A")], folder, Maker()) == {"new": [], "outstanding": 1, "reported": ["2025-a.png"]}


def test_missing_figure_stays_new_until_the_client_is_told(folder):
    thumbnails.fill([pub("A")], folder, Maker())
    assert len(thumbnails.fill([pub("A")], folder, Maker())["new"]) == 1


def test_uploaded_image_clears_the_report_and_deleting_it_reports_again(folder):
    fill([pub("A")], folder, Maker())
    image = folder / "2025-a.png"
    image.write_bytes(b"uploaded")
    assert fill([pub("A")], folder, Maker()) == {"new": [], "outstanding": 0, "reported": []}
    image.unlink()
    assert len(fill([pub("A")], folder, Maker())["new"]) == 1


def test_new_papers_are_tried_before_reported_ones(folder):
    fill([pub("Old")], folder, Maker())
    make = Maker()
    fill([pub("Old"), pub("New")], folder, make)
    assert make.tried == ["New", "Old"]


def test_time_limit(folder):
    fill([pub("Old")], folder, Maker())
    times = iter([0, 0, 301, 301, 301])
    make = Maker()
    result = fill([pub("Old"), pub("B"), pub("C")], folder, make, clock=lambda: next(times))
    assert make.tried == ["B"]
    assert [item["title"] for item in result["new"]] == ["B"] and result["outstanding"] == 3
    assert result["reported"] == ["2025-b.png", "2025-old.png"]


def test_one_crash_does_not_stop_the_others(folder):
    result = fill([pub("A"), pub("B")], folder, Maker("B", crashes=["A"]))
    assert (folder / "2025-b.png").exists()
    assert result["new"] == [{"title": "A", "file": "2025-a.png", "reason": "the PDF could not be read"}]


def test_same_title_and_year_is_tried_once(folder):
    make = Maker()
    result = fill([pub("A"), pub("A")], folder, make)
    assert make.tried == ["A"] and result["outstanding"] == len(result["new"]) == 1


@pytest.mark.parametrize("content", ["not json", '{"a": 1}', "[1, null]"])
def test_damaged_reported_file_counts_as_empty(folder, content):
    folder.mkdir()
    (folder / "reported.json").write_text(content, encoding="utf8")
    assert len(fill([pub("A")], folder, Maker())["new"]) == 1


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


# --- the separate process for each paper ---

@pytest.fixture
def slow_site():
    """A site that sends one byte at a time and never finishes."""
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "1000000")
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"x")
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, *args): pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


def test_paper_from_a_very_slow_site_is_given_up(monkeypatch, tmp_path, slow_site):
    monkeypatch.setattr(thumbnails, "PAPER_LIMIT", 2)
    start = time.monotonic()
    reason = thumbnails.make_separately(pub("A") | {"urls": [slow_site]}, tmp_path)
    assert reason == "checking it took too long" and time.monotonic() - start < 6


def test_crash_in_the_pdf_library_is_contained(monkeypatch, tmp_path):
    monkeypatch.setattr(thumbnails, "WORKER", [sys.executable, "-c", "import os; os._exit(139)"])
    assert thumbnails.make_separately(pub("A"), tmp_path) == "the PDF could not be read"


@pytest.mark.parametrize("answer", [None, NO_PDF])
def test_answer_of_the_separate_process_is_passed_on(monkeypatch, tmp_path, answer):
    script = f"import json; print('noise'); print(json.dumps({answer!r}))"
    monkeypatch.setattr(thumbnails, "WORKER", [sys.executable, "-c", script])
    assert thumbnails.make_separately(pub("A"), tmp_path) == answer


def test_worker_makes_the_thumbnail_it_is_asked_for(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(thumbnails, "make_thumbnail", Maker("A"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(pub("A"))))
    assert thumbnails.main(["--one", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) is None and (tmp_path / "2025-a.png").exists()


# --- main ---

def test_main_writes_the_result_for_valid_publications_only(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    good = pub("Good") | {"url": "https://a/x", "type": "Book", "journal_title": "J"}
    monkeypatch.setattr(up, "fetch_publications", lambda: [good, good | {"title": "Bad", "journal_title": ""}])
    monkeypatch.setattr(thumbnails, "make_separately", Maker())
    assert thumbnails.main(["--output", "out.json"]) == 0
    result = json.loads((tmp_path / "out.json").read_text(encoding="utf8"))
    assert [item["title"] for item in result["new"]] == ["Good"]


def test_main_exits_1_without_output_when_orcid_is_down(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    def down(): raise up.UpdateError("ORCID is down")
    monkeypatch.setattr(up, "fetch_publications", down)
    assert thumbnails.main(["--output", "out.json"]) == 1
    assert not (tmp_path / "out.json").exists()
