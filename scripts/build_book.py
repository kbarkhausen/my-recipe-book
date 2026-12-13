#!/usr/bin/env python3
"""Compile every recipe under recipes/<topic>/*.html into one PDF book.

Usage:
    python scripts/build_book.py                    # writes dist/recipe-book.pdf
    python scripts/build_book.py -o out.pdf --title "Klaus's Kitchen"
    python scripts/build_book.py --html-only        # also handy for previewing in a browser

Layout rules:
  * Each sub-folder of recipes/ is a topic (chapter). Folder names become chapter
    titles ("main-dishes" -> "Main Dishes"). Chapters are sorted by name unless
    recipes/order.txt lists folder names one per line.
  * Each .html file in a topic folder is one recipe. The <article class="recipe">
    element is used if present, otherwise the whole <body>.
  * Images are resolved relative to the recipe file, so keep photos next to the
    recipe (e.g. recipes/snacks/images/high-protein-peanut-butter.jpg).
  * The cover background is assets/cover.jpg (8.5x11 portrait with a cream fade
    baked in at the top and bottom so the dark cover text stays readable).

"New" and "Updated" badges come from git history: a recipe whose file was first
committed within the last --recent-days days is New; one committed earlier but
changed within that window is Updated. Files not committed yet count as changed
today. Without git history (e.g. a shallow CI checkout) no badges are shown.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
RECIPES_DIR = ROOT / "recipes"
BOOK_CSS = ROOT / "assets" / "book.css"
COVER_IMAGE = ROOT / "assets" / "cover.jpg"
INTRO_FILE = ROOT / "intro.html"  # optional page printed after the cover
SHOPPING_FILE = ROOT / "shopping-items.txt"  # catalog used to build the shopping list

DEFAULT_TITLE = "My Recipe Book"
DEFAULT_SUBTITLE = "High-protein, healthy recipes for better nutrition and the best results"
DEFAULT_TAGLINE = ("Every recipe found online, tested in my kitchen, improved for flavor, taste and nutrition, "
                   "and added only when it was a real hit.")
DEFAULT_BYLINE = "Curated and improved by Klaus Barkhausen"

# Parts every recipe should have so the book looks consistent (see templates/recipe-template.html).
REQUIRED_PARTS = ["recipe-header", "summary", "recipe-photo", "meta", "recipe-body", "ingredients", "steps", "nutrition"]

BADGE_LABEL ={"new": "★ New", "updated": "↻ Updated"}


@dataclass
class Recipe:
    title: str
    anchor: str
    fragment: str
    topic: str
    added: dt.datetime | None
    modified: dt.datetime | None
    status: str | None = None  # "new", "updated" or None
    ingredients: list[str] = field(default_factory=list)


def topic_title(folder: str) -> str:
    return re.sub(r"[-_]+", " ", folder).strip().title()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def fmt_date(d: dt.datetime | dt.date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def topic_dirs(recipes_dir: Path) -> list[Path]:
    dirs = {p.name: p for p in recipes_dir.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))}
    order_file = recipes_dir / "order.txt"
    ordered: list[Path] = []
    if order_file.exists():
        for line in order_file.read_text().splitlines():
            name = line.strip()
            if name and name in dirs:
                ordered.append(dirs.pop(name))
    return ordered + [dirs[k] for k in sorted(dirs)]


# --------------------------------------------------------------------------- git dates

def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout


def git_history_available() -> bool:
    if _git("rev-parse", "--git-dir") is None:
        return False
    # A shallow clone only knows its newest commit, so every recipe would look brand new.
    return (_git("rev-parse", "--is-shallow-repository") or "").strip() != "true"


def git_dates(path: Path, now: dt.datetime) -> tuple[dt.datetime | None, dt.datetime | None]:
    """(first committed, last changed) for a file. Uncommitted edits count as changed now."""
    rel = str(path.relative_to(ROOT))
    log = _git("log", "--format=%cI", "--", rel) or ""
    stamps = [dt.datetime.fromisoformat(s) for s in log.split()]
    added = stamps[-1] if stamps else None
    modified = stamps[0] if stamps else None
    dirty = (_git("status", "--porcelain", "--", rel) or "").strip()
    if dirty:
        modified = now
        if added is None:
            added = now
    return added, modified


# --------------------------------------------------------------------------- recipes

def recipe_anchor(path: Path) -> str:
    """The id a recipe's page gets in the book, e.g. "snacks--high-protein-peanut-butter"."""
    return f"{slugify(path.parent.name)}--{slugify(path.stem)}"


def load_recipe(path: Path, anchor: str) -> tuple[str, BeautifulSoup]:
    """Return (title, article element) for a recipe file, with image paths made absolute."""
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    article = soup.find("article", class_="recipe")
    if article is None:
        body = soup.body or soup
        article = soup.new_tag("article", attrs={"class": "recipe"})
        for child in list(body.children):
            article.append(child.extract())

    h1 = article.find("h1")
    title = h1.get_text(strip=True) if h1 else (soup.title.get_text(strip=True) if soup.title else path.stem)
    article["id"] = anchor

    missing = [c for c in REQUIRED_PARTS if article.find(class_=c) is None]
    if missing:
        rel = path.relative_to(ROOT)
        # "::warning" shows up as an annotation on the GitHub Actions run.
        print(f"::warning file={rel}::{rel} is missing {', '.join(missing)}; "
              "see templates/recipe-template.html for the standard layout", file=sys.stderr)

    for img in article.find_all("img", src=True):
        src = img["src"]
        if not re.match(r"^[a-z]+:", src):
            target = (path.parent / src).resolve()
            if not target.exists():
                print(f"  warning: {path.relative_to(ROOT)} references missing image {src}", file=sys.stderr)
            img["src"] = target.as_uri()
    # Links to another recipe file (e.g. ../snacks/high-protein-peanut-butter.html) become
    # links to that recipe's page inside the book.
    for a in article.find_all("a", href=True):
        href = a["href"]
        if re.match(r"^[a-z]+:|^#", href) or not href.split("#")[0].endswith(".html"):
            continue
        target = (path.parent / href.split("#")[0]).resolve()
        if target.exists() and RECIPES_DIR.resolve() in target.parents:
            a["href"] = f"#{recipe_anchor(target)}"
            a["class"] = a.get("class", []) + ["recipe-link"]
        else:
            print(f"  warning: {path.relative_to(ROOT)} links to missing recipe {href}", file=sys.stderr)
    for tag in article.find_all(["script", "link", "style"]):
        tag.decompose()
    return title, article


def badge(status: str | None) -> str:
    if not status:
        return ""
    return f'<span class="badge badge-{status}">{BADGE_LABEL[status]}</span>'


def add_badge_to_article(article, status: str | None, changed: dt.datetime | None) -> str:
    if status:
        h1 = article.find("h1")
        frag = BeautifulSoup(badge(status), "html.parser")
        if h1 is not None:
            h1.append(" ")
            h1.append(frag)
        else:
            article.insert(0, frag)
        if changed is not None:
            when = "Added" if status == "new" else "Updated"
            note = BeautifulSoup(f'<p class="changed-on">{when} {fmt_date(changed)}</p>', "html.parser")
            (h1 or article.contents[0]).insert_after(note)
    return str(article)


# Things nobody needs to check for before cooking.
NOT_ON_CHECKLIST = {"Water", "Ice"}


def have_ready_items(ingredients: list[str], catalog) -> list[str]:
    """The items a reader needs on hand for one recipe, without amounts, in recipe order."""
    items: list[str] = []
    for line in ingredients:
        matches = match_ingredient(line, catalog) or [(clean_ingredient(line), "Other")]
        for item, _aisle in matches:
            name = re.sub(r"\s*\(.*?\)", "", item).strip()
            if item in NOT_ON_CHECKLIST or name in NOT_ON_CHECKLIST or name in items:
                continue
            items.append(name)
    return items


def add_have_ready(article, items: list[str]) -> None:
    """Insert the "Before you start" checklist right after the recipe header (title + description)."""
    if not items:
        return
    rows = "".join(f"<li>{html.escape(i)}</li>" for i in items)
    frag = BeautifulSoup(
        '<section class="have-ready"><h2>Before you start, check you have</h2>'
        f"<ul>{rows}</ul></section>", "html.parser")
    header = article.find(class_="recipe-header")
    if header is not None:
        header.insert_after(frag)
    else:
        article.insert(0, frag)


def collect(now: dt.datetime, recent_days: int, use_git: bool) -> list[tuple[str, list[Recipe]]]:
    cutoff = now - dt.timedelta(days=recent_days)
    catalog = load_shopping_catalog()
    chapters = []
    for tdir in topic_dirs(RECIPES_DIR):
        files = sorted(tdir.glob("*.html"))
        if not files:
            continue
        name = topic_title(tdir.name)
        recipes = []
        for f in files:
            anchor = recipe_anchor(f)
            title, article = load_recipe(f, anchor)
            ingredients = [li.get_text(" ", strip=True)
                           for sec in article.find_all(class_="ingredients") for li in sec.find_all("li")]
            add_have_ready(article, have_ready_items(ingredients, catalog))
            added, modified = git_dates(f, now) if use_git else (None, None)
            status = None
            if added and added >= cutoff:
                status = "new"
            elif modified and modified >= cutoff:
                status = "updated"
            changed = added if status == "new" else modified
            recipes.append(Recipe(title, anchor, add_badge_to_article(article, status, changed),
                                  name, added, modified, status, ingredients))
        recipes.sort(key=lambda r: r.title.lower())
        chapters.append((name, recipes))
    return chapters


# --------------------------------------------------------------------------- shopping list

AISLE_ORDER = ["Produce", "Dairy & eggs", "Meat & fish", "Protein & supplements", "Canned & jarred",
               "Grains & baking", "Spices & seasonings", "Nuts, seeds & dried fruit", "Other"]


def load_shopping_catalog() -> list[tuple[str, str, str]]:
    """(item, aisle, phrase) triples from shopping-items.txt, longest phrase first."""
    entries = []
    if not SHOPPING_FILE.exists():
        return entries
    for line in SHOPPING_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3:
            print(f"  warning: ignoring malformed line in {SHOPPING_FILE.name}: {line}", file=sys.stderr)
            continue
        item, aisle, phrases = parts
        for phrase in phrases.split(","):
            if phrase.strip():
                entries.append((item, aisle, phrase.strip().lower()))
    entries.sort(key=lambda e: len(e[2]), reverse=True)
    return entries


def clean_ingredient(text: str) -> str:
    """Strip amounts, units and notes so an unknown ingredient still reads well on the list."""
    t = re.sub(r"\(.*?\)", "", text)
    t = t.split(",")[0]
    t = re.sub(r"^[\d\s/.\u00bc-\u00be\u2150-\u215e\u2013\u2014+\-–~≈]+", "", t)
    t = re.sub(r"^(cups?|tbsp|tsp|teaspoons?|tablespoons?|oz|g|lbs?|cans?|cloves?|scoops?|pinch of|large|medium|small)\b\s*",
               "", t, flags=re.I)
    return t.strip().capitalize() or text


def match_ingredient(text: str, catalog) -> list[tuple[str, str]]:
    """All catalog items mentioned in one ingredient line, e.g. "Salt & black pepper" -> 2 items."""
    low = text.lower()
    taken = [False] * len(low)
    found = []
    for item, aisle, phrase in catalog:
        for m in re.finditer(r"(?<![\w-])" + re.escape(phrase) + r"(?![\w-])", low):
            if any(taken[m.start():m.end()]):
                continue
            for i in range(m.start(), m.end()):
                taken[i] = True
            if (item, aisle) not in found:
                found.append((item, aisle))
    return found


def build_shopping_list(all_recipes: list[Recipe]) -> str:
    catalog = load_shopping_catalog()
    uses: dict[tuple[str, str], list[Recipe]] = {}
    for r in all_recipes:
        for line in r.ingredients:
            matches = match_ingredient(line, catalog)
            if not matches:
                matches = [(clean_ingredient(line), "Other")]
                print(f"::warning::Shopping list: no match for '{line}' in {r.title}; "
                      f"add it to {SHOPPING_FILE.name}", file=sys.stderr)
            for key in matches:
                if key[1] == "skip":
                    continue
                if r not in uses.setdefault(key, []):
                    uses[key].append(r)
    if not uses:
        return ""

    def aisle_rank(aisle: str) -> int:
        return AISLE_ORDER.index(aisle) if aisle in AISLE_ORDER else len(AISLE_ORDER)

    def render(items, everyday: bool) -> str:
        by_aisle: dict[str, list] = {}
        for (item, aisle), rs in items:
            by_aisle.setdefault(aisle, []).append((item, rs))
        out = []
        for aisle in sorted(by_aisle, key=aisle_rank):
            rows = []
            for item, rs in sorted(by_aisle[aisle], key=lambda x: x[0].lower()):
                if everyday:
                    note = f'<span class="sl-note">{len(rs)} recipes</span>'
                else:
                    links = ", ".join(f'<a href="#{r.anchor}">{html.escape(r.title)}</a>' for r in rs)
                    note = f'<span class="sl-note">for {links}</span>'
                rows.append(f"<li>{html.escape(item)} {note}</li>")
            out.append(f'<div class="sl-aisle"><h3>{html.escape(aisle)}</h3><ul>{"".join(rows)}</ul></div>')
        return "".join(out)

    everyday = [(k, v) for k, v in uses.items() if len(v) >= 2]
    occasional = [(k, v) for k, v in uses.items() if len(v) < 2]
    return (
        '<section class="shopping-list" id="shopping-list"><h1>Shopping list</h1>'
        '<p class="intro-line">Built from every recipe in this book, so it stays up to date as recipes are added or changed.</p>'
        '<h2>Everyday basics</h2><p class="sl-explain">Used in two or more recipes. Worth keeping stocked.</p>'
        f'<div class="sl-columns">{render(everyday, True)}</div>'
        '<h2>Occasional items</h2><p class="sl-explain">Needed for one recipe. Add them to your basket when you plan to make it.</p>'
        f'<div class="sl-columns">{render(occasional, False)}</div>'
        "</section>"
    )


# --------------------------------------------------------------------------- document

def build_html(title: str, subtitle: str, tagline: str, byline: str, recent_days: int) -> tuple[str, int]:
    now = dt.datetime.now(dt.timezone.utc)
    use_git = git_history_available()
    if not use_git:
        print("  note: no full git history found; New/Updated badges are disabled", file=sys.stderr)
    chapters = collect(now, recent_days, use_git)
    all_recipes = [r for _, rs in chapters for r in rs]
    count = len(all_recipes)

    modified = [r.modified for r in all_recipes if r.modified]
    last_updated = max(modified) if modified else now

    recent = [r for r in all_recipes if r.status]
    recent.sort(key=lambda r: (r.added if r.status == "new" else r.modified) or now, reverse=True)

    def toc_link(r: Recipe) -> str:
        return f'<li><a href="#{r.anchor}">{html.escape(r.title)} {badge(r.status)}</a></li>'

    shopping = build_shopping_list(all_recipes)

    toc = []
    if shopping:
        toc.append('<ul class="toc-special"><li><a href="#shopping-list">Shopping list</a></li></ul>')
    if recent:
        toc.append('<ul class="toc-special"><li><a href="#whats-new">'
                   f'New &amp; updated in the last {recent_days} days ({len(recent)})</a></li></ul>')
    for name, recipes in chapters:
        toc.append(f"<h2>{html.escape(name)}</h2><ul>")
        toc += [toc_link(r) for r in recipes]
        toc.append("</ul>")

    whats_new = ""
    if recent:
        rows = []
        for r in recent:
            when = r.added if r.status == "new" else r.modified
            rows.append(
                f'<li>{badge(r.status)} <a href="#{r.anchor}">{html.escape(r.title)}</a>'
                f' <span class="wn-meta">{html.escape(r.topic)} &middot; {fmt_date(when)}</span></li>'
            )
        whats_new = (f'<section class="whats-new" id="whats-new"><h1>New &amp; updated</h1>'
                     f'<p class="intro">Recipes added or changed in the last {recent_days} days.</p>'
                     f'<ul>{"".join(rows)}</ul></section>')

    body = []
    for name, recipes in chapters:
        n = len(recipes)
        body.append(
            f'<section class="topic-divider"><h1>{html.escape(name)}</h1>'
            f'<p>{n} recipe{"s" if n != 1 else ""}</p></section>'
        )
        body += [r.fragment for r in recipes]

    intro = INTRO_FILE.read_text(encoding="utf-8") if INTRO_FILE.exists() else ""

    cover_bg = f' style="background-image: url(\'{COVER_IMAGE.as_uri()}\')"' if COVER_IMAGE.exists() else ""
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title></head>
<body>
<section class="cover"{cover_bg}>
  <div class="cover-text">
    <h1>{html.escape(title)}</h1>
    <p class="subtitle">{html.escape(subtitle)}</p>
    <p class="tagline">{html.escape(tagline)}</p>
    <p class="byline">{html.escape(byline)}</p>
  </div>
  <p class="cover-footer">{count} recipes &middot; Last updated {fmt_date(last_updated)}</p>
</section>
{intro}
{shopping}
<section class="toc"><h1>Contents</h1>{''.join(toc)}</section>
{whats_new}
{''.join(body)}
</body></html>"""
    return doc, count


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", default=str(ROOT / "dist" / "recipe-book.pdf"))
    ap.add_argument("--title", default=DEFAULT_TITLE)
    ap.add_argument("--subtitle", default=DEFAULT_SUBTITLE)
    ap.add_argument("--tagline", default=DEFAULT_TAGLINE)
    ap.add_argument("--byline", default=DEFAULT_BYLINE)
    ap.add_argument("--recent-days", type=int, default=30, help="window for New/Updated badges (default 30)")
    ap.add_argument("--html-only", action="store_true", help="write the combined HTML next to the PDF path and stop")
    args = ap.parse_args()

    if not RECIPES_DIR.is_dir():
        print(f"No recipes folder at {RECIPES_DIR}", file=sys.stderr)
        return 1

    doc, count = build_html(args.title, args.subtitle, args.tagline, args.byline, args.recent_days)
    if count == 0:
        print("No recipes found; nothing to build.", file=sys.stderr)
        return 1

    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".html").write_text(doc, encoding="utf-8")
    if args.html_only:
        print(f"Wrote {out.with_suffix('.html')} ({count} recipes)")
        return 0

    from weasyprint import CSS, HTML  # imported late so --html-only works without it

    HTML(string=doc, base_url=str(ROOT)).write_pdf(out, stylesheets=[CSS(filename=str(BOOK_CSS))])
    print(f"Wrote {out} ({count} recipes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
