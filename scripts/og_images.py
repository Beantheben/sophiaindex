#!/usr/bin/env python3
"""Generate 1200x630 Open Graph PNGs in the site's dark/teal style.

Images land in /og/. Regeneration overwrites the same paths so link previews
stay in sync with course and school pages.
"""

from __future__ import annotations

import os
import tempfile

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 630
BASE = (25, 26, 26)
PANEL = (32, 34, 34)
BORDER = (45, 47, 47)
TEXT = (232, 232, 230)
MUTED = (141, 145, 145)
TEAL = (32, 184, 205)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _woff_to_ttf(woff_path, dest):
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return None
    if not os.path.exists(woff_path):
        return None
    font = TTFont(woff_path)
    font.flavor = None
    font.save(dest)
    return dest


def _font_paths(root):
    cache = os.path.join(tempfile.gettempdir(), "sophiaindex-og-fonts")
    os.makedirs(cache, exist_ok=True)
    inter_woff = os.path.join(root, "fonts", "UcC73FwrK3iLTeHuS_nVMrMxCp50SjIa1ZL7.woff2")
    display_woff = os.path.join(root, "fonts", "V8mDoQDjQSkFtoMM3T6r8E7mPbF4Cw.woff2")
    inter = _woff_to_ttf(inter_woff, os.path.join(cache, "inter.ttf"))
    display = _woff_to_ttf(display_woff, os.path.join(cache, "space-grotesk.ttf"))
    fallback = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    fallback_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    return {
        "sans": inter or fallback,
        "sans_bold": inter or fallback_bold,
        "display": display or inter or fallback_bold,
    }


def _load(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _wrap(draw, text, font, max_width):
    words = (text or "").split()
    if not words:
        return [""]
    lines, cur = [], words[0]
    for word in words[1:]:
        trial = cur + " " + word
        if draw.textlength(trial, font=font) <= max_width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


def render_card(path, kicker, title, subtitle, footer="sophiaindex.org"):
    fonts = _font_paths(ROOT)
    img = Image.new("RGB", (W, H), BASE)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((36, 36, W - 36, H - 36), radius=28, fill=PANEL, outline=BORDER, width=2)
    draw.rectangle((36, 36, 48, H - 36), fill=TEAL)

    mark = _load(fonts["display"], 36)
    kicker_font = _load(fonts["sans"], 22)
    title_font = _load(fonts["display"], 58)
    sub_font = _load(fonts["sans"], 26)
    foot_font = _load(fonts["sans"], 22)

    draw.text((84, 72), "sophia", font=mark, fill=TEXT)
    sophia_w = draw.textlength("sophia", font=mark)
    draw.text((84 + sophia_w, 72), "·", font=mark, fill=TEAL)
    dot_w = draw.textlength("·", font=mark)
    draw.text((84 + sophia_w + dot_w, 72), "index", font=mark, fill=TEXT)
    draw.text((84, 122), "unofficial  ·  free  ·  no signup", font=kicker_font, fill=MUTED)

    y = 188
    if kicker:
        draw.text((84, y), kicker, font=kicker_font, fill=TEAL)
        y += 42

    title_size = 58
    while title_size >= 36:
        title_font = _load(fonts["display"], title_size)
        lines = _wrap(draw, title, title_font, 1000)
        if len(lines) <= 3:
            break
        title_size -= 4
    for line in lines[:3]:
        draw.text((84, y), line, font=title_font, fill=TEXT)
        y += title_size + 10

    y += 8
    for line in _wrap(draw, subtitle, sub_font, 1000)[:3]:
        draw.text((84, y), line, font=sub_font, fill=MUTED)
        y += 36

    draw.rounded_rectangle((84, 530, W - 84, 578), radius=16, fill=BASE)
    draw.text((104, 542), footer, font=foot_font, fill=MUTED)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    img = img.convert("P", palette=Image.ADAPTIVE, colors=64)
    img.save(path, "PNG", optimize=True)


def og_url(rel):
    return "https://sophiaindex.org/" + rel.lstrip("/")


def generate_og_images(root, rows, partners):
    og_root = os.path.join(root, "og")
    os.makedirs(og_root, exist_ok=True)
    written = []

    def write(rel, kicker, title, subtitle):
        path = os.path.join(root, rel)
        render_card(path, kicker, title, subtitle)
        written.append(rel)

    n_courses = sum(1 for r in rows if r.get("_kind") != "lab")
    n_labs = sum(1 for r in rows if r.get("_kind") == "lab")
    write(
        "og/site.png",
        "",
        "Every Sophia course, counted.",
        f"Challenge, touchstone, and milestone counts for {n_courses} courses and {n_labs} labs. Community-reported hours.",
    )
    write("og/schools.png", "Partner schools", "Compare Sophia transfer lists", "See which courses each partner school’s Sophia page lists as accepted.")
    write("og/no-touchstones.png", "No writing", "Sophia courses with no touchstones", "Current catalog courses with 0 written or project assignments.")
    write("og/report.png", "Community hours", "Report your hours", "Anonymous, about 30 seconds. Figures update the hours on this site.")
    write("og/changes.png", "What changed", "Site updates and catalog changes", "Dated notes from this index, plus challenge and touchstone changes from Sophia.")
    write("og/privacy.png", "Privacy", "Privacy Policy", "What this site collects, and what it never does.")
    write("og/terms.png", "Terms", "Terms of Use", "Independent reference for Sophia course structure and workload.")

    wanted = {"og/site.png", "og/schools.png", "og/no-touchstones.png", "og/report.png", "og/changes.png", "og/privacy.png", "og/terms.png"}

    for row in rows:
        slug = row.get("sophia_slug") or ""
        if not slug:
            continue
        rel = f"og/courses/{slug}.png"
        credits = row.get("credits") or "—"
        touch = row.get("touchstones") or "—"
        kind = "lab" if row.get("_kind") == "lab" else "course"
        write(
            rel,
            f"{credits}-credit {kind}",
            row.get("course_name") or slug,
            f"{touch} touchstone{'s' if str(touch) != '1' else ''} · {row.get('course_code') or ''}".strip(" ·"),
        )
        wanted.add(rel)

    schools = []
    if partners:
        schools = [s for s in (partners.get("schools") or []) if s.get("partner") and s.get("slug")]
    for school in schools:
        slug = school["slug"]
        rel = f"og/schools/{slug}.png"
        n = len(school.get("accepts") or [])
        write(
            rel,
            "Partner school",
            school.get("name") or slug,
            f"{n} Sophia course{'s' if n != 1 else ''} listed as accepted. Confirm with the registrar.",
        )
        wanted.add(rel)

    # Drop stale generated cards so retired courses/schools do not linger.
    for dirpath, _, filenames in os.walk(og_root):
        for name in filenames:
            if not name.endswith(".png"):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel not in wanted:
                os.remove(full)
    return written
