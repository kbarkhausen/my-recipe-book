#!/usr/bin/env bash
# Upload the built PDF to your personal website.
#
# Pick a method with the DEPLOY_METHOD repository variable
# (Settings > Secrets and variables > Actions > Variables) and add the
# secrets that method needs. Leave DEPLOY_METHOD unset to only build the PDF
# and keep it as a workflow artifact.
#
#   sftp          Any server you can SSH into (VPS, most paid hosts).
#                 Secrets: DEPLOY_SSH_HOST, DEPLOY_SSH_USER, DEPLOY_SSH_KEY,
#                          DEPLOY_REMOTE_PATH  (e.g. /var/www/html/recipes/recipe-book.pdf)
#                 Optional: DEPLOY_SSH_PORT (default 22)
#
#   ftp           Classic shared hosting that only offers FTP/FTPS.
#                 Secrets: DEPLOY_FTP_HOST, DEPLOY_FTP_USER, DEPLOY_FTP_PASSWORD,
#                          DEPLOY_REMOTE_PATH  (e.g. /public_html/recipe-book.pdf)
#
#   site-repo     (same as github-pages) Commit the PDF into the GitHub repo your website is
#                 built from, e.g. a Cloudflare Pages or GitHub Pages site. The host redeploys
#                 the site by itself after the commit. DEPLOY_SITE_REPO / DEPLOY_SITE_TOKEN /
#                 DEPLOY_SITE_BRANCH can be used instead of the DEPLOY_PAGES_* names.
#                 DEPLOY_REMOTE_PATH defaults to public/assets/My Recipe Book.pdf (the public
#                 folder of a React/Vite site, served as https://<site>/assets/My%20Recipe%20Book.pdf).
#
#   github-pages  A site built from another GitHub repo (e.g. you.github.io).
#                 Secrets: DEPLOY_PAGES_REPO   (owner/name),
#                          DEPLOY_PAGES_TOKEN  (fine-grained token with Contents: write on that repo),
#                          DEPLOY_REMOTE_PATH  (path inside that repo, e.g. files/recipe-book.pdf)
#                 Optional: DEPLOY_PAGES_BRANCH (default: the repo's default branch)
#
#   cloudflare-pages  Publishes the book as its own Cloudflare Pages site
#                 (https://<project>.pages.dev/recipe-book.pdf, plus a small landing page).
#                 Secrets: CLOUDFLARE_API_TOKEN (token with "Cloudflare Pages: Edit"),
#                          CLOUDFLARE_ACCOUNT_ID
#                 Optional variable: CLOUDFLARE_PAGES_PROJECT (default: barkhausen-recipe-book)
#
# Usage: scripts/deploy.sh path/to/recipe-book.pdf
set -euo pipefail

PDF="${1:?usage: deploy.sh path/to/recipe-book.pdf}"
METHOD="${DEPLOY_METHOD:-}"
[[ -f "$PDF" ]] || { echo "PDF not found: $PDF" >&2; exit 1; }

need() {
  local missing=0
  for v in "$@"; do
    if [[ -z "${!v:-}" ]]; then echo "::error::Missing secret $v for DEPLOY_METHOD=$METHOD" >&2; missing=1; fi
  done
  [[ $missing -eq 0 ]] || exit 1
}

case "$METHOD" in
  "")
    echo "DEPLOY_METHOD is not set; skipping upload. The PDF is available as a workflow artifact."
    ;;

  sftp)
    need DEPLOY_SSH_HOST DEPLOY_SSH_USER DEPLOY_SSH_KEY DEPLOY_REMOTE_PATH
    port="${DEPLOY_SSH_PORT:-22}"
    keyfile="$(mktemp)"; trap 'rm -f "$keyfile"' EXIT
    printf '%s\n' "$DEPLOY_SSH_KEY" > "$keyfile"; chmod 600 "$keyfile"
    mkdir -p ~/.ssh
    ssh-keyscan -p "$port" -H "$DEPLOY_SSH_HOST" >> ~/.ssh/known_hosts 2>/dev/null
    remote_dir="$(dirname "$DEPLOY_REMOTE_PATH")"
    ssh -i "$keyfile" -p "$port" "$DEPLOY_SSH_USER@$DEPLOY_SSH_HOST" "mkdir -p '$remote_dir'"
    scp -i "$keyfile" -P "$port" "$PDF" "$DEPLOY_SSH_USER@$DEPLOY_SSH_HOST:$DEPLOY_REMOTE_PATH"
    echo "Uploaded to $DEPLOY_SSH_HOST:$DEPLOY_REMOTE_PATH"
    ;;

  ftp)
    need DEPLOY_FTP_HOST DEPLOY_FTP_USER DEPLOY_FTP_PASSWORD DEPLOY_REMOTE_PATH
    command -v lftp >/dev/null || { sudo apt-get update -qq && sudo apt-get install -y -qq lftp; }
    remote_dir="$(dirname "$DEPLOY_REMOTE_PATH")"
    lftp -u "$DEPLOY_FTP_USER","$DEPLOY_FTP_PASSWORD" "$DEPLOY_FTP_HOST" <<EOF
set ftp:ssl-allow yes
mkdir -pf "$remote_dir"
put "$PDF" -o "$DEPLOY_REMOTE_PATH"
bye
EOF
    echo "Uploaded to ftp://$DEPLOY_FTP_HOST$DEPLOY_REMOTE_PATH"
    ;;

  github-pages|site-repo)
    DEPLOY_PAGES_REPO="${DEPLOY_PAGES_REPO:-${DEPLOY_SITE_REPO:-}}"
    DEPLOY_PAGES_TOKEN="${DEPLOY_PAGES_TOKEN:-${DEPLOY_SITE_TOKEN:-}}"
    DEPLOY_PAGES_BRANCH="${DEPLOY_PAGES_BRANCH:-${DEPLOY_SITE_BRANCH:-}}"
    if [[ "$METHOD" == site-repo && -z "${DEPLOY_REMOTE_PATH:-}" ]]; then
      DEPLOY_REMOTE_PATH="public/assets/My Recipe Book.pdf"
    fi
    need DEPLOY_PAGES_REPO DEPLOY_PAGES_TOKEN DEPLOY_REMOTE_PATH
    workdir="$(mktemp -d)"; trap 'rm -rf "$workdir"' EXIT
    branch_args=()
    [[ -n "${DEPLOY_PAGES_BRANCH:-}" ]] && branch_args=(--branch "$DEPLOY_PAGES_BRANCH")
    git clone --depth 1 "${branch_args[@]}" \
      "https://x-access-token:${DEPLOY_PAGES_TOKEN}@github.com/${DEPLOY_PAGES_REPO}.git" "$workdir/site"
    mkdir -p "$workdir/site/$(dirname "$DEPLOY_REMOTE_PATH")"
    cp "$PDF" "$workdir/site/$DEPLOY_REMOTE_PATH"
    cd "$workdir/site"
    git add "$DEPLOY_REMOTE_PATH"
    if git diff --cached --quiet; then
      echo "PDF unchanged on the website; nothing to push."
    else
      git -c user.name="recipe-book-bot" -c user.email="recipe-book-bot@users.noreply.github.com" \
        commit -m "Update recipe book PDF"
      git push
      echo "Pushed $DEPLOY_REMOTE_PATH to $DEPLOY_PAGES_REPO"
    fi
    ;;

  cloudflare-pages)
    need CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID
    export CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID WRANGLER_SEND_METRICS=false
    project="${CLOUDFLARE_PAGES_PROJECT:-barkhausen-recipe-book}"
    site="$(mktemp -d)"; trap 'rm -rf "$site"' EXIT
    cp "$PDF" "$site/recipe-book.pdf"
    cat > "$site/index.html" <<'HTML'
<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>My Recipe Book</title>
<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem;color:#2b2b2b;line-height:1.5}
a.btn{display:inline-block;background:#7a3e1d;color:#fff;padding:.8rem 1.4rem;border-radius:.5rem;text-decoration:none;font-weight:600}</style>
</head><body>
<h1>My Recipe Book</h1>
<p>High-protein, healthy recipes, curated and improved by Klaus Barkhausen. Every recipe was found online,
tested in my kitchen, improved for flavor, taste and nutrition, and added only when it was a real hit.</p>
<p><a class="btn" href="recipe-book.pdf">Open the recipe book (PDF)</a></p>
</body></html>
HTML
    # Create the Pages project the first time; ignore the error if it already exists.
    npx --yes wrangler@4 pages project create "$project" --production-branch main >/dev/null 2>&1 || true
    npx --yes wrangler@4 pages deploy "$site" --project-name "$project" --branch main --commit-dirty=true
    echo "Published. The book is at <your Pages URL>/recipe-book.pdf (usually https://$project.pages.dev/recipe-book.pdf; Cloudflare adds a suffix if that name was taken)."
    ;;

  *)
    echo "::error::Unknown DEPLOY_METHOD '$METHOD' (use sftp, ftp, site-repo, github-pages or cloudflare-pages)" >&2
    exit 1
    ;;
esac
