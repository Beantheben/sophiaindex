# Sophia Index

[sophiaindex.org](https://sophiaindex.org) is a static, single-page index of [Sophia Learning](https://www.sophia.org) courses. It lists the counts Sophia does not put in one place — challenges, milestones, touchstones, credits, and how many schools accept each course — plus community-reported hours. It is independent and not affiliated with Sophia Learning.

The page is vanilla HTML, CSS, and JavaScript. There is no build step. GitHub Pages serves the repository root.

## Data

| File | Role |
|---|---|
| `data/courses.csv` | Source of truth for standard courses |
| `data/labs.csv` | Source of truth for lab courses |
| `data/changelog.json` | Dated corrections and courses noticed on Sophia |
| `data/snapshot.json` | Offline fallback if a CSV fetch fails. Rebuilt from the CSVs by the verifier when they differ |
| `data/verified.txt` | Date of the last successful check against sophia.org. The header prefers this over per-row dates |
| `state/live_snapshot.json` | The verifier's last parse. Not shown on the site |

Community hours and difficulty still come from a published Google Sheet fed by the "Report your hours" form. Course facts do not.

## Keeping it current

`.github/workflows/verify.yml` runs `scripts/verify_sophia.py` daily (about 09:17 UTC) and on demand. The script reads Sophia's public catalog and course pages.

- A high-confidence count change opens or refreshes a pull request on `auto/course-corrections`. Nothing in the CSVs changes on the live site until that PR is merged.
- A new course, a course that disappeared, or a page the parser does not trust becomes a review issue. Those are not auto-applied.
- After a successful run the workflow commits `data/verified.txt` (and `data/snapshot.json` when the CSVs and the fallback have drifted).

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

`--propose` rewrites the CSVs with confident corrections. `--sync-snapshot` only refreshes `data/snapshot.json`.
