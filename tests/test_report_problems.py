import json

import pytest

import report_problems as rp

URL = "https://github.com/run/1"
CLEAN = {"error": None, "incomplete": []}


def test_clean_run_has_no_message():
    assert rp.build_message(CLEAN, "success", URL) is None


def test_incomplete_records_are_listed():
    items = [{"title": "Bad", "url": "https://doi.org/10.1/x", "missing": ["year", "journal title"]},
             {"title": "", "url": "https://doi.org/10.1/y", "missing": ["title"]}]
    msg = rp.build_message({"error": None, "incomplete": items}, "success", URL)
    assert "@pfeldkamp" in msg and URL in msg
    assert "Bad" in msg and "year, journal title" in msg
    assert "(no title)" in msg and "https://doi.org/10.1/y" in msg


def test_script_error_is_included():
    msg = rp.build_message({"error": "ORCID is down", "incomplete": []}, "failure", URL)
    assert "ORCID is down" in msg and "@pfeldkamp" in msg


def test_failure_without_details_is_still_reported():
    for problems in (None, CLEAN):
        msg = rp.build_message(problems, "failure", URL)
        assert "could not be published" in msg and URL in msg


class FakeGh:
    def __init__(self, open_issue=""):
        self.open_issue, self.calls = open_issue, []

    def __call__(self, args):
        self.calls.append(args)
        return self.open_issue if args[:2] == ["issue", "list"] else ""

    def did(self, verb):
        return [c for c in self.calls if c[:2] == ["issue", verb]]


def test_first_problem_opens_an_issue():
    gh = FakeGh()
    rp.sync_issue("msg", gh)
    assert len(gh.did("create")) == 1 and not gh.did("comment")


def test_repeated_problem_comments_on_the_open_issue():
    gh = FakeGh("7\n")
    rp.sync_issue("msg", gh)
    assert "7" in gh.did("comment")[0] and not gh.did("create")


def test_clean_run_closes_the_open_issue():
    gh = FakeGh("7\n")
    rp.sync_issue(None, gh)
    assert "7" in gh.did("close")[0]


def test_clean_run_without_an_issue_changes_nothing():
    gh = FakeGh()
    rp.sync_issue(None, gh)
    assert not (gh.did("create") or gh.did("comment") or gh.did("close"))


def test_test_mode_sends_only_the_test_message(monkeypatch):
    sent = []
    monkeypatch.setattr(rp, "sync_issue", lambda message, gh, **_: sent.append(message))
    rp.main(["--test", "--run-url", URL])
    assert len(sent) == 1
    assert "@pfeldkamp This is a test of the publication update emails. No action is needed." in sent[0]


def test_missing_problems_file_on_failure_is_reported(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(rp, "sync_issue", lambda message, gh, **_: sent.append(message))
    rp.main(["--problems-file", str(tmp_path / "none.json"), "--status", "failure", "--run-url", URL])
    assert "could not be published" in sent[0]


RUN = "https://github.com/o/r/actions/runs/1"


def test_new_missing_figures_are_listed():
    item = {"title": "A Title", "file": "2025-a-title.png", "reason": "no open PDF was found"}
    msg = rp.build_message(CLEAN, "success", RUN, {"new": [item], "outstanding": 1})
    assert "@pfeldkamp" in msg and "**A Title**" in msg
    assert "`2025-a-title.png`" in msg and "no open PDF was found" in msg
    assert "https://github.com/o/r/upload/main/thumbnails" in msg


def test_already_reported_figures_send_nothing():
    assert rp.build_message(CLEAN, "success", RUN, {"new": [], "outstanding": 3}) is None


def test_unfinished_thumbnail_step_is_reported():
    msg = rp.build_message(CLEAN, "success", RUN, None)
    assert "Thumbnails could not be checked this month." in msg


def test_orcid_failure_is_reported_once():
    msg = rp.build_message({"error": "ORCID is down", "incomplete": []}, "failure", RUN, None)
    assert "Thumbnails could not" not in msg


def test_issue_stays_open_while_figures_are_missing():
    gh = FakeGh("7\n")
    rp.sync_issue(None, gh, keep_open=True)
    assert not (gh.did("close") or gh.did("comment") or gh.did("create"))


def run_main(monkeypatch, tmp_path, thumbnails):
    (tmp_path / "problems.json").write_text(json.dumps(CLEAN), encoding="utf8")
    (tmp_path / "thumbnails.json").write_text(thumbnails, encoding="utf8")
    sent = []
    monkeypatch.setattr(rp, "sync_issue", lambda message, gh, keep_open=False: sent.append((message, keep_open)))
    rp.main(["--problems-file", str(tmp_path / "problems.json"),
             "--thumbnails-file", str(tmp_path / "thumbnails.json"), "--run-url", RUN])
    return sent[0]


@pytest.mark.parametrize("outstanding,keep_open", [(3, True), (0, False)])
def test_main_keeps_issue_open_when_figures_are_outstanding(monkeypatch, tmp_path, outstanding, keep_open):
    result = json.dumps({"new": [], "outstanding": outstanding})
    assert run_main(monkeypatch, tmp_path, result) == (None, keep_open)


def test_main_reports_an_unreadable_thumbnails_file(monkeypatch, tmp_path):
    message, _ = run_main(monkeypatch, tmp_path, '{"new": [')
    assert "Thumbnails could not be checked" in message


@pytest.fixture
def reported_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "problems.json").write_text(json.dumps(CLEAN), encoding="utf8")
    result = {"new": [], "outstanding": 1, "reported": ["2025-a.png"]}
    (tmp_path / "thumbnails.json").write_text(json.dumps(result), encoding="utf8")
    return tmp_path / "reported.json"


REPORT = ["--run-url", RUN, "--reported-file", "reported.json"]


def test_reported_figures_are_remembered_after_the_client_is_told(monkeypatch, reported_file):
    monkeypatch.setattr(rp, "sync_issue", lambda *a, **k: None)
    rp.main(REPORT)
    assert json.loads(reported_file.read_text(encoding="utf8")) == ["2025-a.png"]


def test_reported_figures_are_not_remembered_when_telling_fails(monkeypatch, reported_file):
    def fail(*a, **k): raise RuntimeError("gh failed")
    monkeypatch.setattr(rp, "sync_issue", fail)
    with pytest.raises(RuntimeError):
        rp.main(REPORT)
    assert not reported_file.exists()


def test_nothing_is_remembered_when_thumbnails_were_not_checked(monkeypatch, reported_file, tmp_path):
    (tmp_path / "thumbnails.json").unlink()
    monkeypatch.setattr(rp, "sync_issue", lambda *a, **k: None)
    rp.main(REPORT)
    assert not reported_file.exists()
