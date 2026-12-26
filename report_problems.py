"""Tell the client about publication update problems through one GitHub issue."""

import argparse
import json
import subprocess
import sys

CLIENT = "@pfeldkamp"
LABEL = "publication-update"
ISSUE_TITLE = "Publication update needs attention"
NO_THUMBNAIL_PROBLEMS = {"new": [], "outstanding": 0}


def build_message(problems, status, run_url, thumbnails=NO_THUMBNAIL_PROBLEMS):
    """The text to send, or None if there is nothing to report.

    `thumbnails` is None when the thumbnail step did not finish.
    """
    problems = problems or {"error": None, "incomplete": []}
    parts = []

    if problems["error"]:
        parts.append(f"The website was not updated this month: {problems['error']}")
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

    if thumbnails is None:
        if not problems["error"]:  # the same error stops both steps: one mention is enough
            parts.append("Thumbnails could not be checked this month.")
    elif thumbnails["new"]:
        upload = run_url.split("/actions/")[0] + "/upload/main/thumbnails"
        lines = [
            "These publications have no figure on the website yet. If you would like one, "
            f"upload a PNG with exactly the file name shown, here: {upload}. "
            "It appears after the next monthly update.",
            "",
        ]
        for item in thumbnails["new"]:
            lines.append(f"- **{item['title'].strip()}** ({item['reason']})\n  File name: `{item['file']}`")
        parts.append("\n".join(lines))

    if not parts:
        return None
    return "\n\n".join([f"{CLIENT} The monthly publication update needs attention.",
                        *parts, f"Details: {run_url}"])


def run_gh(args):
    try:
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as e:
        print(e.stderr, file=sys.stderr)
        raise


def sync_issue(message, gh, keep_open=False):
    """Open, comment on, or close the single tracking issue."""
    if not message and keep_open:
        return
    number = gh(["issue", "list", "--state", "open", "--label", LABEL,
                 "--json", "number", "--jq", ".[0].number // empty"]).strip()
    if message and number:
        gh(["issue", "comment", number, "--body", message])
    elif message:
        gh(["label", "create", LABEL, "--force"])
        gh(["issue", "create", "--title", ISSUE_TITLE, "--label", LABEL, "--body", message])
    elif number:
        gh(["issue", "close", number, "--comment", "The latest update had no problems."])


def read_json(path):
    """The file's content, or None if the step that writes it did not finish."""
    try:
        with open(path, encoding="utf8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--problems-file", default="problems.json")
    parser.add_argument("--thumbnails-file", default="thumbnails.json")
    parser.add_argument("--reported-file", help="where to remember which missing figures were reported")
    parser.add_argument("--status", default="success")
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--test", action="store_true", help="send a test notification")
    args = parser.parse_args(argv)

    thumbnails = None if args.test else read_json(args.thumbnails_file)
    if args.test:
        message = (f"{CLIENT} This is a test of the publication update emails. "
                   f"No action is needed.\n\nDetails: {args.run_url}")
    else:
        message = build_message(read_json(args.problems_file), args.status, args.run_url, thumbnails)
    sync_issue(message, run_gh, keep_open=bool(thumbnails and thumbnails["outstanding"]))

    # Only now has the client been told.
    if thumbnails and args.reported_file:
        with open(args.reported_file, "w", encoding="utf8") as f:
            json.dump(thumbnails["reported"], f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
