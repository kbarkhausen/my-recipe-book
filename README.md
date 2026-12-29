# My Recipe Book

Recipes live as HTML files, grouped by topic. A GitHub Action compiles them into one PDF
(cover, table of contents, a chapter per topic) and uploads it to my website whenever a recipe changes.

## Layout

```
recipes/
  breakfast/
    banana-cottage-cheese-bread.html
    images/banana-cottage-cheese-bread.jpg
  main-dishes/
  snacks/
  desserts/
  drinks/
  order.txt         # chapter order
assets/
  recipe.css        # styling when you open a recipe in a browser
  book.css          # styling for the PDF
templates/
  recipe-template.html
scripts/
  build_book.py     # HTML -> PDF
  deploy.sh         # uploads the PDF to the website
  fetch_post.py     # Instagram/YouTube link -> caption and transcript
tests/              # tests for fetch_post.py
```

## Adding a recipe

1. Copy `templates/recipe-template.html` into a topic folder, e.g. `recipes/snacks/salsa.html`.
2. Put its photo in that folder's `images/` subfolder and point the `<img src>` at it.
3. Fill in the template and delete the optional sections you don't need.
4. Commit and push to `main`. The **Build recipe book** action builds the PDF and uploads it.

Every recipe uses the same layout, in the PDF and when opened in a browser:

| Part | Required | Looks like |
|---|---|---|
| `recipe-header` | yes | Title, badge if new/updated, and a short `summary`: the expected result, why it tastes good and why it's healthy |
| *Before you start* | automatic | The build adds a checkable list of everything needed (no amounts) right after the header, from the ingredients and `shopping-items.txt` |
| `recipe-photo` | yes | Full-width photo |
| `meta` | yes | Quick-facts strip (Serves, Prep, Cook, Yield...) |
| `recipe-body` › `ingredients` + `steps` | yes | Ingredients checklist on the left, numbered preparation steps on the right |
| `tips` | no | Green card for tips, variations, consistency fixes |
| `nutrition` | yes | Last section: estimated macros and key micronutrients for one typical serving |
| `storage` | no | Blue card; `<p class="important">` inside it is a red safety callout |
| `notes` | no | Orange card for background and sources |
| `variation` | no | A second version of the recipe (e.g. higher-protein), with its own `recipe-body` |

Inside `ingredients` you can group items with `<h3>` headings ("Dry ingredients", "Optional"), and a
preparation step can contain a short `<ul>` of sub-items.

The build warns (shown on the Actions run) if a recipe is missing a required part.

New topic? Just create a new folder under `recipes/` (e.g. `recipes/main-dishes/`); it becomes a
chapter named "Main Dishes". Chapter order comes from `recipes/order.txt` (one folder name per line); folders not listed there
follow alphabetically.

## Drafting a recipe from an Instagram or YouTube link

```bash
python scripts/fetch_post.py "https://www.instagram.com/reel/..."   # or a YouTube video/Shorts link
```

This writes the caption and transcript to `imports/<site>-<id>/source.md` (ignored by git). Add
`--video` to also save the video, for ingredients that only appear as on-screen text. It uses these
[Apify](https://apify.com) Actors: `apify/instagram-reel-scraper`, `apify/instagram-scraper` (for
`/p/` posts), `streamers/youtube-scraper` and `epctex/youtube-video-downloader`. Each run is capped
at $0.50; change that with `--max-usd`.

**Token:** in Claude cloud sessions, save it in the environment's *Network secrets*, type *Bearer*,
for `api.apify.com`. On your own computer, set the `APIFY_TOKEN` environment variable. Never commit it.

**From `source.md` to a recipe:** copy the template and follow the steps above, and

- rewrite the recipe in your own words, without references to the creator or lines that only make
  sense in the video, and drop exaggerated claims;
- fold tips and variations into the steps, and say in the steps when each ingredient goes in;
- calculate the macros from the ingredients (USDA values) instead of copying the ones in the post;
- never guess a missing amount: check the video, or ask;
- use your own photo or an illustration, not a frame from the video.

Private posts don't work, and Instagram `/share/` links must be opened in a browser first to get the
full address. Tests: `python -m unittest discover tests`.

## Fonts

The book uses Atkinson Hyperlegible (in `assets/fonts/`, SIL Open Font License), a typeface
designed for easy reading.

## Building locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # WeasyPrint also needs Pango: `brew install pango` on macOS
python scripts/build_book.py        # -> dist/recipe-book.pdf
```

`--title`, `--subtitle` and `--byline` change the cover text; `--html-only` writes just the combined HTML.

## What the book shows

- **Cover**: `assets/cover.jpg` as the background (a portrait photo with a light fade at the top and bottom), the title, description,
  byline, recipe count and the date the most recent recipe was last changed.
- **Intro**: `intro.html` at the top of the repo, printed right after the cover. Edit it like any recipe.
- **Shopping list**: generated on every build from all recipes' ingredients. Items used in two or
  more recipes are "Everyday basics"; the rest are "Occasional items" with links to the recipe.
  `shopping-items.txt` maps ingredient wording to a shopping item and aisle; anything it doesn't
  know yet still appears under "Other" and the build prints a warning so it can be added.
- **Contents**: every recipe links to its page. A "New & updated" entry at the top links to a page
  listing recipes added or changed in the last 30 days (`--recent-days` to change).
- **Badges**: those recent recipes carry a green "New" or orange "Updated" badge in the contents and
  on their own page. Dates come from git history, so they only show when the full history is checked
  out (the workflow does this).

## Publishing to the website

The workflow runs on every push to `main` that touches recipes, styles or scripts, and can also be
run by hand from the Actions tab. The PDF is always attached to the run as an artifact. To also
upload it, set the repository **variable** `DEPLOY_METHOD` (Settings › Secrets and variables ›
Actions › Variables) and add the matching **secrets**:

| `DEPLOY_METHOD` | Use when | Secrets |
|---|---|---|
| `sftp` | You can SSH into the web server | `DEPLOY_SSH_HOST`, `DEPLOY_SSH_USER`, `DEPLOY_SSH_KEY` (private key), `DEPLOY_REMOTE_PATH`, optional `DEPLOY_SSH_PORT` |
| `ftp` | Shared hosting with FTP only | `DEPLOY_FTP_HOST`, `DEPLOY_FTP_USER`, `DEPLOY_FTP_PASSWORD`, `DEPLOY_REMOTE_PATH` |
| `site-repo` | Your site (Cloudflare Pages, GitHub Pages, Netlify…) is built from a GitHub repo: the PDF is committed into that repo at `DEPLOY_REMOTE_PATH` and the host redeploys | secret `DEPLOY_SITE_TOKEN` (fine-grained token, Contents: read and write on that repo), optional `DEPLOY_REMOTE_PATH` (default `public/assets/My Recipe Book.pdf`), variable `DEPLOY_SITE_REPO` (`owner/name`), optional variable `DEPLOY_SITE_BRANCH` |
| `cloudflare-pages` | Site is on Cloudflare: the book gets its own Pages site at `https://<project>.pages.dev/recipe-book.pdf` | `CLOUDFLARE_API_TOKEN` (permission *Cloudflare Pages: Edit*), `CLOUDFLARE_ACCOUNT_ID`; optional variable `CLOUDFLARE_PAGES_PROJECT` (default `barkhausen-recipe-book`) |
| `github-pages` | Site is built from another GitHub repo | `DEPLOY_PAGES_REPO` (`owner/name`), `DEPLOY_PAGES_TOKEN` (fine-grained token, Contents: write), `DEPLOY_REMOTE_PATH`, optional `DEPLOY_PAGES_BRANCH` |

`DEPLOY_REMOTE_PATH` is the full destination including the file name, e.g.
`/var/www/html/recipe-book.pdf` or `files/recipe-book.pdf`.

Optional variable `BOOK_TITLE` sets the cover title.
