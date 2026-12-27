#!/usr/bin/env python3
"""
collect_touchstones.py — Read verified touchstone details from Sophia syllabus PDFs.

Uses the same public course pages and syllabus PDFs as verify_sophia.py.
A detail is stored only when the syllabus prints it: touchstone number, title,
points, and the description paragraph. Word counts, page counts, slide counts,
or recording lengths are copied only when that description states them.

Courses with 0 touchstones are recorded as having none. A course whose syllabus
cannot be read is omitted rather than filled in. If the run cannot read enough
syllabi, the previous data/touchstones.json is kept.

    python3 scripts/collect_touchstones.py
    python3 scripts/collect_touchstones.py --dry-run
    python3 scripts/collect_touchstones.py --limit 3
"""

import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
from io import BytesIO

try:
    import requests
    from bs4 import BeautifulSoup
    from pypdf import PdfReader
except ImportError:
    sys.exit("Missing deps. Run:  pip install requests beautifulsoup4 pypdf")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://www.sophia.org"
UA = "sophiaindex-verifier/1.0 (+https://sophiaindex.org; contact sophiaindexinfo@gmail.com)"
TIMEOUT = (10, 60)
DELAY = 1.5
CATEGORY_PATH = {
    "Business": "business",
    "Career Success": "career-success",
    "Computer Science and IT": "computer-science-and-it",
    "English and Communication": "english-and-communication",
    "Humanities": "humanities",
    "Language": "language",
    "Math": "math",
    "Science": "science",
    "Social Science": "social-science",
}
ITEM_RE = re.compile(
    r"(?:^|(?<=[\s:;.]))[Tt]ouchstone\s+(\d+(?:\.\d+)?)(?:\s*:\s*|\s+(?=[A-Z0-9]))"
    r"(?![Tt]ask\b)(.+?)\s*\((\d+)\s*[Pp]oints?\)\s*[:.]\s*",
)
TASK_RE = re.compile(
    r"Touchstone Task\s+(\d+(?:\.\d+)?)\s*:\s*(.+?)(?=Touchstone Task\s+\d|Touchstones are projects|For more general information|LEARNING OUTCOMES|$)",
    re.I,
)
TABLE_RE = re.compile(
    r"^Touchstone\s+(\d+(?:\.\d+)?)\s*:\s*(.+?)\s+(\d+)\s*$",
    re.I | re.M,
)
LENGTH_RE = re.compile(
    r"("
    r"\d[\d,]*\s*(?:-|to|–|—)\s*\d[\d,]*\s*(?:words?|pages?|minutes?|slides?)"
    r"|\d[\d,]*\s*(?:words?|pages?|minutes?|slides?)"
    r"|approximately\s+\d[\d,]*\s*(?:-|to|–|—)\s*\d[\d,]*\s*(?:words?|pages?|minutes?|slides?)"
    r")",
    re.I,
)


def read_rows(root):
    rows = []
    with open(os.path.join(root, "data", "courses.csv"), newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            row = dict(row)
            row["_kind"] = "course"
            rows.append(row)
    with open(os.path.join(root, "data", "labs.csv"), newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            row = dict(row)
            row["_kind"] = "lab"
            rows.append(row)
    return rows


def course_url(row):
    slug = row.get("sophia_slug") or ""
    if row["_kind"] == "lab":
        section = "science"
    else:
        section = CATEGORY_PATH.get(row.get("category") or "")
    if not section or not slug:
        return ""
    return f"{BASE}/online-courses/{section}/{slug}/"


def get(session, url):
    last = None
    for attempt in range(1, 4):
        try:
            r = session.get(url, timeout=TIMEOUT)
            if r.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except Exception as e:
            last = e
            time.sleep(2 * attempt)
    raise last


def syllabus_url_from_page(html):
    soup = BeautifulSoup(html, "html.parser")
    pdf = soup.select_one(".pdf-url")
    if pdf:
        text = " ".join(pdf.get_text(" ").split())
        if text.startswith("http"):
            return text
    node = soup.find(attrs={"data-syllabus": True})
    if node and node.get("data-syllabus"):
        return node["data-syllabus"].strip()
    return ""


def pdf_text(content):
    if not content.startswith(b"%PDF"):
        raise RuntimeError("syllabus URL did not return a PDF")
    reader = PdfReader(BytesIO(content))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def clean(text):
    text = (text or "").replace("\u00ad", "")
    text = re.sub(r"©\s*\d{4}\s*SOPHIA Learning.*", " ", text)
    text = re.sub(r"Page\s+\d+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def length_notes(description):
    notes = []
    for m in LENGTH_RE.finditer(description or ""):
        note = " ".join(m.group(1).split())
        if note not in notes:
            notes.append(note)
    return notes


def parse_touchstones(text):
    raw = text or ""
    blob = clean(raw)
    start = re.search(r"Read further for information on the [Tt]ouchstones in this course:", blob)
    section = blob[start.end():] if start else blob
    stop = re.search(
        r"For more general information on assessments|LEARNING OUTCOMES|MINIMUM SYSTEM REQUIREMENTS",
        section,
    )
    if stop:
        section = section[:stop.start()]
    items = []
    matches = list(ITEM_RE.finditer(section))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section)
        description = section[m.end():end].strip(" .")
        description = re.sub(r"\s+", " ", description).strip()
        items.append({
            "kind": "touchstone",
            "id": m.group(1),
            "title": " ".join(m.group(2).split()),
            "points": int(m.group(3)),
            "description": description,
            "length_notes": length_notes(description),
        })
    if not items:
        for m in TABLE_RE.finditer(raw):
            title = " ".join(m.group(2).split())
            if title.lower().startswith("task"):
                continue
            items.append({
                "kind": "touchstone",
                "id": m.group(1),
                "title": title,
                "points": int(m.group(3)),
                "description": "",
                "length_notes": [],
            })
    tasks = []
    task_section = blob
    task_start = re.search(r"Touchstone Tasks are required assignments", blob)
    if task_start:
        task_section = blob[task_start.start():]
        task_stop = re.search(r"Touchstones are projects|LEARNING OUTCOMES|MINIMUM SYSTEM REQUIREMENTS", task_section[40:])
        if task_stop:
            task_section = task_section[: task_stop.start() + 40]
    for m in TASK_RE.finditer(task_section):
        raw_title = " ".join(m.group(2).split()).strip(" .")
        title, description = raw_title, ""
        split = re.split(r"\s*:\s*", raw_title, maxsplit=1)
        if len(split) == 2 and len(split[0]) < 80:
            title, description = split[0], split[1]
        elif ". " in raw_title:
            title, description = raw_title.split(". ", 1)
        tasks.append({
            "kind": "touchstone_task",
            "id": m.group(1),
            "title": title,
            "points": None,
            "description": description,
            "length_notes": length_notes(raw_title),
        })
    return items + tasks


def collect_one(session, row):
    expected = int(float(row.get("touchstones") or 0))
    entry = {
        "course_code": row.get("course_code") or "",
        "course_name": row.get("course_name") or "",
        "sophia_slug": row.get("sophia_slug") or "",
        "ace_id": row.get("ace_id") or "",
        "touchstones_expected": expected,
        "syllabus_url": "",
        "items": [],
        "status": "",
    }
    if expected == 0:
        entry["status"] = "no_touchstones"
        return entry
    page = course_url(row)
    if not page:
        entry["status"] = "no_course_url"
        return entry
    html = get(session, page).text
    syl = syllabus_url_from_page(html)
    entry["syllabus_url"] = syl
    if not syl:
        entry["status"] = "no_syllabus_link"
        return entry
    text = pdf_text(get(session, syl).content)
    items = parse_touchstones(text)
    entry["items"] = items
    if not items:
        entry["status"] = "no_touchstone_details"
    elif len(items) != expected:
        entry["status"] = "count_mismatch"
    else:
        entry["status"] = "ok"
    entry["graded_touchstones"] = sum(1 for item in items if item.get("kind") != "touchstone_task")
    entry["touchstone_tasks"] = sum(1 for item in items if item.get("kind") == "touchstone_task")
    return entry


def write_if_changed(path, doc):
    text = json.dumps(doc, ensure_ascii=True, indent=1) + "\n"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            prev = fh.read()
        try:
            old = json.loads(prev)
            a = dict(old)
            b = dict(doc)
            a.pop("collected", None)
            b.pop("collected", None)
            if a == b:
                print("Touchstone details unchanged")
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
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    rows = read_rows(args.root)
    if args.limit:
        rows = rows[: args.limit]
    session = requests.Session()
    session.headers["User-Agent"] = UA
    courses = {}
    failures = 0
    with_touchstones = 0
    ok = 0
    length_courses = 0
    for i, row in enumerate(rows):
        if i:
            time.sleep(DELAY)
        try:
            entry = collect_one(session, row)
        except Exception as e:
            failures += 1
            print(f"fail {row.get('course_name')}: {e}", file=sys.stderr)
            continue
        courses[entry["sophia_slug"]] = entry
        if entry["touchstones_expected"]:
            with_touchstones += 1
            if entry["status"] == "ok":
                ok += 1
            if any(item.get("length_notes") for item in entry["items"]):
                length_courses += 1
        print(f"{entry['status']:22} {entry['course_name']} items={len(entry['items'])}")
    print(
        f"read={len(courses)}/{len(rows)} with_touchstones={with_touchstones} "
        f"ok={ok} with_length_notes={length_courses} failures={failures}"
    )
    if failures and len(courses) < max(1, int(len(rows) * 0.8)):
        print("Too many syllabus reads failed. Keeping previous data/touchstones.json.", file=sys.stderr)
        return 0
    doc = {
        "collected": datetime.date.today().isoformat(),
        "source": "Sophia public course pages and syllabus PDFs",
        "courses_read": len(courses),
        "with_touchstones": with_touchstones,
        "parsed_ok": ok,
        "with_length_notes": length_courses,
        "courses": courses,
    }
    if args.dry_run:
        return 0
    path = os.path.join(args.root, "data", "touchstones.json")
    if write_if_changed(path, doc):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
