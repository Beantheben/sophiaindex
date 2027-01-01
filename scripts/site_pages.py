"""Extra static pages generated with the course pages.

School pages, the schools index/comparison page, and the no-touchstones list
are written from the same CSV and partners.json the rest of the site uses.
"""

import html
import json
import os
import re
import shutil

SITE = "https://sophiaindex.org"
CSP = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; "
    "script-src 'self' 'unsafe-inline' https://gc.zgo.at; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "img-src 'self' data: https://sophiaidx.goatcounter.com https://gc.zgo.at; "
    "connect-src 'self' https://docs.google.com https://*.googleusercontent.com "
    "https://sophiaidx.goatcounter.com https://gc.zgo.at; "
    "form-action 'self' https://docs.google.com"
)
TITLE_LIMIT = 60
USED_TITLES = set()

PAGE_CSS = """
:root{
  --base:#191A1A; --panel:#202222; --panel2:#26292A; --border:#2D2F2F;
  --text:#E8E8E6; --muted:#8D9191; --teal:#20B8CD; --teal-dim:#1A8D9D;
  --amber:#D9A441; --radius:12px;
  --mono:ui-monospace,"SF Mono","Cascadia Code","JetBrains Mono",Menlo,Consolas,monospace;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}
*{box-sizing:border-box}
html{color-scheme:dark;scroll-padding-top:7.5rem}
body{margin:0;background:var(--base);color:var(--text);font:15px/1.5 var(--sans);-webkit-font-smoothing:antialiased}
a{color:var(--teal);text-decoration:none}
a:hover{text-decoration:underline}
:focus-visible{outline:2px solid var(--teal);outline-offset:2px;border-radius:4px}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
.wrap{max-width:980px;margin:0 auto;padding:0 16px}
header.site{position:sticky;top:0;z-index:20;background:var(--base);border-bottom:1px solid var(--border)}
.hrow{display:flex;align-items:center;gap:16px;padding:12px 0;flex-wrap:wrap}
.wordmark{font-weight:700;font-size:19px;letter-spacing:-.02em;color:var(--text)}
.wordmark .dot{color:var(--teal)}
.wordmark:hover{text-decoration:none}
nav{margin-left:auto;display:flex;gap:14px;flex-wrap:wrap;font:600 13px var(--sans)}
nav a{color:var(--muted);display:inline-flex;align-items:center;min-height:44px;padding:0 4px}
nav a:hover{color:var(--text);text-decoration:none}
.crumb{margin:22px 0 0;font:12px var(--mono);color:var(--muted)}
h1{margin:8px 0 4px;font-size:30px;letter-spacing:-.03em;line-height:1.15}
.ids,.note,.disclaimer{color:var(--muted);font-size:13.5px;line-height:1.55}
.note,.disclaimer{margin:0 0 14px}
.banner{margin:0 0 14px;padding:10px 14px;border:1px solid var(--amber);border-radius:var(--radius);color:var(--amber);font-size:13.5px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:var(--radius);padding:16px 18px 18px;margin:0 0 22px}
.card h2,h2{scroll-margin-top:7.5rem}
.card h2{margin:0 0 8px;font-size:18px;letter-spacing:-.02em}
.links{display:flex;gap:16px;flex-wrap:wrap;margin:0 0 22px;font:600 13.5px var(--sans)}
.links a{display:inline-flex;align-items:center;min-height:44px}
ul.plain{list-style:none;margin:0;padding:0}
ul.plain li{padding:10px 0;border-top:1px solid var(--border);font-size:14px}
ul.plain li:first-child{border-top:none}
ul.plain a{display:inline-flex;align-items:center;min-height:44px}
.equiv,.meta{display:block;color:var(--muted);font-size:13px;margin-top:2px}
.flag{display:inline-block;margin-top:6px;padding:3px 8px;border:1px solid var(--amber);border-radius:999px;color:var(--amber);font:600 12px var(--sans)}
.controls{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:0 0 12px}
select,input[type=search]{background:var(--panel2);border:1px solid var(--border);color:var(--text);font:14px var(--sans);padding:8px 12px;border-radius:999px;min-height:44px;max-width:100%}
button{background:var(--panel2);border:1px solid var(--border);color:var(--text);font:600 13px var(--sans);padding:8px 14px;border-radius:999px;cursor:pointer;min-height:44px}
table{width:100%;border-collapse:collapse;font:13.5px var(--sans)}
th,td{padding:9px 10px;border-bottom:1px solid var(--border);text-align:left;vertical-align:top}
th{color:var(--muted);font:600 12px var(--sans);text-transform:uppercase;letter-spacing:.04em}
.miss{color:var(--amber)}
footer.site{padding:10px 0 36px;color:var(--muted);font-size:12.5px;text-align:center}
footer.site a{margin:0 6px;display:inline-flex;align-items:center;min-height:44px}
.answer{color:var(--text);font-size:16px;line-height:1.5;margin:0 0 12px}
@media (max-width:760px){
  header.site{background:var(--base)}
  .hrow{gap:8px;padding:8px 0;flex-wrap:nowrap}
  nav{width:auto;margin-left:auto;flex-wrap:nowrap;overflow-x:auto;gap:8px;-webkit-overflow-scrolling:touch}
  table,thead,tbody,tr,td,th{display:block}
  thead{display:none}
  tr{border-bottom:1px solid var(--border);padding:10px 0}
  td{border:none;padding:2px 0}
  td[data-l]::before{content:attr(data-l) ": ";color:var(--muted);font-size:12px}
  .controls select,.controls input[type=search],.controls button{width:100%}
}
"""


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def slug_ok(slug):
    return bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug or ""))


def fit_title(candidates, used=None):
    """Pick the first unique title at or under TITLE_LIMIT characters."""
    used = USED_TITLES if used is None else used
    cleaned = []
    for raw in candidates:
        text = " ".join(str(raw or "").split())
        if text and text not in cleaned:
            cleaned.append(text)
    for text in cleaned:
        if len(text) <= TITLE_LIMIT and text not in used:
            used.add(text)
            return text
    for text in cleaned:
        if text not in used:
            used.add(text)
            return text
    fallback = cleaned[0] if cleaned else "Sophia Index"
    n = 2
    while f"{fallback} ({n})" in used:
        n += 1
    title = f"{fallback} ({n})"
    used.add(title)
    return title


def chrome(title, description, url, body, extra_head=""):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Sophia Index">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(url)}">
<meta property="og:image" content="{SITE}/og-card.png">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<meta name="twitter:image" content="{SITE}/og-card.png">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="icon" href="/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
{extra_head}
<style>{PAGE_CSS}</style>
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
      </nav>
    </div>
  </div>
</header>
<main class="wrap">
{body}
</main>
<footer class="site">
  <div class="wrap">
    <a href="/terms.html">Terms of Use</a>
    <a href="/privacy.html">Privacy Policy</a>
    <div>sophiaindex.org · free, no signup, no ads · not affiliated with Sophia Learning</div>
  </div>
</footer>
<script src="/events.js" defer></script>
<script src="/welcome.js" defer></script>
<script data-goatcounter="https://sophiaidx.goatcounter.com/count" async src="https://gc.zgo.at/count.js"></script>
</body>
</html>
"""


def lecture_lab_pairs(rows):
    by_name = { (r.get("course_name") or "").strip(): r for r in rows }
    pairs = {}
    for row in rows:
        name = (row.get("course_name") or "").strip()
        if name.endswith(" Lab"):
            lecture = by_name.get(name[:-4].strip())
            if lecture:
                pairs[row["sophia_slug"]] = lecture
                pairs[lecture["sophia_slug"]] = row
    return pairs


def pair_required(equiv, course_name, pair_name):
    """True only when the published equivalency text itself ties lecture and lab together."""
    text = equiv or ""
    low = text.lower()
    if not low:
        return False
    if re.search(r"\bno lab\b", low) and "with lab" not in low and "+" not in text:
        return False
    pair = (pair_name or "").lower()
    mentions_pair = bool(pair) and pair in low
    mentions_lab = "lab" in low
    mentions_lecture = "lecture" in low
    plus = "+" in text
    pairing = bool(re.search(
        r"both|paired|taken with|combined with|must pass both|are completed|have been completed|only if also completed|required to satisfy",
        low,
    ))
    if "lecture + lab" in low or "lecture and lab" in low:
        return True
    if mentions_pair and (mentions_lab or plus or re.search(r"\band\b", low)):
        return True
    if mentions_lab and pairing and (mentions_lecture or mentions_pair or plus):
        return True
    if plus and mentions_lab:
        return True
    if re.search(r"with labs?\b", low) and (mentions_pair or "physiology" in low or "microbiology" in low or "biology" in low or "chemistry" in low):
        return True
    return False


def course_lookup(rows):
    by_ace = {}
    by_name = {}
    for row in rows:
        if row.get("ace_id"):
            by_ace[row["ace_id"]] = row
        if row.get("course_name"):
            by_name[row["course_name"].strip().lower()] = row
    return by_ace, by_name


def resolve_item(item, by_ace, by_name):
    ace = (item.get("ace") or "").strip()
    if ace and ace in by_ace:
        return by_ace[ace]
    name = (item.get("name") or "").strip().lower()
    return by_name.get(name)


def school_course_li(item, row, pair_row):
    name = item.get("name") or (row or {}).get("course_name") or ""
    href = f"/courses/{row['sophia_slug']}/" if row and row.get("sophia_slug") else ""
    label = f'<a href="{esc(href)}">{esc(name)}</a>' if href else esc(name)
    equiv = item.get("equiv") or ""
    equiv_html = f'<span class="equiv">Transfers as {esc(equiv)}</span>' if equiv else '<span class="equiv">Accepted — equivalency not printed on the page</span>'
    flag = ""
    if pair_required(equiv, name, (pair_row or {}).get("course_name") or ""):
        flag = '<span class="flag">Equivalency text indicates lecture and lab together</span>'
    plan = ""
    if row and row.get("course_code"):
        plan = f' · <a href="/?view=plan&amp;courses={esc(row["course_code"])}">Add to planner</a>'
    return f"<li>{label}{plan}{equiv_html}{flag}</li>"


def render_school_page(school, rows, collected, pairs):
    slug = school["slug"]
    url = f"{SITE}/schools/{slug}/"
    name = school.get("name") or slug
    accepts = school.get("accepts") or []
    declined = school.get("declined") or []
    by_ace, by_name = course_lookup(rows)
    title = fit_title([
        f"{name}: Sophia courses accepted — Sophia Index",
        f"{name}: Sophia courses — Sophia Index",
        f"{name} — Sophia Index",
        name,
    ])
    description = (
        f"{name} lists {len(accepts)} Sophia course"
        f"{'' if len(accepts) == 1 else 's'} as accepted on its Sophia transfer page. "
        "Confirm with the registrar."
    )
    if len(description) > 160:
        description = (
            f"{name} lists {len(accepts)} Sophia course"
            f"{'' if len(accepts) == 1 else 's'} as accepted. Confirm with the registrar."
        )
    items = []
    for item in accepts:
        row = resolve_item(item, by_ace, by_name)
        pair = pairs.get((row or {}).get("sophia_slug") or "")
        items.append(school_course_li(item, row, pair))
    declined_items = []
    for item in declined:
        row = resolve_item(item, by_ace, by_name)
        href = f"/courses/{row['sophia_slug']}/" if row and row.get("sophia_slug") else ""
        label = f'<a href="{esc(href)}">{esc(item.get("name") or "")}</a>' if href else esc(item.get("name") or "")
        declined_items.append(f'<li>{label}<span class="equiv">No published equivalency</span></li>')
    state = f" · {esc(school.get('state'))}" if school.get("state") else ""
    sophia = ""
    if school.get("url"):
        sophia = f'<p class="links"><a href="{esc(school["url"])}" rel="noopener nofollow">Sophia’s page for this school</a></p>'
    collected_bit = f" Collected from Sophia on {esc(collected)}." if collected else ""
    body = f"""
  <p class="crumb"><a href="/">Sophia Index</a> · <a href="/schools/">Schools</a> · {esc(name)}</p>
  <h1>{esc(name)}</h1>
  <p class="ids">{esc(school.get("state") or "Partner school")} · {len(accepts)} accepted course{'' if len(accepts)==1 else 's'}</p>
  {sophia}
  <p class="links">
    <a href="/?view=school&amp;school={esc(name)}">Open in By school</a>
    <a href="/?view=plan&amp;school={esc(name)}">Plan with this school</a>
    <a href="/schools/">Compare schools</a>
  </p>
  <section class="card">
    <h2>Courses this school’s Sophia page lists as accepted</h2>
    <p class="disclaimer">This page copies the equivalency table Sophia publishes for {esc(name)}.{collected_bit} A course under “without transfer equivalency” is not shown as accepted. This is not an official evaluation. Confirm with the registrar before you enroll.</p>
    <ul class="plain">
      {''.join(items) or '<li>No accepted courses are currently listed.</li>'}
    </ul>
  </section>
"""
    if declined_items:
        body += f"""
  <section class="card">
    <h2>{len(declined_items)} course{'' if len(declined_items)==1 else 's'} without a published equivalency</h2>
    <ul class="plain">{''.join(declined_items)}</ul>
  </section>
"""
    return chrome(title, description, url, body)


def render_schools_index(partners):
    url = f"{SITE}/schools/"
    schools = [s for s in (partners.get("schools") or []) if s.get("partner") and slug_ok(s.get("slug"))]
    schools.sort(key=lambda s: (s.get("name") or "").lower())
    collected = partners.get("collected") or ""
    options = "\n".join(
        f'<option value="{esc(s["slug"])}">{esc(s.get("name") or s["slug"])}</option>'
        for s in schools
    )
    lis = "\n".join(
        f'<li data-name="{esc((s.get("name") or "").lower())}"><a href="/schools/{esc(s["slug"])}/">{esc(s.get("name") or s["slug"])}</a>'
        f'<span class="meta">{esc(s.get("state") or "")} · {len(s.get("accepts") or [])} accepted course'
        f'{"" if len(s.get("accepts") or [])==1 else "s"}</span></li>'
        for s in schools
    )
    title = fit_title([
        "Compare Sophia partner schools — Sophia Index",
        "Compare Sophia partner schools",
    ])
    description = (
        f"Compare 2 or 3 partner schools side by side using the Sophia transfer lists collected"
        f"{(' on ' + collected) if collected else ''}. Confirm with the registrar."
    )
    body = f"""
  <p class="crumb"><a href="/">Sophia Index</a> · Schools</p>
  <h1>Partner schools</h1>
  <p class="note">{len(schools)} partner schools publish a course-by-course Sophia transfer list. Pick two or three to compare which courses each page lists as accepted, and what those courses transfer as. Confirm with the registrar.</p>
  <section class="card">
    <h2>Compare schools</h2>
    <div class="controls">
      <select id="s1" aria-label="First school"><option value="">School 1</option>{options}</select>
      <select id="s2" aria-label="Second school"><option value="">School 2</option>{options}</select>
      <select id="s3" aria-label="Third school (optional)"><option value="">School 3 (optional)</option>{options}</select>
      <button type="button" id="compareBtn">Compare</button>
    </div>
    <div id="compareOut"><p class="note">Choose at least two schools.</p></div>
  </section>
  <section class="card">
    <h2>All partner schools</h2>
    <input type="search" id="school-q" placeholder="Search partner schools…" aria-label="Search partner schools">
    <ul class="plain" id="school-list">
      {lis}
    </ul>
  </section>
<script>
(function(){{
"use strict";
var q=document.getElementById("school-q");
var items=[].slice.call(document.querySelectorAll("#school-list li[data-name]"));
q.addEventListener("input", function(){{
  var needle=q.value.trim().toLowerCase();
  items.forEach(function(li){{ li.hidden = needle && li.getAttribute("data-name").indexOf(needle)<0; }});
}});
function esc(s){{return String(s==null?"":s).replace(/[&<>"']/g,function(c){{return {{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c];}});}}
function chosen(){{
  return ["s1","s2","s3"].map(function(id){{return document.getElementById(id).value;}}).filter(Boolean);
}}
document.getElementById("compareBtn").addEventListener("click", function(){{
  var slugs=chosen();
  var out=document.getElementById("compareOut");
  if(slugs.length<2){{ out.innerHTML='<p class="note">Choose at least two schools.</p>'; return; }}
  if(new Set(slugs).size!==slugs.length){{ out.innerHTML='<p class="note">Choose different schools.</p>'; return; }}
  fetch("/data/partners.json").then(function(r){{return r.json();}}).then(function(doc){{
    var schools=slugs.map(function(slug){{
      return (doc.schools||[]).find(function(s){{return s.slug===slug;}});
    }}).filter(Boolean);
    var names={{}};
    schools.forEach(function(s){{
      (s.accepts||[]).forEach(function(item){{ names[item.name]=1; }});
    }});
    var courseNames=Object.keys(names).sort(function(a,b){{return a.localeCompare(b);}});
    var html='<p class="note">Showing courses that at least one selected school lists as accepted. A blank cell means that school’s page does not list the course as accepted.</p>';
    html+='<table><thead><tr><th>Course</th>'+schools.map(function(s){{return '<th>'+esc(s.name)+'</th>';}}).join("")+'</tr></thead><tbody>';
    courseNames.forEach(function(name){{
      html+='<tr><td data-l="Course">'+esc(name)+'</td>';
      schools.forEach(function(s){{
        var hit=(s.accepts||[]).find(function(item){{return item.name===name;}});
        html+='<td data-l="'+esc(s.name)+'">'+(hit?esc(hit.equiv||"Accepted"):'<span class="miss">Not listed as accepted</span>')+'</td>';
      }});
      html+='</tr>';
    }});
    html+='</tbody></table>';
    out.innerHTML=html;
  }}).catch(function(){{
    out.innerHTML='<p class="note">The school lists could not be loaded. Refresh to try again.</p>';
  }});
}});
}})();
</script>
"""
    return chrome(title, description, url, body)


def render_no_touchstones(rows, verified):
    url = f"{SITE}/no-touchstones/"
    zero = [r for r in rows if r.get("_kind") != "lab" and str(r.get("touchstones") or "") == "0"]
    zero.sort(key=lambda r: (r.get("course_name") or "").lower())
    verified = verified or ""
    title = fit_title([
        "Sophia courses with no touchstones — Sophia Index",
        "Sophia courses with no touchstones",
    ])
    description = (
        f"{len(zero)} current Sophia courses have 0 touchstones"
        + (f", verified {verified}" if verified else "")
        + ". Counts come from this index’s course list."
    )
    if len(description) > 160:
        description = (
            f"{len(zero)} current Sophia courses have 0 touchstones"
            + (f", verified {verified}" if verified else "")
            + "."
        )
    answer = (
        f"As of {verified}, {len(zero)} Sophia courses have no touchstones."
        if verified
        else f"{len(zero)} Sophia courses have no touchstones."
    )
    rows_html = []
    for r in zero:
        rows_html.append(
            "<tr>"
            f'<td data-l="Course"><a href="/courses/{esc(r["sophia_slug"])}/">{esc(r["course_name"])}</a>'
            f'<span class="meta">{esc(r.get("course_code") or "")} · {esc(r.get("category") or "")}</span></td>'
            f'<td data-l="Credits">{esc(r.get("credits") or "")}</td>'
            f'<td data-l="Challenges">{esc(r.get("challenges") or "")}</td>'
            f'<td data-l="Milestones">{esc(r.get("milestones") or "")}</td>'
            f'<td data-l="Touchstones">0</td>'
            "</tr>"
        )
    date_html = f'<p class="banner">Verified {esc(verified)}</p>' if verified else ""
    body = f"""
  <p class="crumb"><a href="/">Sophia Index</a> · No touchstones</p>
  <h1>Sophia courses with no touchstones</h1>
  <p class="answer">{esc(answer)}</p>
  {date_html}
  <p class="note">These {len(zero)} current standard courses have 0 touchstones in this index’s course list. A touchstone is written or project work. Labs are listed separately on the home page and each has 2 touchstones. Counts describe the current catalog version. Confirm on Sophia before you enroll.</p>
  <section class="card">
    <table>
      <thead><tr><th>Course</th><th>Credits</th><th>Challenges</th><th>Milestones</th><th>Touchstones</th></tr></thead>
      <tbody>
        {''.join(rows_html)}
      </tbody>
    </table>
  </section>
"""
    extra = ""
    if verified:
        extra = f'<meta name="revised" content="{esc(verified)}">'
    return chrome(title, description, url, body, extra_head=extra)


def write_if_changed(path, body):
    prev = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            prev = fh.read()
    if prev != body:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)


def generate_extra(root, rows, partners, verified, dry_run=False):
    pairs = lecture_lab_pairs(rows)
    schools = []
    if partners:
        schools = [s for s in (partners.get("schools") or []) if s.get("partner") and slug_ok(s.get("slug"))]
    wanted = {s["slug"] for s in schools}
    school_root = os.path.join(root, "schools")
    existing = set()
    if os.path.isdir(school_root):
        existing = {name for name in os.listdir(school_root) if os.path.isdir(os.path.join(school_root, name))}
    stale = sorted(existing - wanted)
    print(f"schools={len(schools)} stale_schools={len(stale)} no_touchstones={sum(1 for r in rows if r.get('_kind')!='lab' and str(r.get('touchstones'))=='0')}")
    if dry_run:
        return {
            "school_slugs": sorted(wanted),
            "pairs": pairs,
        }
    for slug in stale:
        shutil.rmtree(os.path.join(school_root, slug))
        print(f"removed schools/{slug}/")
    collected = (partners or {}).get("collected") or ""
    for school in schools:
        dest = os.path.join(school_root, school["slug"], "index.html")
        write_if_changed(dest, render_school_page(school, rows, collected, pairs))
    write_if_changed(os.path.join(school_root, "index.html"), render_schools_index(partners or {"schools": []}))
    write_if_changed(os.path.join(root, "no-touchstones", "index.html"), render_no_touchstones(rows, verified))
    return {"school_slugs": sorted(wanted), "pairs": pairs}
