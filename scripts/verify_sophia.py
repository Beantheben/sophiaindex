#!/usr/bin/env python3
"""
verify_sophia.py — Cross-check sophiaindex.org course data against Sophia's
public course pages, and (optionally) propose a corrected courses.csv.

Empirically verified 2026-07-31:
  * catalog and course pages are fully server-rendered (no JS needed)
  * the requirements sentence appears exactly once per course page
  * lab courses use "Activities ... Touchstones" and "overall course average"
  * robots.txt does not exist (404); no JSON endpoint exists
  * pages also expose "N.N semester credits" and "N partners accept credit
    transfer" server-side

Design rules:
  * Only HIGH-CONFIDENCE parses (explicit requirements sentence matched) may
    modify the proposed CSV. Weak parses are reported for human review only.
  * A sentence that omits an assessment type means zero of that type — but the
    zero is inferred only within the schema family the sentence belongs to
    (standard: challenges/milestones/touchstones; lab: activities/touchstones).
  * Fail loudly: if the catalog yields fewer than MIN_CATALOG courses or too
    many pages fail to parse, exit 2 so CI alarms.
  * A course that is on Sophia but missing from the CSV is added (--propose)
    only when the requirements sentence, credits, partner count, and the
    syllabus PDF (course code, ACE id, unit count, and whether the final
    milestone is separate) all parse. Anything short of that is reported
    and left for a human. Courses that disappear from the catalog are
    reported and never deleted.

Outputs (relative to --outdir):
  state/live_snapshot.json   raw parse results per course (verifier state)
  reports/report.md          human-readable report (used as PR/issue body)
  reports/discrepancies.csv  machine-readable diff rows
  data/courses.csv           rewritten IN PLACE only with --propose
  data/changelog.json        appended entries for applied corrections (--propose)

Exit codes: 0 = ran fine (findings or not — see GITHUB_OUTPUT 'outcome')
            2 = pipeline broken (catalog empty/short, mass parse failure)

GITHUB_OUTPUT (when env var set):
  outcome = clean | changes | review_only | broken
  n_confident, n_review

Usage:
    pip install requests beautifulsoup4
    python3 scripts/verify_sophia.py --csv data/courses.csv            # report only
    python3 scripts/verify_sophia.py --csv data/courses.csv --propose  # + rewrite CSV
    python3 scripts/verify_sophia.py --csv data/courses.csv --offline  # re-diff snapshot
"""

import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
from difflib import get_close_matches

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    sys.exit("Missing deps. Run:  pip install requests beautifulsoup4")

CATALOG_URL = "https://www.sophia.org/online-courses/all-courses/"
BASE = "https://www.sophia.org"
# Catalog path segment -> the category label stored in courses.csv.
# Built from the public catalog on 2026-12-08. An unknown segment is a
# reason to leave a new course for review rather than invent a label.
CATEGORY_LABELS = {
    "business": "Business",
    "science": "Science",
    "computer-science-and-it": "Computer Science and IT",
    "social-science": "Social Science",
    "career-success": "Career Success",
    "humanities": "Humanities",
    "english-and-communication": "English and Communication",
    "math": "Math",
    "language": "Language",
}
UA = "sophiaindex-verifier/1.0 (+https://sophiaindex.org; contact sophiaindexinfo@gmail.com)"
DELAY = 1.5          # seconds between requests — be polite
# (connect, read). Sophia's pages are server-rendered but stall under load;
# a single 25s read timeout used to fail the whole course. Read is generous,
# connect stays short so a dead socket doesn't sit there.
TIMEOUT = (10, 60)
RETRIES = 4          # attempts per URL (1 initial + 3 retries)
BACKOFF = 4          # seconds before first retry; doubles each time
MIN_CATALOG = 70     # fewer catalog URLs than this = template change = broken
MAX_ERROR_FRAC = 0.2 # >20% of pages erroring/unparseable = broken

WORDNUM = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "no": 0, "zero": 0,
}

# "Touchstone Tasks?" MUST precede "Touchstones?" in the alternation: some
# sentences read "4 Touchstone Tasks and 1 Touchstone", and matching the bare
# word first would steal the task count as the touchstone count (real bug —
# it inverted Ancient Greek Philosophers' 2 into a 1 on first run).
COUNT_RE = re.compile(
    r"\b(\d{1,2}|" + "|".join(WORDNUM) + r")\s+"
    r"(Challenges?|Milestones?|Touchstone\s+Tasks?|Touchstones?|Knowledge\s+Checks?|Activities|Activity|Lessons?)\b",
    re.IGNORECASE,
)

# "overall score of 70%", "overall course average of 70%" both occur live.
SENTENCE_RE = re.compile(
    r"[^.]*?must complete[^.]*?(?:overall\s+(?:score|course\s+average)|70%)[^.]*\.",
    re.IGNORECASE | re.DOTALL,
)

CREDITS_RE = re.compile(r"(\d+(?:\.\d+)?)\s+semester credits?", re.IGNORECASE)
# The stat block used to read "N partners accept credit transfer" as one
# phrase. Current pages put the number in a heading and the label as
# "partners accept credit" (no "transfer"), so either wording counts.
PARTNERS_RE = re.compile(
    r"(\d+)\s+partners accept credit(?:\s+transfer)?", re.IGNORECASE)

FIELD_MAP = {
    "challenge": "challenges", "challenges": "challenges",
    "milestone": "milestones", "milestones": "milestones",
    "touchstone": "touchstones", "touchstones": "touchstones",
    "touchstone task": "touchstone_tasks", "touchstone tasks": "touchstone_tasks",
    "activity": "activities", "activities": "activities",
    "lesson": "lessons", "lessons": "lessons",
    "knowledge check": "knowledge_checks", "knowledge checks": "knowledge_checks",
}

# knowledge_checks is part of the standard sentence (only some courses have
# any). Zero-filling it catches a course that drops them, and matches the CSV
# where every other course is already 0.
STANDARD_FIELDS = ("challenges", "milestones", "touchstones", "knowledge_checks")
LAB_FIELDS = ("activities", "lessons")


def norm(s):
    """Normalise a course name for fuzzy matching."""
    s = s.lower().strip()
    s = s.replace("&", "and").replace("’", "'")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\biii\b", "3", s)
    s = re.sub(r"\bii\b", "2", s)
    s = re.sub(r"\bi\b", "1", s)
    return s.strip()


def to_int(tok):
    tok = tok.lower()
    return int(tok) if tok.isdigit() else WORDNUM.get(tok)


def parse_page(html):
    """Extract counts + extras from a course page. Returns a snapshot entry."""
    soup = BeautifulSoup(html, "html.parser")
    text = " ".join(soup.get_text(" ").split())

    m = SENTENCE_RE.search(text)
    scope = m.group(0) if m else None
    if not scope:
        # weak fallback: any sentence naming an assessment count
        for cand in re.split(r"(?<=\.)\s+", text):
            if COUNT_RE.search(cand) and re.search(
                r"challenge|touchstone|milestone|activit|lesson", cand, re.I
            ):
                scope = cand
                break

    counts, confident = {}, bool(m)
    if scope:
        for num, word in COUNT_RE.findall(scope):
            field = FIELD_MAP.get(re.sub(r"\s+", " ", word.lower()))
            val = to_int(num)
            if field and val is not None and field not in counts:
                counts[field] = val

       # Convention (sophiaindex): a Touchstone Task is a submitted deliverable,
    # so it counts toward the touchstone total. 1 Task + 1 Touchstone = 2.
    if counts.get("touchstone_tasks"):
        counts["touchstones"] = counts.get("touchstones", 0) + counts["touchstone_tasks"]
    ambiguous = []


    # Zero-inference: an explicit requirements sentence that omits a type means
    # zero of that type — but only within the schema family the sentence uses.
    schema = None
    if confident:
        if "challenges" in counts or "milestones" in counts:
            schema = "standard"
            for f in STANDARD_FIELDS:
                counts.setdefault(f, 0)
        elif "activities" in counts or "lessons" in counts:
            schema = "lab"
            # labs genuinely have zero challenges/milestones; zero-filling here
            # lets stale pixel-derived values in those columns get caught
            # (blank-vs-0 still counts as agreement downstream)
            for f in STANDARD_FIELDS:
                counts.setdefault(f, 0)
        else:
            schema = "ambiguous"   # touchstones-only sentence: don't infer zeros

    extras = {}
    cm = CREDITS_RE.search(text)
    if cm:
        extras["credits"] = float(cm.group(1))
    pm = PARTNERS_RE.search(text)
    if pm:
        extras["transfer_partners"] = int(pm.group(1))
    if confident and scope:
        tm = re.search(r"(\d{2,3})\s*%", scope)
        if tm:
            extras["pass_threshold"] = int(tm.group(1))

    syllabus_url = ""
    pdf = soup.select_one(".pdf-url")
    if pdf:
        syllabus_url = " ".join(pdf.get_text(" ").split())
    if not syllabus_url:
        node = soup.find(attrs={"data-syllabus": True})
        if node and node.get("data-syllabus"):
            syllabus_url = node["data-syllabus"].strip()
    h1 = soup.find("h1")
    page_name = " ".join(h1.get_text(" ").split()) if h1 else ""

    return {
        "counts": counts,
        "extras": extras,
        "confident": confident,
        "ambiguous_fields": ambiguous,
        "schema": schema,
        "evidence": (scope or "")[:200],
        "syllabus_url": syllabus_url,
        "page_name": page_name,
    }


def get(session, url):
    """GET with retries and exponential backoff.

    Retries timeouts, connection drops, truncated bodies, 429s and 5xx.
    Other 4xx responses fail immediately — retrying a missing page is pointless.
    """
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            r = session.get(url, timeout=TIMEOUT)
        except requests.RequestException as e:
            last = e
        else:
            if r.status_code < 400:
                return r
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()          # permanent — give up now
            last = requests.HTTPError(
                f"{r.status_code} Server Error: {url}", response=r)
        if attempt < RETRIES:
            wait = BACKOFF * (2 ** (attempt - 1))
            print(f"       retry {attempt}/{RETRIES - 1} in {wait}s "
                  f"— {type(last).__name__}: {last}")
            time.sleep(wait)
    raise last


def scrape_catalog(session):
    """Return {slug: {"url":..., "name":...}} from the public catalog."""
    r = get(session, CATALOG_URL)
    soup = BeautifulSoup(r.text, "html.parser")

    found = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].split("?")[0]
        parts = [p for p in href.strip("/").split("/") if p]
        # want /online-courses/<category>/<course>/ (tolerate /content/sophia/en prefix)
        if "online-courses" not in parts:
            continue
        parts = parts[parts.index("online-courses"):]
        if len(parts) != 3 or parts[1] in ("all-courses", "course-pathways"):
            continue
        slug = parts[2]
        label = " ".join(a.get_text(" ").split())
        if not label or len(label) < 3:
            label = slug.replace("-", " ").title()
        url = href if href.startswith("http") else BASE + "/" + "/".join(parts) + "/"
        found.setdefault(slug, {"url": url, "name": label, "category": parts[1]})
    return found


def fetch_all(limit=0):
    session = requests.Session()
    session.headers["User-Agent"] = UA

    print("scraping catalog…")
    catalog = scrape_catalog(session)
    print(f"catalog URLs found: {len(catalog)}")
    if len(catalog) < MIN_CATALOG:
        return None, (f"Catalog scrape returned only {len(catalog)} courses "
                      f"(expected ~82). Sophia's template likely changed.")
    time.sleep(DELAY)

    live, errors = {}, 0
    slugs = list(catalog)[:limit] if limit else list(catalog)
    for i, slug in enumerate(slugs, 1):
        url = catalog[slug]["url"]
        entry = {
            "url": url,
            "name": catalog[slug]["name"],
            "category_slug": catalog[slug].get("category") or "",
        }
        try:
            r = get(session, url)
            entry.update(parse_page(r.text))
            flag = "" if entry["confident"] else "  [weak parse]"
            print(f"  [{i:>2}/{len(slugs)}] {slug[:40]:42} {entry['counts']}{flag}")
        except Exception as e:
            entry["error"] = str(e)
            errors += 1
            print(f"  [{i:>2}/{len(slugs)}] {slug[:40]:42} ERROR {e}")
        live[slug] = entry
        time.sleep(DELAY)

    unparsed = sum(1 for e in live.values()
                   if "error" in e or not e.get("counts"))
    if slugs and (unparsed / len(slugs)) > MAX_ERROR_FRAC:
        return live, (f"{unparsed}/{len(slugs)} pages failed to fetch or parse. "
                      f"Sophia's page template likely changed.")
    return live, None


def resolve_col(fieldnames, *candidates):
    lower = {f.lower(): f for f in fieldnames}
    for c in candidates:
        if c in lower:
            return lower[c]
    return None


def diff(local_rows, fieldnames, live):
    """Match CSV rows to live data; return (findings, matches, new, removed)."""
    slug_col = resolve_col(fieldnames, "sophia_slug")
    name_col = resolve_col(fieldnames, "course_name", "name", "course")
    if not name_col:
        sys.exit("CSV has no course_name/name column — can't match rows.")

    cols = {}
    for f in STANDARD_FIELDS + LAB_FIELDS:
        cols[f] = resolve_col(fieldnames, f)
    cols["credits"] = resolve_col(fieldnames, "credits", "semester_credits")
    cols["transfer_partners"] = resolve_col(
        fieldnames, "transfer_partners", "partners", "transfer_partner_count")

    by_norm = {norm(e["name"]): slug for slug, e in live.items()}
    by_norm.update({norm(slug.replace("-", " ")): slug for slug in live})

    findings, matches, removed = [], {}, []
    for idx, row in enumerate(local_rows):
        slug = (row.get(slug_col) or "").strip() if slug_col else ""
        if not slug or slug not in live:
            key = norm(row[name_col])
            slug = by_norm.get(key)
            if not slug:
                hit = get_close_matches(key, list(by_norm), n=1, cutoff=0.86)
                slug = by_norm[hit[0]] if hit else None
        if not slug:
            removed.append(row[name_col])
            continue
        matches[idx] = slug
        entry = live[slug]
        if "error" in entry:
            continue

        live_vals = dict(entry["counts"])
        live_vals.update(entry.get("extras", {}))
        for field, col in cols.items():
            if not col or field not in live_vals:
                continue
            raw = (row.get(col) or "").strip()
            try:
                local_val = float(raw) if raw != "" else None
            except ValueError:
                continue
            live_val = float(live_vals[field])
            # blank local + live zero = agreement (blank means "n/a" in the CSV)
            if local_val is None and live_val == 0:
                continue
            if local_val != live_val:
                findings.append({
                    "row_index": idx,
                    "course_name": row[name_col],
                    "slug": slug,
                    "field": field,
                    "column": col,
                    "csv_value": raw,
                    "sophia_value": live_vals[field],
                    # extras come from their own explicit regexes, so a hit
                    # there is confident even without the requirements sentence
                    "confident": ((bool(entry.get("confident")) and field in entry["counts"])
                                  or field in entry.get("extras", {}))
                                 and field not in entry.get("ambiguous_fields", []),
                    "url": entry["url"],
                    "evidence": entry.get("evidence", ""),
                })

    matched_slugs = set(matches.values())
    new = [s for s in live if s not in matched_slugs]
    return findings, matches, new, removed, slug_col, name_col


def apply_corrections(local_rows, fieldnames, findings, matches, live, slug_col):
    """Rewrite rows in memory. Returns (fieldnames, applied) — confident only."""
    if not slug_col:
        slug_col = "sophia_slug"
        fieldnames = list(fieldnames) + [slug_col]
    applied = []
    for idx, slug in matches.items():
        local_rows[idx].setdefault(slug_col, "")
        if local_rows[idx][slug_col] != slug:
            local_rows[idx][slug_col] = slug
            applied.append({"type": "slug", "row": idx})
    lv_col = resolve_col(fieldnames, "last_verified")
    today = datetime.date.today().isoformat()
    for f in findings:
        if not f["confident"]:
            continue
        row = local_rows[f["row_index"]]
        val = f["sophia_value"]
        row[f["column"]] = str(int(val)) if float(val) == int(val) else str(val)
        if lv_col:
            row[lv_col] = today   # this row was just verified against the page
        applied.append({"type": "count", **{k: f[k] for k in
                        ("course_name", "field", "csv_value", "sophia_value", "url")}})
    return fieldnames, applied


def parse_syllabus(text):
    """Course code, ACE id, unit count, and separate-final flag from a syllabus PDF.

    Returns a dict. Missing pieces are blank/None — the caller decides whether
    that is enough to add a row. Unit numbers are read only from the
    competencies section, and only when they are 1..N with no gaps.
    """
    text = text or ""
    code, ace, name = "", "", ""
    m = re.search(r"\b([A-Z]{2,8}\d{3,4})\s*:\s*([^\n(]+)", text)
    if m:
        code = m.group(1)
        name = " ".join(m.group(2).split())
        name = re.sub(r"\s*ACE recommends.*$", "", name, flags=re.I).strip(" -")
    # Standard syllabi say "ACE ID: SOPH-0032". Lab syllabi put the id in
    # parentheses on the recommendation line: "(SOPH-0067)".
    m = re.search(r"ACE ID:\s*(SOPH-\d+)", text, re.I)
    if not m:
        m = re.search(r"\((SOPH-\d+)\)", text, re.I)
    if m:
        ace = m.group(1).upper()
    section = text
    marker = "COURSE COMPETENCIES AND TOPICS"
    if marker in text:
        section = text.split(marker, 1)[1]
    nums = []
    for raw in re.findall(r"(?:^|\n)\s*(\d{1,2})\.\s+\S", section):
        n = int(raw)
        if n not in nums:
            nums.append(n)
    units = None
    if nums and nums == list(range(1, nums[-1] + 1)) and 1 <= nums[-1] <= 12:
        units = nums[-1]
    if re.search(r"\bFinal Milestone\b", text):
        standalone = "Y"
    elif re.search(r"\bMilestones\b", text):
        standalone = "N"
    else:
        standalone = None
    return {
        "course_code": code,
        "ace_id": ace,
        "syllabus_name": name,
        "units": units,
        "standalone_final": standalone,
    }


def display_name(entry, syllabus):
    page = (entry.get("page_name") or "").strip()
    if page and len(page) <= 80 and "sophia" not in page.lower():
        return page
    if syllabus.get("syllabus_name"):
        return syllabus["syllabus_name"]
    return (entry.get("name") or "").strip()


def whole_number(value):
    number = float(value)
    return str(int(number)) if number == int(number) else str(number)


def assess_new_course(slug, entry, syllabus):
    """Return (kind, missing, name). kind is 'standard', 'lab', or None.

    missing is every fact the CSV row needs that this run could not read.
    An empty missing list is the only case that may append a row.
    """
    schema = entry.get("schema")
    kind = "lab" if schema == "lab" else ("standard" if schema == "standard" else None)
    missing = []
    if entry.get("error"):
        missing.append("page fetch")
    if not entry.get("confident"):
        missing.append("requirements sentence")
    if kind is None:
        missing.append("assessment schema")
    counts = entry.get("counts") or {}
    extras = entry.get("extras") or {}
    if "credits" not in extras:
        missing.append("credits")
    if "transfer_partners" not in extras:
        missing.append("transfer_partners")
    if "pass_threshold" not in extras:
        missing.append("pass_threshold")
    if not syllabus.get("course_code"):
        missing.append("course_code")
    if not syllabus.get("ace_id"):
        missing.append("ace_id")
    if not syllabus.get("units"):
        missing.append("units")
    if kind == "standard" and not syllabus.get("standalone_final"):
        missing.append("standalone_final")
    if kind == "standard" and not CATEGORY_LABELS.get(entry.get("category_slug") or ""):
        missing.append("category")
    needed = (("lessons", "activities", "touchstones") if kind == "lab"
              else ("challenges", "milestones", "touchstones"))
    if kind:
        for field in needed:
            if field not in counts:
                missing.append(field)
    if not display_name(entry, syllabus):
        missing.append("course_name")
    # de-dupe, keep order
    seen = set()
    missing = [m for m in missing if not (m in seen or seen.add(m))]
    return kind, missing, display_name(entry, syllabus)


def row_for_new_course(slug, entry, syllabus, kind, name, fieldnames):
    counts = entry.get("counts") or {}
    extras = entry.get("extras") or {}
    today = datetime.date.today().isoformat()
    values = {
        "course_code": syllabus["course_code"],
        "ace_id": syllabus["ace_id"],
        "course_name": name,
        "last_verified": today,
        "credits": whole_number(extras["credits"]),
        "retired": "N",
        "units": str(syllabus["units"]),
        "touchstones": str(counts.get("touchstones", 0)),
        "pass_threshold": str(extras["pass_threshold"]),
        "transfer_partners": str(extras["transfer_partners"]),
        "sophia_slug": slug,
    }
    if kind == "standard":
        values.update({
            "category": CATEGORY_LABELS[entry["category_slug"]],
            "challenges": str(counts.get("challenges", 0)),
            "knowledge_checks": str(counts.get("knowledge_checks", 0)),
            "milestones": str(counts.get("milestones", 0)),
            "standalone_final": syllabus["standalone_final"],
        })
    else:
        values.update({
            "lessons": str(counts.get("lessons", 0)),
            "activities": str(counts.get("activities", 0)),
        })
    return {key: values.get(key, "") for key in fieldnames}


def append_csv_row(path, fieldnames, row):
    needs_nl = False
    if os.path.exists(path) and os.path.getsize(path):
        with open(path, "rb") as fh:
            fh.seek(-1, os.SEEK_END)
            needs_nl = fh.read(1) not in (b"\n", b"\r")
    with open(path, "a", newline="", encoding="utf-8") as fh:
        if needs_nl:
            fh.write("\n")
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n",
                                extrasaction="ignore")
        writer.writerow(row)


def fetch_syllabus_text(session, url):
    from io import BytesIO
    try:
        from pypdf import PdfReader
    except ImportError:
        raise RuntimeError("pypdf is not installed")
    pdf = get(session, url).content
    if not pdf.startswith(b"%PDF"):
        raise RuntimeError("syllabus URL did not return a PDF")
    reader = PdfReader(BytesIO(pdf))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def dataset_for(datasets, kind):
    for ds in datasets:
        fields = ds["fieldnames"]
        if kind == "lab" and "lessons" in fields:
            return ds
        if kind == "standard" and "challenges" in fields:
            return ds
    return None


def known_ids(datasets):
    aces, slugs, names = set(), set(), set()
    for ds in datasets:
        for row in ds["rows"]:
            if row.get("ace_id"):
                aces.add(row["ace_id"].strip())
            if row.get("sophia_slug"):
                slugs.add(row["sophia_slug"].strip())
            if row.get("course_name"):
                names.add(norm(row["course_name"]))
    return aces, slugs, names


def add_new_courses(datasets, new_slugs, live, offline):
    """Append CSV rows for new courses whose facts all parsed.

    Returns (added, undetermined). added items carry the row that was written.
    Undetermined items are the ones a human still has to resolve; nothing was
    written for them. offline skips the syllabus download and reports that.
    """
    added, undetermined = [], []
    if not new_slugs:
        return added, undetermined
    session = None
    if not offline:
        session = requests.Session()
        session.headers["User-Agent"] = UA
    aces, slugs, names = known_ids(datasets)
    for slug in new_slugs:
        entry = live.get(slug) or {}
        syllabus = {}
        syllabus_error = ""
        if offline:
            syllabus_error = "offline run does not download syllabi"
        elif entry.get("error"):
            syllabus_error = ""
        elif not entry.get("syllabus_url"):
            syllabus_error = "no syllabus link on the page"
        else:
            try:
                time.sleep(DELAY)
                syllabus = parse_syllabus(fetch_syllabus_text(session, entry["syllabus_url"]))
            except Exception as e:
                syllabus_error = str(e)
        kind, missing, name = assess_new_course(slug, entry, syllabus)
        if syllabus_error and "course_code" in missing:
            missing = missing + [syllabus_error]
        if slug in slugs:
            continue
        if syllabus.get("ace_id") and syllabus["ace_id"] in aces:
            undetermined.append({
                "slug": slug, "name": name or slug, "url": entry.get("url", ""),
                "missing": [f"ACE id {syllabus['ace_id']} is already on a different row"],
            })
            continue
        if name and norm(name) in names:
            undetermined.append({
                "slug": slug, "name": name, "url": entry.get("url", ""),
                "missing": ["a row with this course name already exists under another slug"],
            })
            continue
        if missing or kind is None:
            undetermined.append({
                "slug": slug,
                "name": name or entry.get("name") or slug,
                "url": entry.get("url", ""),
                "syllabus_url": entry.get("syllabus_url", ""),
                "missing": missing or ["assessment schema"],
            })
            continue
        ds = dataset_for(datasets, kind)
        if ds is None:
            undetermined.append({
                "slug": slug, "name": name, "url": entry.get("url", ""),
                "missing": ["no CSV loaded for this course type"],
            })
            continue
        row = row_for_new_course(slug, entry, syllabus, kind, name, ds["fieldnames"])
        append_csv_row(ds["path"], ds["fieldnames"], row)
        ds["rows"].append(row)
        aces.add(row["ace_id"])
        slugs.add(slug)
        names.add(norm(name))
        added.append({
            "slug": slug,
            "name": name,
            "kind": kind,
            "url": entry.get("url", ""),
            "course_code": row["course_code"],
            "ace_id": row["ace_id"],
            "credits": row["credits"],
            "counts": entry.get("counts") or {},
            "evidence": entry.get("evidence", ""),
        })
        print(f"added {kind} course {name} ({row['course_code']} / {row['ace_id']})")
    return added, undetermined


def log_course_events(log, today, new_courses, removed, live, prev_live):
    """Append course_added / course_removed entries to the public changelog.

    Guarded against transient catalog hiccups. A course is logged as ADDED only
    on its first sighting (absent from the previous run's snapshot), and as
    REMOVED only when it is missing from the previous snapshot too — i.e. two
    consecutive misses. One flaky catalog scrape must never publish the claim
    that Sophia dropped a course."""
    already = {(e.get("course"), e.get("type")) for e in log if e.get("type")}
    for slug in new_courses:
        if slug in prev_live:
            continue
        entry = live.get(slug) or {}
        if "error" in entry:
            continue
        name = entry.get("name") or slug.replace("-", " ").title()
        if (name, "course_added") in already:
            continue
        already.add((name, "course_added"))
        c = entry.get("counts") or {}
        note = ", ".join(f"{c[k]} {k}" for k in
                         ("challenges", "milestones", "touchstones") if c.get(k))
        log.append({"date": today, "course": name, "type": "course_added",
                    "note": note, "source": entry.get("url", "")})
    prev_names = {norm(e.get("name", s)) for s, e in prev_live.items()}
    for name in removed:
        if norm(name) in prev_names:
            continue
        if (name, "course_removed") in already:
            continue
        already.add((name, "course_removed"))
        log.append({"date": today, "course": name, "type": "course_removed",
                    "note": "", "source": ""})


def write_report(path, findings, new, removed, live, n_weak_pages, proposed,
                 added=None, undetermined=None):
    today = datetime.date.today().isoformat()
    added = added or []
    undetermined = undetermined or []
    conf = [f for f in findings if f["confident"]]
    weak = [f for f in findings if not f["confident"]]
    lines = [f"## Sophia verification — {today}", ""]
    if not (findings or new or removed or n_weak_pages or added or undetermined):
        lines.append("All checked fields agree with Sophia's public pages. ✅")

    if conf:
        verb = "Corrections applied in this PR" if proposed else "High-confidence mismatches"
        lines += [f"### {verb} ({len(conf)})", "",
                  "| Course | Field | CSV | Sophia | Source |", "|---|---|---|---|---|"]
        for f in conf:
            lines.append(f"| {f['course_name']} | {f['field']} | {f['csv_value'] or '—'} "
                         f"| **{f['sophia_value']}** | [page]({f['url']}) |")
        lines += ["", "<details><summary>Evidence sentences</summary>", ""]
        for f in conf:
            lines.append(f"- **{f['course_name']}**: “{f['evidence']}”")
        lines += ["", "</details>", ""]

    if weak:
        lines += [f"### ⚠️ Needs human review — weak parses, NOT auto-applied ({len(weak)})", ""]
        for f in weak:
            lines.append(f"- **{f['course_name']}** `{f['field']}`: CSV={f['csv_value'] or '—'} "
                         f"vs parsed={f['sophia_value']} — [check the page]({f['url']})")
        lines.append("")
    if added:
        lines += [f"### New courses added in this pull request ({len(added)})", "",
                  "Each row was filled only from the public course page and its syllabus PDF. "
                  "Merge to publish the course, its page, and the sitemap entry.",
                  "",
                  "| Course | Code | ACE | Kind | Source |",
                  "|---|---|---|---|---|"]
        for a in added:
            lines.append(f"| {a['name']} | {a['course_code']} | {a['ace_id']} | {a['kind']} | [page]({a['url']}) |")
        lines += ["", "<details><summary>Evidence sentences</summary>", ""]
        for a in added:
            lines.append(f"- **{a['name']}**: “{a['evidence']}”")
        lines += ["", "</details>", ""]
    if undetermined:
        lines += [f"### Could not add — the page did not determine every field ({len(undetermined)})", "",
                  "These courses are on Sophia and not in the CSV. No row was written, "
                  "because a blank or a guess would ship. The missing pieces are listed.",
                  ""]
        for item in undetermined:
            bits = ", ".join(item.get("missing") or [])
            url = item.get("url") or ""
            link = f"[{item['name']}]({url})" if url else item["name"]
            lines.append(f"- {link} (`{item['slug']}`) — missing: {bits}")
        lines.append("")
    elif new:
        lines += [f"### 🆕 On Sophia but not in the CSV ({len(new)})", ""]
        for s in new:
            e = live[s]
            lines.append(f"- [{e.get('name', s)}]({e['url']}) — parsed: {e.get('counts', {})}")
        lines.append("")
    if removed:
        lines += [f"### 🗑️ In the CSV but not found in Sophia's catalog ({len(removed)})", ""]
        lines += [f"- {n}" for n in removed] + [""]
    errs = {s: e for s, e in live.items() if "error" in e}
    if errs:
        lines += [f"### Fetch errors ({len(errs)})", ""]
        lines += [f"- {s}: `{e['error']}`" for s, e in errs.items()] + [""]

    lines += ["---",
              f"_Checked {len(live)} live course pages; "
              f"{n_weak_pages} page(s) lacked an explicit requirements sentence. "
              "A new course is added only when the requirements sentence and the syllabus "
              "PDF both yield every field the CSV needs. Removals are never auto-applied. "
              "Weak parses are never auto-applied._"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def sync_public_snapshot(courses_csv, labs_csv, snapshot_path):
    """Rewrite data/snapshot.json from the CSVs when course rows differ.

    The site falls back to this file when a CSV fetch fails. It used to be a
    hand export that drifted from the CSVs. Ratings (community hours) are not
    in the CSVs, so an existing ratings array is kept. Returns True if the
    file was written.
    """
    def rows(path):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            return list(reader)

    courses = rows(courses_csv)
    labs = rows(labs_csv) if labs_csv and os.path.exists(labs_csv) else []
    ratings = []
    prev = {}
    if os.path.exists(snapshot_path):
        try:
            with open(snapshot_path, encoding="utf-8") as fh:
                prev = json.load(fh)
            ratings = prev.get("ratings") or []
        except Exception:
            ratings = []
    if (prev.get("courses") == courses and prev.get("labs") == labs
            and (prev.get("ratings") or []) == ratings):
        return False
    snap = {
        "generated": datetime.date.today().isoformat(),
        "courses": courses,
        "labs": labs,
        "ratings": ratings,
    }
    os.makedirs(os.path.dirname(snapshot_path) or ".", exist_ok=True)
    with open(snapshot_path, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, indent=1)
        fh.write("\n")
    print(f"snapshot refreshed -> {snapshot_path}")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/courses.csv")
    ap.add_argument("--labs-csv", default="",
                    help="optional second CSV for lab courses (lessons/activities schema)")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--propose", action="store_true",
                    help="rewrite --csv with confident corrections + slugs")
    ap.add_argument("--offline", action="store_true",
                    help="reuse saved snapshot instead of hitting the network")
    ap.add_argument("--sync-snapshot", action="store_true",
                    help="rewrite data/snapshot.json from the CSVs and exit")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if args.sync_snapshot:
        labs = args.labs_csv or os.path.join(args.outdir, "data", "labs.csv")
        sync_public_snapshot(
            args.csv, labs, os.path.join(args.outdir, "data", "snapshot.json"))
        return
    if args.limit and args.propose:
        sys.exit("--limit is for smoke tests; refusing to --propose from a "
                 "partial scrape (unfetched courses would look 'removed').")

    snap_path = os.path.join(args.outdir, "state", "live_snapshot.json")
    report_path = os.path.join(args.outdir, "reports", "report.md")
    disc_path = os.path.join(args.outdir, "reports", "discrepancies.csv")
    changelog_path = os.path.join(args.outdir, "data", "changelog.json")

    hash_path = os.path.join(args.outdir, "state", "report_hash.txt")

    def emit(outcome, n_conf=0, n_review=0, report_changed=True, n_new=0):
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(f"outcome={outcome}\nn_confident={n_conf}\n"
                         f"n_review={n_review}\nn_new={n_new}\n"
                         f"report_changed={'true' if report_changed else 'false'}\n")
        print(f"\noutcome={outcome} confident={n_conf} review={n_review} "
              f"new={n_new} report_changed={report_changed}")

    def report_hash_changed():
        """True if the report body (minus the dated header) differs from last
        run's. Lets CI skip re-alarming daily about the same persistent finding.
        The hash file must be committed for this to work across CI runs."""
        import hashlib
        with open(report_path, encoding="utf-8") as fh:
            body = "\n".join(fh.read().splitlines()[1:])
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        prev = None
        if os.path.exists(hash_path):
            with open(hash_path, encoding="utf-8") as fh:
                prev = fh.read().strip()
        with open(hash_path, "w", encoding="utf-8") as fh:
            fh.write(digest + "\n")
        return digest != prev

    datasets = []
    for path in [args.csv] + ([args.labs_csv] if args.labs_csv else []):
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            datasets.append({"path": path,
                             "fieldnames": list(reader.fieldnames or []),
                             "rows": list(reader)})
        print(f"local rows ({path}): {len(datasets[-1]['rows'])}")

    # Previous run's snapshot, read before this run overwrites it. In --offline
    # mode `live` IS that snapshot, so there is no "previous" to compare with
    # and it must stay empty or every guard below would suppress everything.
    prev_live = {}
    if not args.offline and os.path.exists(snap_path):
        try:
            with open(snap_path, encoding="utf-8") as fh:
                prev_live = json.load(fh)
        except Exception:
            prev_live = {}

    if args.offline:
        with open(snap_path, encoding="utf-8") as fh:
            live = json.load(fh)
        print(f"loaded {len(live)} courses from snapshot")
    else:
        live, fatal = fetch_all(args.limit)
        if live:
            os.makedirs(os.path.dirname(snap_path), exist_ok=True)
            with open(snap_path, "w", encoding="utf-8") as fh:
                json.dump(live, fh, indent=1)
        if fatal:
            os.makedirs(os.path.dirname(report_path), exist_ok=True)
            with open(report_path, "w", encoding="utf-8") as fh:
                fh.write(f"## 🚨 Verification pipeline broken\n\n{fatal}\n")
            emit("broken")
            sys.exit(2)

    findings, removed, all_matched = [], [], set()
    for ds in datasets:
        f, matches, _, rem, slug_col, _ = diff(ds["rows"], ds["fieldnames"], live)
        ds["findings"], ds["matches"], ds["slug_col"] = f, matches, slug_col
        findings += f
        removed += rem
        all_matched |= set(matches.values())
    # "new on Sophia" only counts courses missing from EVERY local file
    new_courses = [s for s in live if s not in all_matched]
    n_weak_pages = sum(1 for e in live.values()
                       if "error" not in e and not e.get("confident"))

    os.makedirs(os.path.dirname(disc_path), exist_ok=True)
    with open(disc_path, "w", newline="", encoding="utf-8") as fh:
        cols = ["course_name", "slug", "field", "csv_value", "sophia_value",
                "confident", "url", "evidence"]
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore",
                           lineterminator="\n")
        w.writeheader()
        w.writerows(findings)

    proposed = False
    count_changes = []
    added, undetermined = [], []
    if args.propose:
        for ds in datasets:
            fieldnames, applied = apply_corrections(
                ds["rows"], ds["fieldnames"], ds["findings"], ds["matches"],
                live, ds["slug_col"])
            if not applied:
                continue
            proposed = True
            with open(ds["path"], "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
                w.writeheader()
                w.writerows(ds["rows"])
            count_changes += [a for a in applied if a["type"] == "count"]
        # New courses are a separate write: append, so a correction rewrite
        # above cannot drop a row this run just added.
        added, undetermined = add_new_courses(
            datasets, new_courses, live, offline=args.offline)
        if added:
            proposed = True
    # Changelog is written on EVERY run, not just correction runs: a day with
    # zero count changes but a new course on Sophia still needs to reach the
    # site so it can flag the missing row.
    log = []
    if os.path.exists(changelog_path):
        try:
            with open(changelog_path, encoding="utf-8") as fh:
                log = json.load(fh)
        except Exception:
            log = []
    before = len(log)
    today = datetime.date.today().isoformat()
    for a in count_changes:
        log.append({"date": today, "course": a["course_name"],
                    "field": a["field"], "old": a["csv_value"],
                    "new": a["sophia_value"], "source": a["url"]})
    # Only courses this run actually appended. Removals stay in the report;
    # a catalog miss is not proof enough to tell the site a course is gone.
    # prev_live is ignored here ({}) so a course noticed yesterday and added
    # today still gets its changelog line. The "already logged" guard inside
    # log_course_events stops a second line for the same name.
    log_course_events(log, today, [a["slug"] for a in added], [], live, {})
    if len(log) != before:
        os.makedirs(os.path.dirname(changelog_path), exist_ok=True)
        with open(changelog_path, "w", encoding="utf-8") as fh:
            json.dump(log, fh, indent=1)
        print(f"changelog: +{len(log) - before} entr(y/ies)")

    # With --propose, unresolved new courses are `undetermined` (and `new`
    # would repeat them). Without it, nothing was added, so list every new slug.
    report_new = [] if args.propose else new_courses
    write_report(report_path, findings, report_new, removed, live, n_weak_pages,
                 proposed, added=added, undetermined=undetermined if args.propose else [])

    n_conf = sum(1 for f in findings if f["confident"])
    n_unresolved_new = len(undetermined) if args.propose else len(new_courses)
    n_review = (len(findings) - n_conf) + n_unresolved_new + len(removed) + n_weak_pages
    changed = report_hash_changed()
    if proposed or (n_conf and not args.propose):
        emit("changes", n_conf, n_review, changed, n_new=len(added))
    elif n_review:
        emit("review_only", n_conf, n_review, changed, n_new=0)
    else:
        emit("clean", report_changed=changed, n_new=0)

    print(f"report -> {report_path}")

    # Keep the site's offline fallback aligned with the CSVs this run just
    # checked. No-op when the rows already match, so a clean day doesn't
    # rewrite the file.
    labs_path = args.labs_csv or os.path.join(args.outdir, "data", "labs.csv")
    sync_public_snapshot(
        args.csv, labs_path, os.path.join(args.outdir, "data", "snapshot.json"))


if __name__ == "__main__":
    main()
