#!/usr/bin/env python3
"""
collect_partners.py — Save Sophia's public partner-school transfer lists.

What Sophia publishes (checked 2026-12-08):

  * https://www.sophia.org/find-your-school/ searches
    .../tranfer-credit-search.schoolsearch.json?search=
    An empty search returns every partner school and every other
    "transfer institution" (Sophia calls the second group advocates).
  * Each partner has a page on its own subdomain (https://snhu.sophia.org/)
    with two server-rendered tables: courses that transfer, with the
    school's equivalency, and "Sophia Courses Without Transfer Equivalency".
  * A partner subdomain that redirects to /disabled and says "This program
    is no longer active" is an ended program, not a transient parse failure.
    The previous course list is not kept, and the dead URL is not stored.
  * A course page's "See Partners" modal
    (/bin/sophia/listofprograms?programId=sophia&slug=...) lists featured
    partners for that course. It is a count-shaped summary, not the
    equivalency table, so this script does not use it as the source.

Non-partner transfer institutions have no per-course list. They are stored
so a lookup can say so, instead of pretending the school is unknown or that
it accepts everything.

The output is deterministic. If the school lists match the file already on
disk, the file is left untouched (the collected date does not bump), so a
daily run does not open an empty pull request.

Usage:
    python3 scripts/collect_partners.py                 # write data/partners.json
    python3 scripts/collect_partners.py --dry-run       # fetch and report, no write
    python3 scripts/collect_partners.py --limit 3       # smoke test
"""

import argparse
import datetime
import json
import os
import re
import sys
import time
from urllib.parse import urlparse

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    sys.exit("Missing deps. Run:  pip install requests beautifulsoup4")

SEARCH_URL = (
    "https://www.sophia.org/content/sophia/en/find-your-school/"
    "jcr:content/root/responsivegrid/transfer_credit_sear/"
    "tranfer-credit-search.schoolsearch.json"
)
UA = "sophiaindex-verifier/1.0 (+https://sophiaindex.org; contact sophiaindexinfo@gmail.com)"
DELAY = 1.0
TIMEOUT = (10, 60)
RETRIES = 4
BACKOFF = 4
# A directory fetch that fails, or a partner-page failure rate above this,
# must not replace a good file with a partial one.
MAX_FAIL_FRAC = 0.2
MARKER = "Sophia Courses Without Transfer Equivalency"
SKIP_TITLES = {
    "sophia course",
    "ace® id",
    "ace id",
    "semester credits",
    "credits",
    "reviews",
    "rating",
    "category",
}


def get(session, url, allow_http_error=False):
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            r = session.get(url, timeout=TIMEOUT)
        except requests.RequestException as e:
            last = e
        else:
            if r.status_code < 400:
                return r
            # Partner pages that have been shut down redirect to /disabled
            # and then return 404. The caller needs that body, not an exception.
            if allow_http_error and r.status_code < 500 and r.status_code != 429:
                return r
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()
            last = requests.HTTPError(f"{r.status_code} {url}", response=r)
        if attempt < RETRIES:
            wait = BACKOFF * (2 ** (attempt - 1))
            print(f"       retry {attempt}/{RETRIES - 1} in {wait}s — {last}")
            time.sleep(wait)
    raise last


INACTIVE_MARK = "this program is no longer active"


def https_sophia_url(url):
    """Directory rows still publish a few partner links as http://.

    Those hosts redirect to HTTPS. Store the HTTPS form so course pages
    do not send visitors through an extra hop.
    """
    url = (url or "").strip()
    if url.startswith("http://") and ".sophia.org" in url.lower():
        return "https://" + url[len("http://"):]
    return url


def program_inactive(response):
    """True when Sophia has shut the partner program down.

    A timeout or an unexplained 404 is not enough: those still keep the
    previous list. The disabled landing page is explicit.
    """
    if response is None:
        return False
    final = (response.url or "").lower()
    text = (response.text or "").lower()
    if "/disabled" in final:
        return True
    if INACTIVE_MARK in text:
        return True
    return False


def slugify(name):
    s = name.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "school"


def school_slug(name, url):
    host = urlparse(url or "").netloc.lower()
    if host.endswith(".sophia.org") and host != "www.sophia.org":
        sub = host.split(".")[0]
        if sub and sub not in ("www", "app"):
            return sub
    return slugify(name)


def clean(text):
    return " ".join((text or "").replace("\xa0", " ").split())


def course_cell(tr):
    """The cell that names the Sophia course, across the page templates.

    Most partner pages use td.course-title-cell (sometimes a link, sometimes a
    span). Torrens uses a plain cell whose data-title is "Sophia Course".
    """
    cell = tr.select_one("td.course-title-cell")
    if cell is not None:
        return cell
    for td in tr.find_all("td"):
        if clean(td.get("data-title") or "").lower() == "sophia course":
            return td
    return None


def parse_rows(html):
    """Course rows in one half of a partner page. Category banner rows are skipped."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    seen = {}
    for tr in soup.find_all("tr"):
        classes = " ".join(tr.get("class") or [])
        if "equivalence-table-category-row" in classes or classes.strip() == "category":
            continue
        cell = course_cell(tr)
        if cell is None:
            continue
        name = clean(cell.get_text(" "))
        name = re.sub(r"\s*/\s*This course has audio narration\.?\s*$", "", name).strip()
        if not name or len(name) > 120:
            continue
        ace = ""
        credits = ""
        equiv = ""
        category = ""
        for td in tr.find_all("td"):
            label = clean(td.get("data-title") or "").lower()
            text = clean(td.get_text(" "))
            if not label or label == "sophia course":
                continue
            if "ace" in label:
                m = re.search(r"SOPH-\d+", text, re.I)
                ace = m.group(0).upper() if m else ace
            elif "credit" in label and "type" in label:
                continue
            elif "credit" in label:
                m = re.search(r"\d+(?:\.\d+)?", text)
                credits = m.group(0) if m else credits
            elif label == "category":
                category = text
            elif label not in SKIP_TITLES:
                # A degree-program cell can span many rows (Torrens). Skip it.
                if td.get("rowspan"):
                    continue
                equiv = text or equiv
        if not ace:
            m = re.search(r"SOPH-\d+", tr.get_text(" "), re.I)
            ace = m.group(0).upper() if m else ""
        key = ace or name.lower()
        if key in seen:
            # Same course under another program: keep every distinct equivalency.
            prev = seen[key]
            if equiv and equiv not in (prev.get("equiv") or ""):
                prev["equiv"] = (prev.get("equiv") + " · " + equiv) if prev.get("equiv") else equiv
            continue
        row = {"name": name}
        if ace:
            row["ace"] = ace
        if equiv:
            row["equiv"] = equiv
        if credits:
            row["credits"] = credits
        if category:
            row["category"] = category
        seen[key] = row
        rows.append(row)
    rows.sort(key=lambda r: (r["name"].lower(), r.get("ace", "")))
    return rows


def parse_partner_page(html):
    """Return accepts/declined, or None if this is not the transfer-table template."""
    # course-title-cell is the usual template. Torrens names the column
    # with data-title and has no such class.
    if ("course-title-cell" not in html
            and 'data-title="Sophia Course"' not in html
            and "data-title='Sophia Course'" not in html):
        return None
    if MARKER in html:
        before, after = html.split(MARKER, 1)
    else:
        before, after = html, ""
    accepts = parse_rows(before)
    declined = parse_rows(after)
    # A repeated table after the heading would otherwise mark an accepted
    # course as declined too. The equivalency table wins.
    accepted_keys = {(row.get("ace") or row["name"].lower()) for row in accepts}
    declined = [row for row in declined
                if (row.get("ace") or row["name"].lower()) not in accepted_keys]
    if not accepts and not declined:
        return None
    return {"accepts": accepts, "declined": declined}


def unique_slug(base, used):
    slug = base
    n = 2
    while slug in used:
        slug = f"{base}-{n}"
        n += 1
    used.add(slug)
    return slug


def directory(session):
    r = get(session, SEARCH_URL + "?search=")
    data = r.json()
    partners = data.get("partners") or []
    others = data.get("non-partners") or []
    if len(partners) < 50:
        raise RuntimeError(
            f"School directory returned only {len(partners)} partners "
            "(expected well over 50). Not replacing partners.json."
        )
    return partners, others


def record_from_directory(raw, partner, used):
    name = clean(raw.get("name") or "")
    url = raw.get("url") or ""
    if url == "null":
        url = ""
    url = https_sophia_url(url)
    state = clean(raw.get("state") or "")
    slug = unique_slug(school_slug(name, url), used)
    rec = {
        "slug": slug,
        "name": name,
        "partner": partner,
    }
    if state:
        rec["state"] = state
    if url:
        rec["url"] = url
    return rec


def lists_signature(schools):
    """Comparable payload. The collected date is not part of it."""
    sig = []
    for s in schools:
        item = {
            "slug": s.get("slug"),
            "name": s.get("name"),
            "partner": bool(s.get("partner")),
            "state": s.get("state") or "",
            "url": s.get("url") or "",
            "parsed": s.get("parsed", True) if s.get("partner") else None,
            "accepts": s.get("accepts") or [],
            "declined": s.get("declined") or [],
        }
        sig.append(item)
    return sig


def load_previous(path):
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def collect(limit=0, dry_run=False, out_path="data/partners.json"):
    session = requests.Session()
    session.headers["User-Agent"] = UA
    print("fetching school directory…")
    partners, others = directory(session)
    print(f"directory: {len(partners)} partners, {len(others)} other institutions")
    if limit:
        partners = partners[:limit]

    prev = load_previous(out_path)
    prev_by_slug = {}
    if prev:
        for s in prev.get("schools") or []:
            prev_by_slug[s.get("slug")] = s

    used = set()
    schools = []
    failed = []
    kept_previous = []
    inactive_programs = []
    for i, raw in enumerate(partners, 1):
        rec = record_from_directory(raw, True, used)
        url = rec.get("url") or ""
        print(f"  [{i:>3}/{len(partners)}] {rec['slug'][:28]:28} {rec['name'][:48]}")
        parsed = None
        inactive = False
        if url:
            try:
                response = get(session, url, allow_http_error=True)
                if program_inactive(response):
                    inactive = True
                    inactive_programs.append(rec["slug"])
                    print("       program is no longer active; dropping the stale list")
                elif response.status_code >= 400:
                    raise requests.HTTPError(
                        f"{response.status_code} {url}", response=response)
                else:
                    parsed = parse_partner_page(response.text)
            except Exception as e:
                print(f"       ERROR {e}")
                failed.append(rec["slug"])
        else:
            failed.append(rec["slug"])
        if inactive:
            # Directory can still list a shut-down program. Do not keep the
            # previous transfer table or the dead School page URL.
            rec["partner"] = False
            rec.pop("url", None)
            rec.pop("parsed", None)
            rec.pop("accepts", None)
            rec.pop("declined", None)
        elif parsed:
            rec["parsed"] = True
            rec["accepts"] = parsed["accepts"]
            rec["declined"] = parsed["declined"]
        else:
            old = prev_by_slug.get(rec["slug"])
            if old and old.get("partner") and old.get("accepts"):
                rec["parsed"] = True
                rec["accepts"] = old.get("accepts") or []
                rec["declined"] = old.get("declined") or []
                kept_previous.append(rec["slug"])
                print("       kept previous list (this fetch did not parse)")
            else:
                rec["parsed"] = False
                rec["accepts"] = []
                rec["declined"] = []
                if rec["slug"] not in failed:
                    failed.append(rec["slug"])
        schools.append(rec)
        if i < len(partners):
            time.sleep(DELAY)

    # A limited smoke test must not publish a file that drops every other school.
    if limit:
        print(f"\n--limit {limit}: not writing {out_path}")
        return {"status": "dry-run", "partners": len(schools), "failed": failed}

    fail_frac = (len(failed) / len(partners)) if partners else 1
    if fail_frac > MAX_FAIL_FRAC:
        print(f"\n{len(failed)}/{len(partners)} partner pages failed. "
              "Refusing to replace partners.json.")
        _write_status(out_path, "failed", failed, kept_previous, inactive_programs)
        return {"status": "failed", "failed": failed}

    for raw in others:
        schools.append(record_from_directory(raw, False, used))
    schools.sort(key=lambda s: (s["name"].lower(), s["slug"]))

    payload_schools = schools
    new_sig = lists_signature(payload_schools)
    old_sig = lists_signature(prev.get("schools") or []) if prev else None
    status = "unchanged" if new_sig == old_sig else "updated"
    collected = (prev or {}).get("collected") or datetime.date.today().isoformat()
    if status == "updated":
        collected = datetime.date.today().isoformat()

    doc = {
        "collected": collected,
        "source": "https://www.sophia.org/find-your-school/",
        "note": (
            "Partner schools are read from each school's public Sophia transfer "
            "page: a course under the equivalency table is listed as accepted, "
            "and a course under “Sophia Courses Without Transfer Equivalency” "
            "is listed as not currently transferring. Other transfer institutions "
            "have no per-course list on Sophia. This is not an evaluation by the "
            "school. Confirm with the registrar before enrolling."
        ),
        "partner_count": sum(1 for s in schools if s["partner"]),
        "other_count": sum(1 for s in schools if not s["partner"]),
        "schools": schools,
    }
    print(f"\nstatus={status} partners={doc['partner_count']} "
          f"others={doc['other_count']} failed={len(failed)} "
          f"kept_previous={len(kept_previous)}")
    _write_status(out_path, status, failed, kept_previous, inactive_programs)
    if dry_run:
        print("dry-run: not writing", out_path)
        return {"status": status, "dry_run": True, "failed": failed}
    if status == "unchanged":
        print("lists match the file on disk; left it untouched")
        return {"status": status, "failed": failed}
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(f"wrote {out_path}")
    return {"status": status, "failed": failed}


def _write_status(out_path, status, failed, kept_previous, inactive_programs=None):
    """A side file the workflow can append to a pull request. Not site data."""
    report_dir = "reports"
    # When --outdir isn't a thing, reports/ sits next to the cwd (repo root).
    os.makedirs(report_dir, exist_ok=True)
    path = os.path.join(report_dir, "partners_status.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"status={status}\n")
        fh.write(f"failed={len(failed)}\n")
        for slug in failed:
            fh.write(f"fail {slug}\n")
        for slug in kept_previous:
            fh.write(f"kept {slug}\n")
        for slug in inactive_programs or []:
            fh.write(f"inactive {slug}\n")
    summary = os.path.join(report_dir, "partners_summary.md")
    with open(summary, "w", encoding="utf-8") as fh:
        fh.write("### Partner school lists\n\n")
        if status == "updated":
            fh.write("Sophia's public transfer pages changed. "
                     "`data/partners.json` is updated in this pull request.\n")
        elif status == "unchanged":
            fh.write("Partner transfer pages match `data/partners.json`.\n")
        else:
            fh.write("Partner collection did not trust this run "
                     f"({len(failed)} page failure(s)). "
                     "The committed file was left as it was.\n")
        if failed:
            fh.write("\nPages that did not parse this run:\n\n")
            for slug in failed:
                fh.write(f"- `{slug}`\n")
        if kept_previous:
            fh.write("\nKept the previous list because this fetch failed:\n\n")
            for slug in kept_previous:
                fh.write(f"- `{slug}`\n")
        if inactive_programs:
            fh.write("\nProgram pages that say they are no longer active. "
                     "The previous course list and dead School page URL were dropped:\n\n")
            for slug in inactive_programs:
                fh.write(f"- `{slug}`\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/partners.json")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch and compare, but do not write partners.json")
    ap.add_argument("--limit", type=int, default=0,
                    help="only fetch this many partner pages (never writes the full file)")
    args = ap.parse_args()
    try:
        result = collect(limit=args.limit, dry_run=args.dry_run, out_path=args.out)
    except Exception as e:
        # A directory failure must not block the course-data pull request.
        # The log and reports/partners_status.txt are the signal.
        print(f"ERROR {e}", file=sys.stderr)
        try:
            _write_status(args.out, "failed", [str(e)], [], [])
        except Exception:
            pass
        sys.exit(0)
    if result.get("status") == "failed" and not args.limit:
        sys.exit(0)


if __name__ == "__main__":
    main()
