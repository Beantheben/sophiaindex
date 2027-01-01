#!/usr/bin/env python3
"""
generate_course_pages.py — Write one static page per course and refresh sitemap.xml.

GitHub Pages serves the repository with no build. This script is the build:
run it whenever data/courses.csv, data/labs.csv, or data/partners.json changes,
and commit the HTML. The daily workflow does that inside the review pull request.

    python3 scripts/generate_course_pages.py
    python3 scripts/generate_course_pages.py --dry-run   # print the plan, write nothing

Pages live at courses/<sophia_slug>/index.html so the public URL is
/courses/<slug>/. A slug that leaves the CSV is deleted here so a retired
URL does not keep serving stale counts.
"""

import argparse
import csv
import datetime
import html
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_pages
import ratings as ratings_mod
import og_images
import pwa_icons

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://sophiaindex.org"
COURSES_DIR = "courses"
SITEMAP = "sitemap.xml"

# Display category -> Sophia catalog path segment. Labs are filed under science.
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

CSP = site_pages.CSP

STATIC_URLS = [
    f"{SITE}/",
    f"{SITE}/privacy.html",
    f"{SITE}/terms.html",
    f"{SITE}/schools/",
    f"{SITE}/no-touchstones/",
    f"{SITE}/report/",
    f"{SITE}/changes/",
]


def norm(s):
    s = (s or "").lower().strip().replace("&", "and").replace("’", "'")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\biii\b", "3", s)
    s = re.sub(r"\bii\b", "2", s)
    s = re.sub(r"\bi\b", "1", s)
    return s.strip()


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def slug_ok(slug):
    return bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug or ""))


def sophia_url(row, kind):
    slug = row["sophia_slug"]
    if kind == "lab":
        section = "science"
    else:
        section = CATEGORY_PATH.get(row.get("category") or "")
    if not section:
        return "https://www.sophia.org/online-courses/all-courses/"
    return f"https://www.sophia.org/online-courses/{section}/{slug}/"


def load_partners(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def match_school(school, row):
    """'accepts', 'declined', or None. ACE id wins; the course name is the fallback."""
    ace = (row.get("ace_id") or "").strip()
    name = norm(row.get("course_name"))

    def hit(items):
        for item in items or []:
            if ace and item.get("ace") == ace:
                return item
            if name and norm(item.get("name")) == name:
                return item
        return None

    found = hit(school.get("accepts"))
    if found:
        return "accepts", found
    found = hit(school.get("declined"))
    if found:
        return "declined", found
    return None, None


def schools_for(row, partners):
    accepts, declined = [], []
    if not partners:
        return accepts, declined
    for school in partners.get("schools") or []:
        if not school.get("partner"):
            continue
        kind, item = match_school(school, row)
        if not kind:
            continue
        entry = {
            "name": school.get("name") or "",
            "state": school.get("state") or "",
            "url": school.get("url") or "",
            "slug": school.get("slug") or "",
            "equiv": (item or {}).get("equiv") or "",
        }
        (accepts if kind == "accepts" else declined).append(entry)
    accepts.sort(key=lambda s: s["name"].lower())
    declined.sort(key=lambda s: s["name"].lower())
    return accepts, declined


def num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def count_phrase(value, singular, plural):
    n = num(value)
    if n is None:
        return f"— {plural}"
    return f"{n} {singular if n == 1 else plural}"


def meta_description(row, kind, n_accept):
    name = row["course_name"]
    code = row.get("course_code") or ""
    credits = row.get("credits") or ""
    partners = row.get("transfer_partners") or ""
    if kind == "lab":
        body = (
            f"{name} ({code}) is a {credits}-credit Sophia lab: "
            f"{count_phrase(row.get('lessons'), 'lesson', 'lessons')}, "
            f"{count_phrase(row.get('activities'), 'activity', 'activities')}, "
            f"{count_phrase(row.get('touchstones'), 'touchstone', 'touchstones')}, no exams."
        )
    else:
        kc = num(row.get("knowledge_checks")) or 0
        kc_bit = f", {count_phrase(kc, 'knowledge check', 'knowledge checks')}" if kc else ""
        body = (
            f"{name} ({code}) is a {credits}-credit Sophia course: "
            f"{count_phrase(row.get('challenges'), 'challenge', 'challenges')}, "
            f"{count_phrase(row.get('touchstones'), 'touchstone', 'touchstones')}, "
            f"{count_phrase(row.get('milestones'), 'milestone', 'milestones')}{kc_bit}."
        )
    school = f" {n_accept} schools list it as accepted."
    confirm = " Confirm with your registrar."
    text = body + school + confirm
    if len(text) <= 160:
        return text
    shorter = body.replace(f" ({code})", "", 1)
    text = shorter + school + confirm
    if len(text) <= 160:
        return text
    text = shorter + school
    if len(text) <= 160:
        return text.strip()
    text = shorter + confirm
    if len(text) <= 160:
        return text.strip()
    return shorter.strip()[:160].rstrip(" ,;.")


_TITLE_CACHE = {}


def page_title(row, kind):
    key = (row.get("sophia_slug"), kind)
    if key in _TITLE_CACHE:
        return _TITLE_CACHE[key]
    name = row["course_name"]
    if kind == "lab":
        detail = f"{count_phrase(row.get('touchstones'), 'touchstone', 'touchstones')}, {count_phrase(row.get('activities'), 'activity', 'activities')}"
        short = count_phrase(row.get("touchstones"), "touchstone", "touchstones")
    else:
        detail = f"{count_phrase(row.get('touchstones'), 'touchstone', 'touchstones')}, {count_phrase(row.get('challenges'), 'challenge', 'challenges')}"
        short = count_phrase(row.get("touchstones"), "touchstone", "touchstones")
    title = site_pages.fit_title([
        f"{name}: {detail} — Sophia Index",
        f"{name}: {short} — Sophia Index",
        f"{name} — Sophia Index",
        name,
    ])
    _TITLE_CACHE[key] = title
    return title


def answer_sentence(row, kind, n_accept):
    name = row["course_name"]
    touch = count_phrase(row.get("touchstones"), "touchstone", "touchstones")
    school = (
        f"{n_accept} partner school"
        f"{'' if n_accept == 1 else 's'} list it as accepted"
    )
    if kind == "lab":
        activities = count_phrase(row.get("activities"), "activity", "activities")
        return f"{name} has {touch} and {activities}; {school}."
    challenges = count_phrase(row.get("challenges"), "challenge", "challenges")
    return f"{name} has {touch} and {challenges}; {school}."


def json_ld(row, kind, url, description, sophia):
    credits = num(row.get("credits"))
    course = {
        "@type": "Course",
        "@id": url + "#course",
        "name": row["course_name"],
        "description": description,
        "url": url,
        "courseCode": row.get("course_code") or None,
        "identifier": row.get("ace_id") or None,
        "provider": {
            "@type": "EducationalOrganization",
            "name": "Sophia Learning",
            "url": "https://www.sophia.org/",
            "sameAs": sophia,
        },
        "publisher": {
            "@type": "Organization",
            "name": "Sophia Index",
            "url": SITE + "/",
            "description": "Unofficial index. Not affiliated with Sophia Learning.",
        },
        "isAccessibleForFree": True,
        "mainEntityOfPage": url,
    }
    if credits is not None:
        course["numberOfCredits"] = credits
    if row.get("category"):
        course["about"] = row["category"]
    course = {k: v for k, v in course.items() if v not in (None, "")}
    graph = [
        {
            "@type": "WebPage",
            "@id": url + "#webpage",
            "url": url,
            "name": page_title(row, kind),
            "description": description,
            "isPartOf": {"@id": SITE + "/#website"},
            "about": {"@id": url + "#course"},
            "inLanguage": "en",
            "breadcrumb": {"@id": url + "#breadcrumb"},
        },
        course,
        {
            "@type": "BreadcrumbList",
            "@id": url + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Sophia Index", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": row["course_name"], "item": url},
            ],
        },
    ]
    return json.dumps({"@context": "https://schema.org", "@graph": graph},
                      ensure_ascii=True, indent=2)


def stat(label, value, extra_class=""):
    classes = "val" + (f" {extra_class}" if extra_class else "")
    shown = "—" if value is None or str(value).strip() == "" else str(value)
    return (
        f'<div class="stat"><span class="lbl">{esc(label)}</span>'
        f'<span class="{classes}">{esc(shown)}</span></div>'
    )


def load_json(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def ace_block(row, ace_doc, verified):
    ace = ((ace_doc or {}).get("courses") or {}).get((row.get("ace_id") or "").strip())
    if not ace or not ace.get("start") or not ace.get("end"):
        return ""
    end = ace["end"]
    soon = ""
    try:
        end_date = datetime.date.fromisoformat(end)
        today = datetime.date.fromisoformat(verified) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", verified or "") else datetime.date.today()
        if 0 <= (end_date - today).days <= 365:
            soon = ' <span class="flag">ACE end date is within 12 months</span>'
    except ValueError:
        soon = ""
    return (
        f'<p class="note">ACE credit recommendation validity: '
        f'<b>{esc(ace["start"])} to {esc(ace["end"])}</b>, from the ACE National Guide.{soon}</p>'
    )


def touchstone_block(row, ts_doc):
    slug = row.get("sophia_slug") or ""
    entry = ((ts_doc or {}).get("courses") or {}).get(slug)
    if not entry:
        return ""
    items = entry.get("items") or []
    if entry.get("status") == "no_touchstones" or not items:
        return ""
    lis = []
    for item in items:
        length = ""
        notes = item.get("length_notes") or []
        if notes:
            length = f'<br><span class="equiv">Syllabus length: {esc("; ".join(notes))}</span>'
        desc = f'<br><span class="equiv">{esc(item.get("description") or "")}</span>' if item.get("description") else ""
        points = f' · {esc(item.get("points"))} points' if item.get("points") is not None else ""
        kind_label = "Touchstone Task" if item.get("kind") == "touchstone_task" else "Touchstone"
        lis.append(
            f'<li><b>{kind_label} {esc(item.get("id") or "")}: {esc(item.get("title") or "")}</b>{points}{length}{desc}</li>'
        )
    return (
        '<section class="schools" id="touchstones"><h2>Touchstone details from the syllabus</h2>'
        '<p class="disclaimer">These titles, points, and descriptions are copied from Sophia’s public syllabus PDF for this course. '
        'Word counts, page counts, or recording lengths appear only when that syllabus states them.</p>'
        f'<ul class="schools">{"".join(lis)}</ul></section>'
    )


def pair_block(row, pairs):
    pair = (pairs or {}).get(row.get("sophia_slug") or "")
    if not pair:
        return ""
    if (row.get("course_name") or "").endswith(" Lab"):
        label = "Lecture course"
    else:
        label = "Lab course"
    return (
        f'<p class="note">{label}: <a href="/courses/{esc(pair["sophia_slug"])}/">{esc(pair["course_name"])}</a>. '
        "Labs are separate 1-credit enrollments. Some schools award a combined credit only when both are completed; "
        "that depends on the school’s published equivalency text.</p>"
    )


def render_page(row, kind, partners, ace_doc=None, ts_doc=None, pairs=None, verified=""):
    slug = row["sophia_slug"]
    url = f"{SITE}/courses/{slug}/"
    accepts, declined = schools_for(row, partners)
    description = meta_description(row, kind, len(accepts))
    title = page_title(row, kind)
    sophia = sophia_url(row, kind)
    collected = (partners or {}).get("collected") or ""
    retired = (row.get("retired") or "").upper() == "Y"
    touchstones = num(row.get("touchstones"))
    ts_class = "zero" if touchstones == 0 else ""

    if kind == "lab":
        thresh = row.get("pass_threshold") or ""
        stats = [
            stat("Credits", row.get("credits") or "—"),
            stat("Units", row.get("units") or "—"),
            stat("Lessons", row.get("lessons") or "—"),
            stat("Activities", row.get("activities") or "—"),
            stat("Touchstones", row.get("touchstones") or "—", ts_class),
            stat("Pass threshold", (thresh + "%") if thresh else "—"),
            stat("Partners on Sophia's page", row.get("transfer_partners") or "—"),
        ]
        structure = (
            "<p class=\"note\">Labs are separate 1-credit, pass/fail enrollments. "
            "They use lessons and activities instead of challenges and milestones, and they have no final exam. "
            "A touchstone is a written or project assignment.</p>"
        )
    else:
        kc = num(row.get("knowledge_checks")) or 0
        stats = [
            stat("Credits", row.get("credits") or "—"),
            stat("Units", row.get("units") or "—"),
            stat("Challenges", row.get("challenges") or "—"),
            stat("Touchstones", row.get("touchstones") or "—", ts_class),
            stat("Milestones", row.get("milestones") or "—"),
            stat("Separate final", row.get("standalone_final") or "—"),
            stat("Pass threshold", (row.get("pass_threshold") or "—") + ("%" if row.get("pass_threshold") else "")),
            stat("Partners on Sophia's page", row.get("transfer_partners") or "—"),
        ]
        if kc:
            stats.insert(5, stat("Knowledge checks", str(kc)))
        structure = (
            "<p class=\"note\">A <b>challenge</b> is a short multiple-choice quiz. "
            "A <b>milestone</b> is a unit exam. A <b>touchstone</b> is written or project work "
            "(the part you cannot speed through). Counts describe the current catalog version.</p>"
        )

    verified_date = row.get("last_verified") or ""
    ids = " · ".join(p for p in [
        row.get("course_code") or "",
        row.get("ace_id") or "",
        row.get("category") or ("Lab" if kind == "lab" else ""),
        ("Last verified " + verified_date) if verified_date else "",
    ] if p)

    if retired:
        banner = '<p class="banner">Sophia no longer lists this course in the public catalog. Counts are the last version this index recorded.</p>'
    else:
        banner = ""

    school_items = []
    for s in accepts:
        where = f" <span class=\"state\">· {esc(s['state'])}</span>" if s["state"] else ""
        equiv = f'<span class="equiv">Transfers as {esc(s["equiv"])}</span>' if s["equiv"] else '<span class="equiv">Accepted — equivalency not printed on the page</span>'
        link = ""
        if s.get("slug"):
            link += f' <a class="ext" href="/schools/{esc(s["slug"])}/">School page</a>'
        if s["url"]:
            link += f' <a class="ext" href="{esc(s["url"])}" rel="noopener nofollow">Sophia transfer page</a>'
        pair = (pairs or {}).get(row.get("sophia_slug") or "")
        flag = ""
        if site_pages.pair_required(s.get("equiv") or "", row.get("course_name") or "", (pair or {}).get("course_name") or ""):
            flag = '<br><span class="flag">Equivalency text indicates lecture and lab together</span>'
        school_items.append(
            f'<li data-name="{esc(s["name"].lower())}"><span class="sn">{esc(s["name"])}</span>{where}'
            f'{link}<br>{equiv}{flag}</li>'
        )
    school_html = "\n".join(school_items) or '<li class="empty">No partner transfer page currently lists this course as accepted.</li>'

    declined_blob = json.dumps(
        [{"name": s["name"], "state": s["state"]} for s in declined],
        ensure_ascii=True,
    ).replace("<", "\\u003c")

    fresh = ""
    if collected:
        fresh = (
            f"School lists were collected from Sophia on {esc(collected)}. "
            "The daily check updates them when a transfer page changes. "
        )
    disclaimer = (
        f"<p class=\"disclaimer\">{fresh}"
        "A school is listed here only when its own Sophia transfer page puts this course in the "
        "equivalency table. The partner number on Sophia's course page is a separate count and "
        "can be higher or lower. "
        f"{len(declined)} partner page"
        f"{'' if len(declined) == 1 else 's'} list this course under "
        "“without transfer equivalency,” which means Sophia does not currently show an established "
        "agreement — the school may still review it. "
        "This is not an official evaluation. Confirm with your registrar before you enroll.</p>"
    )

    ld_graph = json.loads(json_ld(row, kind, url, description, sophia))
    faq = {
        "@type": "FAQPage",
        "@id": url + "#faq",
        "mainEntity": [
            {
                "@type": "Question",
                "name": f"How many touchstones does {row['course_name']} have?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": answer_sentence(row, kind, len(accepts)),
                },
            },
            {
                "@type": "Question",
                "name": "Is Sophia Index an official Sophia Learning page?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "No. Sophia Index is an unofficial student-run index. It is not affiliated with Sophia Learning. Confirm counts and transfer with Sophia and your registrar.",
                },
            },
        ],
    }
    ld_graph["@graph"].append(faq)
    ld = json.dumps(ld_graph, ensure_ascii=True, indent=2)
    og_image = f"{SITE}/og/courses/{slug}.png"
    compare_href = f"/?compare={esc(slug)}"
    correct_href = site_pages.correction_mailto(row["course_name"])
    verified_line = (
        f'<p class="note">Last verified against sophia.org: <b>{esc(verified_date)}</b>.</p>'
        if verified_date else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
{site_pages.THEME_BOOT}
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="theme-color" content="#191A1A">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Sophia Index">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{og_image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<meta name="twitter:image" content="{og_image}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="icon" href="/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="stylesheet" href="/fonts/fonts.css">
<script type="application/ld+json">
{ld}
</script>
<style>
:root,html[data-theme=dark]{{
  --base:#191A1A; --panel:#202222; --panel2:#26292A; --border:#2D2F2F;
  --text:#E8E8E6; --muted:#8D9191; --teal:#20B8CD; --teal-dim:#1A8D9D;
  --amber:#D9A441; --radius:12px;
  --mono:ui-monospace,"SF Mono","Cascadia Code","JetBrains Mono",Menlo,Consolas,monospace;
  --sans:"Inter",system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  --display:"Space Grotesk",var(--sans);
  color-scheme:dark;
}}
html[data-theme=light]{{
  --base:#F4F5F4; --panel:#FFFFFF; --panel2:#EEF0F0; --border:#D5D8D8;
  --text:#1A1C1C; --muted:#4A5151; --teal:#0B6E7C; --teal-dim:#0A5E6A;
  --amber:#8A5A00;
  color-scheme:light;
}}
*{{box-sizing:border-box}}
html{{scroll-padding-top:7.5rem}}
body{{margin:0;background:var(--base);color:var(--text);font:15px/1.5 var(--sans);-webkit-font-smoothing:antialiased}}
a{{color:var(--teal);text-decoration:none}}
a:hover{{text-decoration:underline}}
:focus-visible{{outline:2px solid var(--teal);outline-offset:2px;border-radius:4px}}
@media (prefers-reduced-motion:reduce){{*,*::before,*::after{{animation:none!important;transition:none!important}}}}
.wrap{{max-width:820px;margin:0 auto;padding:0 16px}}
header.site{{position:sticky;top:0;z-index:20;background:var(--base);border-bottom:1px solid var(--border)}}
.hrow{{display:flex;align-items:center;gap:16px;padding:12px 0;flex-wrap:wrap}}
.wordmark{{font-family:var(--display);font-weight:700;font-size:19px;letter-spacing:-.02em;color:var(--text)}}
.wordmark .dot{{color:var(--teal)}}
.wordmark:hover{{text-decoration:none}}
nav{{margin-left:auto;display:flex;gap:14px;font:600 13px var(--sans)}}
nav a,.themebtn{{color:var(--muted);display:inline-flex;align-items:center;min-height:44px;padding:0 4px;background:none;border:0;font:600 13px var(--sans);cursor:pointer}}
nav a:hover,.themebtn:hover{{color:var(--text);text-decoration:none}}
.crumb{{margin:22px 0 0;font:12px var(--mono);color:var(--muted)}}
h1{{margin:8px 0 4px;font-family:var(--display);font-size:30px;letter-spacing:-.03em;line-height:1.15}}
.faq dt{{font-weight:600;margin:10px 0 4px}}
.faq dd{{margin:0 0 8px;color:var(--muted)}}
.ids{{font:12.5px var(--mono);color:var(--muted);margin:0 0 16px}}
.answer{{color:var(--text);font-size:16px;line-height:1.5;margin:0 0 14px}}
.banner{{margin:0 0 14px;padding:10px 14px;border:1px solid var(--amber);border-radius:var(--radius);color:var(--amber);font-size:13.5px}}
.stats{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin:0 0 14px}}
.stat{{background:var(--panel);border:1px solid var(--border);border-radius:var(--radius);padding:10px 12px}}
.stat .lbl{{display:block;color:var(--muted);font:12px var(--sans);letter-spacing:.02em}}
.stat .val{{font:600 18px var(--mono);font-variant-numeric:tabular-nums}}
.stat .val.zero{{color:var(--teal)}}
.note{{color:#c9cbc9;font-size:14.5px;margin:0 0 14px}}
.note b{{color:var(--text)}}
.links{{display:flex;gap:16px;flex-wrap:wrap;margin:0 0 22px;font:600 13.5px var(--sans)}}
.links a{{display:inline-flex;align-items:center;min-height:44px}}
section.schools{{background:var(--panel);border:1px solid var(--border);border-radius:var(--radius);padding:16px 18px 18px;margin-bottom:28px;scroll-margin-top:7.5rem}}
section.schools h2{{margin:0 0 8px;font-size:18px;letter-spacing:-.02em;scroll-margin-top:7.5rem}}
.disclaimer{{color:var(--muted);font-size:13px;line-height:1.5;margin:0 0 12px}}
input[type=search]{{width:100%;background:var(--panel2);border:1px solid var(--border);color:var(--text);font:14px var(--sans);padding:8px 12px;border-radius:999px;margin:0 0 12px;min-height:44px}}
ul.schools{{list-style:none;margin:0;padding:0}}
ul.schools li{{padding:9px 0;border-top:1px solid var(--border);font-size:14px}}
ul.schools li.empty{{color:var(--muted);border-top:none}}
ul.schools .sn{{font-weight:600}}
ul.schools .state,.equiv{{color:var(--muted);font-size:13px}}
ul.schools .ext{{font:600 12px var(--sans);margin-left:8px;white-space:nowrap;display:inline-flex;align-items:center;min-height:44px}}
.flag{{display:inline-block;margin-top:6px;padding:3px 8px;border:1px solid var(--amber);border-radius:999px;color:var(--amber);font:600 12px var(--sans)}}
#school-miss{{display:none;margin:8px 0 0;padding:10px 12px;border:1px solid var(--border);border-radius:10px;color:#c9cbc9;font-size:13.5px}}
#school-miss.show{{display:block}}
footer.site{{padding:10px 0 36px;color:var(--muted);font-size:12.5px;text-align:center}}
footer.site a{{margin:0 6px;display:inline-flex;align-items:center;min-height:44px}}
@media (max-width:760px){{
  header.site{{background:var(--base)}}
  .hrow{{gap:8px;padding:8px 0;flex-wrap:nowrap}}
  nav{{margin-left:auto;flex-wrap:nowrap;overflow-x:auto;gap:8px;-webkit-overflow-scrolling:touch}}
}}
</style>
</head>
<body>
<header class="site">
  <div class="wrap">
    <div class="hrow">
      <a class="wordmark" href="/">sophia<span class="dot">·</span>index</a>
      <nav aria-label="Site">
        <a href="/">All courses</a>
        <a href="/schools/">Schools</a>
        <a href="/no-touchstones/">No touchstones</a>
        <a href="/?view=school">By school</a>
        <button type="button" class="themebtn" id="themeBtn" aria-pressed="false">Light mode</button>
      </nav>
    </div>
  </div>
</header>
<main class="wrap">
  <p class="crumb"><a href="/">Sophia Index</a> · {esc(row["course_name"])}</p>
  <h1>{esc(row["course_name"])}</h1>
  <p class="ids">{esc(ids)}</p>
  {verified_line}
  <p class="answer">{esc(answer_sentence(row, kind, len(accepts)))}</p>
  {banner}
  <div class="stats">
    {''.join(stats)}
  </div>
  {structure}
  {ace_block(row, ace_doc, verified or row.get("last_verified") or "")}
  {pair_block(row, pairs)}
  {touchstone_block(row, ts_doc)}
  <p class="links"><a href="{esc(sophia)}" rel="noopener nofollow">View on Sophia</a><a href="/">Back to the index</a><a href="#schools">Schools that accept it</a><a href="/schools/">Compare schools</a><a href="{compare_href}">Compare this course</a><a href="{correct_href}">Report a correction</a></p>
  <section class="schools" id="faq">
    <h2>Questions about this page</h2>
    <dl class="faq">
      <dt>How many touchstones does {esc(row["course_name"])} have?</dt>
      <dd>{esc(answer_sentence(row, kind, len(accepts)))}</dd>
      <dt>Is Sophia Index an official Sophia Learning page?</dt>
      <dd>No. Sophia Index is an unofficial student-run index. It is not affiliated with Sophia Learning. Confirm counts and transfer with Sophia and your registrar.</dd>
    </dl>
  </section>
  <section class="schools" id="schools">
    <h2>Schools whose transfer page accepts this</h2>
    {disclaimer}
    <input type="search" id="school-q" placeholder="Search these schools…" aria-label="Search schools that accept this course">
    <ul class="schools" id="accept-list">
      {school_html}
    </ul>
    <p id="school-miss" role="status"></p>
  </section>
</main>
<footer class="site">
  <div class="wrap">
    <a href="/changes/">What changed</a>
    <a href="/terms.html">Terms of Use</a>
    <a href="/privacy.html">Privacy Policy</a>
    <div>sophiaindex.org · free, no signup, no ads · not affiliated with Sophia Learning</div>
  </div>
</footer>
<script>{site_pages.THEME_SCRIPT}</script>
<script src="/events.js" defer></script>
<script src="/welcome.js" defer></script>
<script type="application/json" id="declined-schools">{declined_blob}</script>
<script>
(function(){{
"use strict";
var q = document.getElementById("school-q");
var list = document.getElementById("accept-list");
var miss = document.getElementById("school-miss");
var items = [].slice.call(list.querySelectorAll("li[data-name]"));
var declined = [];
try {{ declined = JSON.parse(document.getElementById("declined-schools").textContent || "[]"); }} catch (e) {{}}
function show(text){{ miss.textContent = text; miss.classList.add("show"); }}
function hide(){{ miss.textContent = ""; miss.classList.remove("show"); }}
q.addEventListener("input", function(){{
  var needle = q.value.trim().toLowerCase();
  var n = 0;
  items.forEach(function(li){{
    var on = !needle || li.getAttribute("data-name").indexOf(needle) >= 0;
    li.hidden = !on;
    if (on) n++;
  }});
  if (!needle || n) {{ hide(); return; }}
  var hit = declined.filter(function(s){{ return (s.name || "").toLowerCase().indexOf(needle) >= 0; }});
  if (hit.length) {{
    var name = hit.length === 1 ? hit[0].name : (hit.length + " schools");
    show(name + (hit.length === 1 ? " lists" : " list") + " this course under “without transfer equivalency.” Sophia is not showing an established agreement. The school may still review it — confirm with the registrar.");
  }} else {{
    show("No partner transfer page on this list matches that name. Not being listed is not a rejection: Sophia’s course page counts partners separately, and schools that are not partners have no public course list. Confirm with the registrar.");
  }}
}});
}})();
</script>
<script src="/events.js" defer></script>
<script src="/welcome.js" defer></script>
<script data-goatcounter="https://sophiaidx.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>
</body>
</html>
"""


def write_llms_txt(root, rows, partners, verified):
    courses = [r for r in rows if r.get("_kind") != "lab"]
    labs = [r for r in rows if r.get("_kind") == "lab"]
    zero = [r for r in courses if str(r.get("touchstones") or "") == "0"]
    partner_n = 0
    collected = ""
    if partners:
        partner_n = sum(1 for s in (partners.get("schools") or []) if s.get("partner"))
        collected = partners.get("collected") or ""
    verified = verified or "an unstated date"
    body = "\n".join([
        "# Sophia Index",
        "",
        "> Unofficial index of Sophia Learning courses. Not affiliated with Sophia Learning.",
        "",
        "Sophia Index (https://sophiaindex.org) lists challenge, milestone, touchstone, and credit counts for Sophia Learning courses, plus community-reported hours. It is independent and not affiliated with, endorsed by, or sponsored by Sophia Learning, LLC or Strategic Education, Inc.",
        "",
        f"Last verified against sophia.org: {verified}.",
        "",
        "## Key pages",
        "",
        "- Home / course table and planner: https://sophiaindex.org/",
        "- Partner school pages and comparison: https://sophiaindex.org/schools/",
        "- Courses with no touchstones: https://sophiaindex.org/no-touchstones/",
        "- Course pages: https://sophiaindex.org/courses/<slug>/ (example: https://sophiaindex.org/courses/business-law/)",
        "- School pages: https://sophiaindex.org/schools/<slug>/ (example: https://sophiaindex.org/schools/snhu/)",
        "- Planner: https://sophiaindex.org/?view=plan",
        "- Report your hours: https://sophiaindex.org/report/",
        "- What changed: https://sophiaindex.org/changes/",
        "- Changes feed: https://sophiaindex.org/changes/feed.xml",
        "- Privacy: https://sophiaindex.org/privacy.html",
        "- Terms: https://sophiaindex.org/terms.html",
        "",
        "## Current catalog snapshot",
        "",
        f"- {len(courses)} standard courses and {len(labs)} labs in this index.",
        f"- {len(zero)} current standard courses have 0 touchstones.",
        f"- {partner_n} partner schools publish a Sophia transfer list"
        + (f", collected {collected}." if collected else "."),
        "",
        "## Data sources",
        "",
        "- Course counts: Sophia's public catalog and course pages, stored in data/courses.csv and data/labs.csv.",
        "- ACE recommendation dates: ACE's public National Guide.",
        "- Touchstone titles and descriptions: Sophia's public syllabus PDFs.",
        "- School acceptance lists: each partner school's public Sophia transfer page.",
        "- Community hours and difficulty: a published Google Sheet fed by the Report your hours form (tab columns course_name, median_hours, median_difficulty, n).",
        "",
        "## Optional",
        "",
        "- Sitemap: https://sophiaindex.org/sitemap.xml",
        "",
    ])
    path = os.path.join(root, "llms.txt")
    prev = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            prev = fh.read()
    if prev != body:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)


def sitemap(rows, school_slugs=None, collected=""):
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc in STATIC_URLS:
        lines.append("  <url>")
        lines.append(f"    <loc>{loc}</loc>")
        lines.append("  </url>")
    for row in rows:
        slug = row["sophia_slug"]
        lines.append("  <url>")
        lines.append(f"    <loc>{SITE}/courses/{slug}/</loc>")
        verified = row.get("last_verified") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", verified):
            lines.append(f"    <lastmod>{verified}</lastmod>")
        lines.append("  </url>")
    for slug in school_slugs or []:
        lines.append("  <url>")
        lines.append(f"    <loc>{SITE}/schools/{slug}/</loc>")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", collected or ""):
            lines.append(f"    <lastmod>{collected}</lastmod>")
        lines.append("  </url>")
    lines.append("</urlset>")
    lines.append("")
    return "\n".join(lines)


def load_rows(root):
    courses = read_csv(os.path.join(root, "data", "courses.csv"))
    labs = read_csv(os.path.join(root, "data", "labs.csv"))
    rows = []
    seen = set()
    for row, kind in [(r, "course") for r in courses] + [(r, "lab") for r in labs]:
        slug = (row.get("sophia_slug") or "").strip()
        if not slug_ok(slug):
            raise SystemExit(f"Refusing slug {slug!r} on {row.get('course_name')}")
        if slug in seen:
            raise SystemExit(f"Duplicate sophia_slug {slug}")
        seen.add(slug)
        row = dict(row)
        row["_kind"] = kind
        rows.append(row)
    rows.sort(key=lambda r: r["sophia_slug"])
    return rows


def generate(root, dry_run=False):
    os.chdir(root)
    rows = load_rows(root)
    partners = load_partners(os.path.join(root, "data", "partners.json"))
    ace_doc = load_json(os.path.join(root, "data", "ace.json"))
    ts_doc = load_json(os.path.join(root, "data", "touchstones.json"))
    verified = ""
    verified_path = os.path.join(root, "data", "verified.txt")
    if os.path.exists(verified_path):
        with open(verified_path, encoding="utf-8") as fh:
            verified = fh.read().strip()
    _TITLE_CACHE.clear()
    site_pages.USED_TITLES.clear()
    site_pages.USED_TITLES.update({
        "Sophia Index — every Sophia course, counted",
        "Privacy Policy — Sophia Index",
        "Terms of Use — Sophia Index",
        "Page not found — Sophia Index",
    })
    ratings = ratings_mod.load_ratings(root, fetch=not dry_run)
    extra = site_pages.generate_extra(root, rows, partners, verified, dry_run=True, ratings=ratings)
    pairs = extra["pairs"]
    wanted = {r["sophia_slug"] for r in rows}
    course_root = os.path.join(root, COURSES_DIR)
    existing = set()
    if os.path.isdir(course_root):
        existing = {name for name in os.listdir(course_root)
                    if os.path.isdir(os.path.join(course_root, name))}
    stale = sorted(existing - wanted)
    print(f"courses={len(rows)} partners={'yes' if partners else 'no'} stale={len(stale)}")
    if dry_run:
        for slug in stale:
            print(f"would remove courses/{slug}/")
        print(f"would write {len(rows)} pages and {SITEMAP}")
        site_pages.generate_extra(root, rows, partners, verified, dry_run=True, ratings=ratings)
        return
    for slug in stale:
        shutil.rmtree(os.path.join(course_root, slug))
        print(f"removed courses/{slug}/")
    for row in rows:
        slug = row["sophia_slug"]
        dest_dir = os.path.join(course_root, slug)
        os.makedirs(dest_dir, exist_ok=True)
        body = render_page(row, row["_kind"], partners, ace_doc, ts_doc, pairs, verified)
        path = os.path.join(dest_dir, "index.html")
        # Avoid touching mtime when the bytes already match, so a clean
        # regen does not look like a change to every tool that watches files.
        prev = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                prev = fh.read()
        if prev != body:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
    extra = site_pages.generate_extra(root, rows, partners, verified, dry_run=False, ratings=ratings)
    og_images.generate_og_images(root, rows, partners)
    pwa_icons.write_icons(root)
    write_llms_txt(root, rows, partners, verified)
    sm = sitemap(rows, extra["school_slugs"], (partners or {}).get("collected") or "")
    sm_path = os.path.join(root, SITEMAP)
    prev_sm = ""
    if os.path.exists(sm_path):
        with open(sm_path, encoding="utf-8") as fh:
            prev_sm = fh.read()
    if prev_sm != sm:
        with open(sm_path, "w", encoding="utf-8") as fh:
            fh.write(sm)
    print(f"wrote {len(rows)} course pages and {SITEMAP}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    generate(args.root, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
