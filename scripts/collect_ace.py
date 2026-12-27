#!/usr/bin/env python3
"""
collect_ace.py — Read ACE National Guide validity dates for Sophia courses.

The public organization page lists each recommended course with an ACE ID,
start date, and end date:

    https://www.acenet.edu/National-Guide/Pages/Organization.aspx?oid=76099b28-9016-e811-810f-5065f38bf0e1

The table is paginated with an ASP.NET postback. This script walks every page,
keeps only rows whose ACE ID matches a course already in data/courses.csv or
data/labs.csv, and writes data/ace.json.

Dates are copied from ACE. A course that is not on the collected pages is left
out of the file rather than guessed. If the fetch or parse fails, the previous
data/ace.json is kept.

    python3 scripts/collect_ace.py
    python3 scripts/collect_ace.py --dry-run
"""

import argparse
import csv
import datetime
import json
import os
import re
import sys
import time

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    sys.exit("Missing deps. Run:  pip install requests beautifulsoup4")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORG_URL = (
    "https://www.acenet.edu/National-Guide/Pages/Organization.aspx"
    "?oid=76099b28-9016-e811-810f-5065f38bf0e1"
)
UA = "sophiaindex-verifier/1.0 (+https://sophiaindex.org; contact sophiaindexinfo@gmail.com)"
TIMEOUT = (10, 60)
DELAY = 1.0
DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
ACE_RE = re.compile(r"^SOPH-\d+$", re.I)


def read_known(root):
    known = {}
    for name in ("courses.csv", "labs.csv"):
        path = os.path.join(root, "data", name)
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                ace = (row.get("ace_id") or "").strip().upper()
                if ace:
                    known[ace] = {
                        "course_code": row.get("course_code") or "",
                        "course_name": row.get("course_name") or "",
                        "sophia_slug": row.get("sophia_slug") or "",
                    }
    return known


def iso_date(raw):
    m = DATE_RE.fullmatch((raw or "").strip())
    if not m:
        return ""
    month, day, year = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    try:
        return datetime.date(year, month, day).isoformat()
    except ValueError:
        return ""


def form_fields(soup):
    form = soup.find("form")
    data = {}
    if not form:
        return data
    for inp in form.find_all("input"):
        name = inp.get("name")
        if name:
            data[name] = inp.get("value") or ""
    return data


def page_targets(soup):
    """Map visible pager labels to ASP.NET event targets."""
    out = {}
    for a in soup.find_all("a"):
        label = a.get_text(strip=True)
        href = a.get("href") or ""
        m = re.search(r'PostBackOptions\("([^"]+)"', href)
        if m and label:
            out[label] = m.group(1)
    return out


def parse_table(soup):
    rows = []
    table = soup.find("table")
    if not table:
        return rows
    body = table.find_all("tr")
    if not body:
        return rows
    headers = [c.get_text(" ", strip=True) for c in body[0].find_all(["th", "td"])]
    if headers[:6] != ["Title", "ACE ID", "Organization's ID", "Start Date", "End Date", "Total Recommended Credits"]:
        return rows
    for tr in body[1:]:
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        if len(cells) < 6:
            continue
        ace = cells[1].strip().upper()
        if not ACE_RE.fullmatch(ace):
            continue
        start = iso_date(cells[3])
        end = iso_date(cells[4])
        if not start or not end:
            continue
        rows.append({
            "ace_id": ace,
            "title": cells[0],
            "organization_id": cells[2],
            "start": start,
            "end": end,
            "credits": cells[5],
        })
    return rows


def get(session, url):
    r = session.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def post(session, url, data):
    r = session.post(url, data=data, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def collect(session):
    first = get(session, ORG_URL)
    soup = BeautifulSoup(first.text, "html.parser")
    found = {}
    pages_read = 0

    def absorb(page_soup):
        nonlocal pages_read
        pages_read += 1
        for row in parse_table(page_soup):
            found[row["ace_id"]] = row

    absorb(soup)
    seen_pages = {"1"}
    # Walk numbered pager links. After each postback the pager can reveal later pages.
    while True:
        targets = page_targets(soup)
        next_label = None
        for label in targets:
            if label.isdigit() and label not in seen_pages:
                next_label = label
                break
        if not next_label:
            break
        time.sleep(DELAY)
        data = form_fields(soup)
        data["__EVENTTARGET"] = targets[next_label]
        data["__EVENTARGUMENT"] = ""
        resp = post(session, ORG_URL, data)
        soup = BeautifulSoup(resp.text, "html.parser")
        before = len(found)
        absorb(soup)
        seen_pages.add(next_label)
        if len(found) == before and next_label not in page_targets(soup):
            break
        if pages_read > 40:
            raise RuntimeError("ACE pager did not finish within 40 pages")
    return found, pages_read


def build_doc(found, known, pages_read):
    courses = {}
    unmatched_known = []
    for ace, meta in sorted(known.items()):
        row = found.get(ace)
        if not row:
            unmatched_known.append(ace)
            continue
        courses[ace] = {
            "ace_id": ace,
            "title": row["title"],
            "organization_id": row["organization_id"],
            "course_code": meta["course_code"],
            "course_name": meta["course_name"],
            "sophia_slug": meta["sophia_slug"],
            "start": row["start"],
            "end": row["end"],
            "credits": row["credits"],
        }
    extra = sorted(ace for ace in found if ace not in known)
    return {
        "collected": datetime.date.today().isoformat(),
        "source": ORG_URL,
        "pages_read": pages_read,
        "ace_rows_seen": len(found),
        "matched": len(courses),
        "known_courses": len(known),
        "unmatched_known": unmatched_known,
        "ace_ids_not_in_index": extra,
        "courses": courses,
    }


def write_if_changed(path, doc):
    text = json.dumps(doc, ensure_ascii=True, indent=1) + "\n"
    prev = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            prev = fh.read()
        # Keep the previous collected date when the course dates themselves match.
        try:
            old = json.loads(prev)
            comparable_old = dict(old)
            comparable_new = dict(doc)
            comparable_old.pop("collected", None)
            comparable_new.pop("collected", None)
            if comparable_old == comparable_new:
                print("ACE dates unchanged")
                return False
        except json.JSONDecodeError:
            pass
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    known = read_known(args.root)
    session = requests.Session()
    session.headers["User-Agent"] = UA
    try:
        found, pages_read = collect(session)
    except Exception as e:
        print(f"ACE collection failed: {e}", file=sys.stderr)
        print("Keeping the previous data/ace.json if it exists.")
        return 0
    if len(found) < 50:
        print(f"ACE collection looked incomplete ({len(found)} rows). Keeping previous file.", file=sys.stderr)
        return 0
    doc = build_doc(found, known, pages_read)
    print(
        f"ACE pages={pages_read} rows={doc['ace_rows_seen']} "
        f"matched={doc['matched']}/{doc['known_courses']} "
        f"unmatched={len(doc['unmatched_known'])}"
    )
    if args.dry_run:
        return 0
    path = os.path.join(args.root, "data", "ace.json")
    if write_if_changed(path, doc):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
