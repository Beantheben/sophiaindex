"""Community hour medians from the published Google Sheet, cached in data/ratings.csv.

Hours are never invented. A missing row or n=0 means no reports yet.
"""

import csv
import os
import urllib.request

SHEET = (
    "https://docs.google.com/spreadsheets/d/e/"
    "2PACX-1vQWk2WkdOm6rwGEu85ROKxZ_hd6q8UJpKU-zvIht4X4m2jQeHs48BvSMkuu6pD3jeTeQkvErHSXImA1/"
    "pub?single=true&output=csv&gid=170033960"
)


def _parse(text):
    rows = list(csv.DictReader(text.splitlines()))
    out = {}
    for row in rows:
        name = (row.get("course_name") or "").strip()
        if not name:
            continue
        try:
            n = int(float(row.get("n") or 0))
        except ValueError:
            n = 0
        hours = None
        diff = None
        try:
            if (row.get("median_hours") or "").strip():
                hours = float(row["median_hours"])
        except ValueError:
            hours = None
        try:
            if (row.get("median_difficulty") or "").strip():
                diff = float(row["median_difficulty"])
        except ValueError:
            diff = None
        out[name] = {"h": hours, "d": diff, "n": n, "course_name": name}
    return out


def load_cached(root):
    path = os.path.join(root, "data", "ratings.csv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return _parse(fh.read())


def fetch_live():
    req = urllib.request.Request(SHEET, headers={"User-Agent": "sophiaindex-generator"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8")
    return text, _parse(text)


def write_cache(root, text):
    path = os.path.join(root, "data", "ratings.csv")
    prev = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            prev = fh.read()
    if prev != text:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")


def load_ratings(root, fetch=True):
    if fetch:
        try:
            text, parsed = fetch_live()
            if parsed:
                write_cache(root, text)
                return parsed
        except Exception as exc:
            print(f"ratings fetch failed ({exc}); using cache if present")
    return load_cached(root)


def hours_label(rating):
    if not rating or rating.get("n", 0) < 1 or rating.get("h") is None:
        return "no reports yet"
    n = rating["n"]
    hours = rating["h"]
    hours_txt = str(int(hours)) if float(hours).is_integer() else str(hours)
    if n == 1:
        extra = "1 report, early estimate"
    elif n < 3:
        extra = f"n={n}, early estimate"
    else:
        extra = f"n={n}"
    return f"{hours_txt}h median ({extra})"
