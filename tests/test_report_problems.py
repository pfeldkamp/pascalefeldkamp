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
    monkeypatch.setattr(rp, "sync_issue", lambda message, gh: sent.append(message))
    rp.main(["--test", "--run-url", URL])
    assert len(sent) == 1
    assert "@pfeldkamp This is a test of the publication update emails. No action is needed." in sent[0]


def test_missing_problems_file_on_failure_is_reported(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(rp, "sync_issue", lambda message, gh: sent.append(message))
    rp.main(["--problems-file", str(tmp_path / "none.json"), "--status", "failure", "--run-url", URL])
    assert "could not be published" in sent[0]
