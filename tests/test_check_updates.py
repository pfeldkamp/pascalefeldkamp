from datetime import datetime, timezone

import pytest

import check_updates as cu

NOW = datetime(2027, 1, 5, 6, 0, tzinfo=timezone.utc)
REPO = "https://github.com/o/r"


@pytest.mark.parametrize("text,missed", [
    ("2027-01-01T00:12:00Z\n", False),
    ("2027-01-05T05:59:00Z", False),
    ("2026-12-26T08:35:19Z", True),  # started by hand after the last scheduled update
    ("2026-01-05T06:00:00Z", True),  # same month, a year ago
    ("", True),
    ("not a date", True)])
def test_missed_update(text, missed):
    assert cu.missed_update(text, NOW) is missed


@pytest.fixture
def sent(monkeypatch):
    messages = []
    monkeypatch.setattr(cu, "sync_issue", lambda message, gh: messages.append(message))
    return messages


def run(tmp_path, text):
    file = tmp_path / "last_checked.txt"
    if text is not None:
        file.write_text(text)
    cu.main(["--file", str(file), "--repo-url", REPO], now=NOW)


@pytest.mark.parametrize("text", ["2026-12-26T08:35:19Z", None])
def test_client_is_told_about_a_missed_update(sent, tmp_path, text):
    run(tmp_path, text)
    assert len(sent) == 1
    assert "@pfeldkamp" in sent[0]
    assert REPO + "/actions/workflows/monthly_publications.yml" in sent[0]


def test_nothing_is_sent_or_closed_after_an_update(sent, tmp_path):
    # Not even an empty message: that would close an issue that lists other problems.
    run(tmp_path, "2027-01-01T00:12:00Z")
    assert sent == []
