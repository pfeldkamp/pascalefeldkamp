"""Tell the client about publication update problems through one GitHub issue."""

import argparse
import json
import subprocess
import sys

CLIENT = "@pfeldkamp"
LABEL = "publication-update"
ISSUE_TITLE = "Publication update needs attention"


def build_message(problems, status, run_url):
    """The text to send, or None if there is nothing to report."""
    problems = problems or {"error": None, "incomplete": []}
    parts = []

    if problems["error"]:
        parts.append(f"The website was not updated this week: {problems['error']}")
    elif status != "success":
        parts.append("The publication update could not be published to the website.")

    if problems["incomplete"]:
        lines = [
            "These publications are left off the website because their ORCID record "
            "is incomplete. Please add the missing details in ORCID:",
            "",
        ]
        for item in problems["incomplete"]:
            title = item["title"].strip() or "(no title)"
            lines.append(f"- **{title}** {item['url']}\n  Missing: {', '.join(item['missing'])}")
        parts.append("\n".join(lines))

    if not parts:
        return None
    return "\n\n".join([f"{CLIENT} The weekly publication update needs attention.",
                        *parts, f"Details: {run_url}"])


def run_gh(args):
    try:
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as e:
        print(e.stderr, file=sys.stderr)
        raise


def sync_issue(message, gh):
    """Open, comment on, or close the single tracking issue."""
    number = gh(["issue", "list", "--state", "open", "--label", LABEL,
                 "--json", "number", "--jq", ".[0].number // empty"]).strip()
    if message and number:
        gh(["issue", "comment", number, "--body", message])
    elif message:
        gh(["label", "create", LABEL, "--force"])
        gh(["issue", "create", "--title", ISSUE_TITLE, "--label", LABEL, "--body", message])
    elif number:
        gh(["issue", "close", number, "--comment", "The latest update had no problems."])


def read_problems(path):
    try:
        with open(path, encoding="utf8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--problems-file", default="problems.json")
    parser.add_argument("--status", default="success")
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--test", action="store_true", help="send a test notification")
    args = parser.parse_args(argv)

    if args.test:
        message = (f"{CLIENT} This is a test of the publication update emails. "
                   f"No action is needed.\n\nDetails: {args.run_url}")
    else:
        message = build_message(read_problems(args.problems_file), args.status, args.run_url)
    sync_issue(message, run_gh)


if __name__ == "__main__":
    main()
