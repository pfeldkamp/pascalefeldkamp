"""Tell the client if this month's publication update did not happen.

The update reports its own problems, but it cannot report that it never started.
"""

import argparse
from datetime import datetime, timezone

from report_problems import CLIENT, run_gh, sync_issue
from update_publications import LAST_CHECKED_FILE

UPDATE_WORKFLOW = "monthly_publications.yml"


def missed_update(last_checked, now):
    """Whether the last update was before this month, or its date cannot be read."""
    try:
        last = datetime.strptime(last_checked.strip(), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return True
    return (last.year, last.month) != (now.year, now.month)


def main(argv=None, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", default=LAST_CHECKED_FILE)
    parser.add_argument("--repo-url", required=True)
    args = parser.parse_args(argv)

    try:
        with open(args.file, encoding="utf8") as f:
            last_checked = f.read().strip()
    except FileNotFoundError:
        last_checked = ""
    if not missed_update(last_checked, now or datetime.now(timezone.utc)):
        print(f"Updated this month: {last_checked}")
        return
    print(f"No update this month. Last one: {last_checked or 'unknown'}")
    sync_issue(
        f"{CLIENT} The publications on the website have not been updated this month. "
        f"Last update: {last_checked or 'unknown'}.\n\n"
        "The automatic update may be stuck or switched off. To start it by hand, open "
        f"{args.repo_url}/actions/workflows/{UPDATE_WORKFLOW} and click \"Run workflow\". "
        "If there is an \"Enable workflow\" button, click that first.",
        run_gh)


if __name__ == "__main__":
    main()
