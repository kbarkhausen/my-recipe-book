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
    recipe (e.g. recipes/snacks/images/guacamole.jpg).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
RECIPES_DIR = ROOT / "recipes"
BOOK_CSS = ROOT / "assets" / "book.css"


def topic_title(folder: str) -> str:
    return re.sub(r"[-_]+", " ", folder).strip().title()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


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


def load_recipe(path: Path, anchor: str) -> tuple[str, str]:
    """Return (title, html fragment) for a recipe file, with image paths made absolute."""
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

    for img in article.find_all("img", src=True):
        src = img["src"]
        if not re.match(r"^[a-z]+:", src):
            target = (path.parent / src).resolve()
            if not target.exists():
                print(f"  warning: {path.relative_to(ROOT)} references missing image {src}", file=sys.stderr)
            img["src"] = target.as_uri()
    for tag in article.find_all(["script", "link", "style"]):
        tag.decompose()
    return title, str(article)


def build_html(title: str, subtitle: str) -> tuple[str, int]:
    chapters = []
    count = 0
    for tdir in topic_dirs(RECIPES_DIR):
        files = sorted(tdir.glob("*.html"))
        if not files:
            continue
        recipes = []
        for f in files:
            anchor = f"{slugify(tdir.name)}--{slugify(f.stem)}"
            rtitle, fragment = load_recipe(f, anchor)
            recipes.append((rtitle, anchor, fragment))
            count += 1
        recipes.sort(key=lambda r: r[0].lower())
        chapters.append((topic_title(tdir.name), recipes))

    toc = []
    body = []
    for name, recipes in chapters:
        toc.append(f"<h2>{html.escape(name)}</h2><ul>")
        toc += [f'<li><a href="#{a}">{html.escape(t)}</a></li>' for t, a, _ in recipes]
        toc.append("</ul>")
        n = len(recipes)
        body.append(
            f'<section class="topic-divider"><h1>{html.escape(name)}</h1>'
            f'<p>{n} recipe{"s" if n != 1 else ""}</p></section>'
        )
        body += [frag for _, _, frag in recipes]

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title></head>
<body>
<section class="cover">
  <h1>{html.escape(title)}</h1>
  <p>{html.escape(subtitle)}</p>
  <p>{count} recipes &middot; updated {dt.date.today():%B %-d, %Y}</p>
</section>
<section class="toc"><h1>Contents</h1>{''.join(toc)}</section>
{''.join(body)}
</body></html>"""
    return doc, count


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", default=str(ROOT / "dist" / "recipe-book.pdf"))
    ap.add_argument("--title", default="My Recipe Book")
    ap.add_argument("--subtitle", default="Family favorites, collected and cooked")
    ap.add_argument("--html-only", action="store_true", help="write the combined HTML next to the PDF path and stop")
    args = ap.parse_args()

    if not RECIPES_DIR.is_dir():
        print(f"No recipes folder at {RECIPES_DIR}", file=sys.stderr)
        return 1

    doc, count = build_html(args.title, args.subtitle)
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
