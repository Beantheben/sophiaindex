# Sophia Index

[sophiaindex.org](https://sophiaindex.org) is a static, single-page index of [Sophia Learning](https://www.sophia.org) courses. It lists the counts Sophia does not put in one place — challenges, milestones, touchstones, credits, and how many schools accept each course — plus community-reported hours. It is independent and not affiliated with Sophia Learning.

The page is vanilla HTML, CSS, and JavaScript. There is no build step. GitHub Pages serves the repository root.

## Data

| File | Role |
|---|---|
| `data/courses.csv` | Source of truth for standard courses |
| `data/labs.csv` | Source of truth for lab courses |
| `data/changelog.json` | Dated corrections and courses the verifier added |
| `data/partners.json` | Partner schools and the courses their public transfer pages list. Rebuilt by `scripts/collect_partners.py` |
| `data/snapshot.json` | Offline fallback if a CSV fetch fails. Rebuilt from the CSVs by the verifier when they differ |
| `courses/<slug>/index.html` | One static page per course. Rewritten by `scripts/generate_course_pages.py` whenever the CSVs or partner file change. Commit the HTML; GitHub Pages does not build it |
| `schools/<slug>/index.html` | One static page per partner school, plus `/schools/` for side-by-side comparison. Regenerated with the course pages |
| `no-touchstones/index.html` | Static list of current 0-touchstone courses, dated from `data/verified.txt` |
| `report/index.html` | On-site hours report. Course names come from the CSVs; answers post to the existing Google Form |
| `changes/index.html` | Dated site updates and catalog changes, plus `/changes/feed.xml` |
| `og/` | 1200×630 link-preview images generated with the course pages |
| `data/ratings.csv` | Cached community hour medians from the published Google Sheet. Regenerated with the course pages. Hours are never invented |
| `404.html` | GitHub Pages not-found page, with search that opens `/?q=` |
| `manifest.webmanifest` / `sw.js` | Add-to-home-screen manifest and a versioned service worker. Data stays network-first |
| `llms.txt` | Plain-text summary of the site for AI and search tools. Regenerated with the course pages. Not listed in `sitemap.xml` |
| `vendor/papaparse.min.js` | PapaParse 5.4.1, served from this repository |
| `fonts/` | Self-hosted Inter and Space Grotesk files used by the privacy, terms, and report pages |
| `data/ace.json` | ACE National Guide start and end dates, collected by `scripts/collect_ace.py`. A course ACE does not list is omitted |
| `data/touchstones.json` | Touchstone titles, points, and descriptions copied from Sophia syllabus PDFs by `scripts/collect_touchstones.py` |
| `data/verified.txt` | Date of the last successful check against sophia.org. The header prefers this over per-row dates |
| `state/live_snapshot.json` | The verifier's last parse. Not shown on the site |

Community hours and difficulty still come from a published Google Sheet fed by the "Report your hours" form. Course facts do not.

## Keeping it current

`.github/workflows/verify.yml` runs `scripts/verify_sophia.py` daily (about 09:17 UTC) and on demand. The script reads Sophia's public catalog and course pages.

- A high-confidence count change opens or refreshes one pull request on `auto/course-corrections`. Nothing in the CSVs changes on the live site until that PR is merged.
- A new course is added on that same pull request when the public page and the syllabus PDF yield every field the CSV needs (code, ACE id, counts, credits, units, partner total, and whether the final milestone is separate). The pull request also regenerates `courses/<slug>/` and `sitemap.xml`. If any of those fields cannot be read, the course is not guessed: the run opens an issue instead, and it does not push the course to `main`.
- A course that disappears from the catalog is reported and is not deleted.
- Partner transfer lists are re-read from each school's public Sophia page. When they change, the same pull request carries `data/partners.json` and the regenerated course pages. An open pull request is updated in place rather than replaced with a second one. A partner URL that redirects to `/disabled` and says the program is no longer active is treated as ended: the stale course list is dropped and the dead link is not kept.
- After a successful run with nothing to review, the workflow commits `data/verified.txt` on `main` (and `data/snapshot.json` when the CSVs and the fallback have drifted). That commit does not add courses.

Details, the mobile review path, and what the script refuses to guess are in [RUNBOOK.md](RUNBOOK.md).

## Preview locally

From the repository root:

```bash
python3 -m http.server 8000
```

Open http://localhost:8000/. Course tables load from `data/courses.csv` and `data/labs.csv`. Hours load from the public sheet, so that column needs network access.

To re-check Sophia without writing files:

```bash
pip install requests beautifulsoup4
python3 scripts/verify_sophia.py --csv data/courses.csv --labs-csv data/labs.csv
```

`--propose` rewrites the CSVs with confident corrections and appends a new course when its page and syllabus are complete. `--sync-snapshot` only refreshes `data/snapshot.json`.

```bash
python3 scripts/collect_partners.py --dry-run   # fetch school lists, do not write
python3 scripts/collect_ace.py                  # ACE National Guide validity dates
python3 scripts/collect_touchstones.py          # syllabus touchstone details
python3 scripts/generate_course_pages.py        # rewrite courses/, schools/, no-touchstones/, changes/, og/, and sitemap.xml
```

School lists on the site are what each partner publishes. A course under “without transfer equivalency” is not shown as accepted. Schools that are not partners are searchable, and the page says Sophia does not publish a course list for them. Students still have to confirm with the registrar.

The home page keeps search, filters, the active view, and table sort in the URL (`history.replaceState`). Existing `/?view=school&school=...` links still open the By school tab. The Planner tab stores a course list, and an optional target school, in the browser and can share it as `/?view=plan&courses=MATH1001,ENG1001&school=Abraham%20Lincoln%20University`. Opening a shared plan does not overwrite a plan already saved in that browser unless the visitor imports it. Planner totals use the CSV counts and community hour medians only; courses without hour reports are omitted from the hours sum. When a target school is set, the planner uses that school’s published Sophia transfer list and does not invent equivalencies.
