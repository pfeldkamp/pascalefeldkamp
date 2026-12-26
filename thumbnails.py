"""Fill in missing publication thumbnails, and record which ones could not be made."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import update_publications as up
from figures import extract_figure, is_paper
from find_pdf import find_pdf

TIME_LIMIT = 300  # seconds, for starting new papers
PAPER_LIMIT = 90  # seconds, for one paper
WORKER = [sys.executable, os.path.abspath(__file__), "--one"]
REPORTED_FILE = "reported.json"


def make_thumbnail(pub, folder):
    """Save the paper's first figure in the folder. Returns why not, or None on success."""
    pdf = find_pdf(pub["title"], pub["urls"], lambda pdf: is_paper(pdf, pub["title"]))
    if pdf is None:
        return "no open PDF was found"
    figure = extract_figure(pdf)
    if figure is None:
        return "no figure was found in the PDF"
    # Rename at the end, so an interrupted run cannot leave half an image behind.
    path = Path(folder) / up.thumbnail_name(pub)
    unfinished = path.with_suffix(".tmp")
    unfinished.write_bytes(figure)
    try:
        os.replace(unfinished, path)
    finally:
        unfinished.unlink(missing_ok=True)
    return None


def make_separately(pub, folder):
    """make_thumbnail in its own process, so a hanging site or a crash costs only this paper."""
    try:
        done = subprocess.run([*WORKER, str(folder)], input=json.dumps(pub), capture_output=True,
                              text=True, encoding="utf8", timeout=PAPER_LIMIT)
    except subprocess.TimeoutExpired:
        return "checking it took too long"
    if done.returncode == 0 and done.stdout.strip():
        return json.loads(done.stdout.splitlines()[-1])
    print(done.stderr, file=sys.stderr)
    return "the PDF could not be read"


def read_reported(folder):
    """File names the client has already been told about."""
    try:
        names = json.loads((folder / REPORTED_FILE).read_text(encoding="utf8"))
    except (OSError, ValueError):
        return set()
    return {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()


def fill(pubs, folder, make=None, clock=time.monotonic):
    """Try to make every missing image. An existing image is never touched.

    "reported" in the result is what the client will have been told about once
    report_problems.py has sent the "new" ones. That script saves it.
    """
    make = make or make_separately
    folder = Path(folder)
    folder.mkdir(exist_ok=True)
    reported = read_reported(folder)
    missing = {up.thumbnail_name(pub): pub for pub in pubs if up.find_thumbnail(pub, folder) is None}

    start = clock()
    new, outstanding = [], set(missing)
    # New papers first, so that ones that fail every month cannot use up the time.
    for name in sorted(missing, key=lambda name: name in reported):
        if clock() - start > TIME_LIMIT:
            print("Time is up. The rest is tried in the next run.")
            break
        pub = missing[name]
        try:
            reason = make(pub, folder)
        except Exception as e:  # one odd PDF must not stop the others
            print(f"{type(e).__name__}: {e}", file=sys.stderr)
            reason = "the PDF could not be read"
        print(f"{name}: {reason or 'made'}")
        if reason is None:
            outstanding.discard(name)
        elif name not in reported:
            new.append({"title": pub["title"], "file": name, "reason": reason})

    told = (reported & outstanding) | {item["file"] for item in new}
    return {"new": new, "outstanding": len(outstanding), "reported": sorted(told)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="thumbnails.json")
    parser.add_argument("--one", metavar="FOLDER", help="internal: make one thumbnail, read from stdin")
    args = parser.parse_args(argv)
    if args.one:
        print(json.dumps(make_thumbnail(json.load(sys.stdin), Path(args.one))))
        return 0
    try:
        valid, _ = up.split_valid(up.fetch_publications())
    except up.UpdateError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    result = fill(valid, up.THUMBNAILS_DIR)
    with open(args.output, "w", encoding="utf8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
