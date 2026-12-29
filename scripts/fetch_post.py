#!/usr/bin/env python3
"""Fetch the caption, transcript and (optionally) video of a recipe post through Apify.

    python scripts/fetch_post.py "https://www.instagram.com/reel/ABC123/"
    python scripts/fetch_post.py --video "https://youtu.be/dQw4w9WgXcQ"

Writes source.md (what to draft the recipe from), raw.json and, with --video, video.mp4 to
imports/<site>-<id>/, which git ignores. Standard library only.

The Apify token is sent as an Authorization header. In a Claude cloud session it is saved as a
network secret for api.apify.com and added after the request leaves the machine, so nothing needs
to be set here. Anywhere else, set the APIFY_TOKEN environment variable.
"""
import argparse
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.apify.com/v2"
API_HOST = "api.apify.com"
ROOT = Path(__file__).resolve().parent.parent
RUN_SECONDS = 280  # Apify drops a synchronous request after 300 seconds.


class FetchError(Exception):
    """A problem worth showing as one plain sentence."""


def parse_link(link):
    """Return (site, id, clean_url). Tracking parameters are dropped."""
    link = link.strip()
    if "://" not in link:
        link = "https://" + link
    url = urllib.parse.urlparse(link)
    host = re.sub(r"^(www|m|music)\.", "", (url.hostname or "").lower())
    parts = [p for p in url.path.split("/") if p]

    if host in ("instagram.com", "instagr.am"):
        if "share" in parts[:1]:
            return parse_link(resolve_share("https://www.instagram.com/" + "/".join(parts)))
        for i, part in enumerate(parts[:-1]):
            if part in ("reel", "reels", "p", "tv") and re.fullmatch(r"[\w-]+", parts[i + 1]):
                kind = "p" if part == "p" else "reel"
                code = parts[i + 1]
                return "instagram", code, f"https://www.instagram.com/{kind}/{code}/"
    elif host in ("youtube.com", "youtube-nocookie.com", "youtu.be"):
        video = None
        if host == "youtu.be":
            video = parts[0] if parts else None
        elif parts[:1] == ["watch"]:
            video = urllib.parse.parse_qs(url.query).get("v", [None])[0]
        elif len(parts) > 1 and parts[0] in ("shorts", "live", "embed"):
            video = parts[1]
        if video and re.fullmatch(r"[\w-]{11}", video):
            return "youtube", video, f"https://www.youtube.com/watch?v={video}"
    raise FetchError(f"Not an Instagram post/reel or YouTube video link: {link}")


def resolve_share(url):
    """Follow an Instagram share link to the post it stands for (no token is sent)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=30) as response:
            final = response.geturl()
    except (urllib.error.URLError, TimeoutError) as err:
        final = None
        print(f"Instagram answered: {err}", file=sys.stderr)
    if not final or "/share/" in final:
        raise FetchError("Could not open this Instagram share link. Open it in a browser and use the "
                         "instagram.com/reel/... or /p/... address it lands on.")
    return final


def call(url, payload=None):
    """GET or POST to Apify and return the open response."""
    if urllib.parse.urlparse(url).hostname != API_HOST:
        raise FetchError(f"Refusing to send the Apify token to another host: {url}")
    # The placeholder is replaced on the way out where the token is saved as a network secret.
    token = os.environ.get("APIFY_TOKEN") or "apify_api_placeholder"
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")  # never follows a redirect
    try:
        return urllib.request.urlopen(request, timeout=RUN_SECONDS + 40)
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            detail = body[:300] or err.reason
        if err.code == 401:
            detail += " (Is the Apify token saved, and has it expired?)"
        raise FetchError(f"Apify answered {err.code}: {detail}") from err
    except (urllib.error.URLError, TimeoutError) as err:
        raise FetchError(f"Could not reach Apify: {getattr(err, 'reason', err)}") from err


def run_actor(actor, payload, max_usd):
    """Run an Apify Actor, wait for it, and return its first usable result."""
    query = urllib.parse.urlencode({"timeout": RUN_SECONDS, "maxTotalChargeUsd": max_usd})
    url = f"{API}/actors/{actor}/run-sync-get-dataset-items?{query}"
    print(f"Running {actor.replace('~', '/')} (cost limit ${max_usd:g})...", file=sys.stderr)
    with call(url, payload) as response:
        items = json.load(response)
    items = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    good = [i for i in items if not i.get("error")]
    if good:
        return good[0]
    if items:
        reason = items[0].get("errorDescription") or items[0].get("note") or items[0]["error"]
        raise FetchError(f"{actor.replace('~', '/')} could not read the post: {reason}")
    raise FetchError(f"{actor.replace('~', '/')} returned nothing. The post may be private or deleted.")


def srt_to_text(srt):
    """Drop numbering, timestamps, tags and the repeated lines of auto-generated captions."""
    lines = []
    for line in srt.replace("\r", "").split("\n"):
        line = re.sub(r"<[^>]+>", "", line).strip()
        if not line or line.isdigit() or "-->" in line:
            continue
        if not lines or lines[-1] != line:
            lines.append(line)
    return "\n".join(lines)


def download(url, target):
    with call(url) as response, open(target, "wb") as out:
        shutil.copyfileobj(response, out)
    print(f"Saved {target}", file=sys.stderr)


def fetch_instagram(url, folder, video, max_usd):
    if "/p/" in url:
        # Photo posts, carousels and videos shared as posts. The caption is all this one gives.
        post = run_actor("apify~instagram-scraper",
                         {"directUrls": [url], "resultsType": "posts", "resultsLimit": 1}, max_usd)
        if post.get("type") != "Video":
            if video:
                print("This post is not a video, so there is none to save.", file=sys.stderr)
            return normal_instagram(post), post
        url = url.replace("/p/", "/reel/")
    post = run_actor("apify~instagram-reel-scraper",
                     {"username": [url], "resultsLimit": 1, "includeTranscript": True,
                      "includeDownloadedVideo": video}, max_usd)
    if video:
        saved = post.get("downloadedVideo")
        if saved:
            download(saved, folder / "video.mp4")
        else:
            print("Apify returned no saved video.", file=sys.stderr)
    return normal_instagram(post), post


def normal_instagram(post):
    return {"title": "", "author": post.get("ownerUsername"), "date": post.get("timestamp"),
            "caption": post.get("caption"), "transcript": post.get("transcript")}


def fetch_youtube(url, folder, video, max_usd):
    post = run_actor("streamers~youtube-scraper",
                     {"startUrls": [{"url": url}], "maxResults": 1,
                      "transcriptionAndSubtitle": "TRANSCRIPTION_AS_FALLBACK",
                      "subtitlesLanguage": "any", "subtitlesFormat": "srt"}, max_usd)
    subtitles = [s for s in post.get("subtitles") or [] if s.get("srt")]
    # English first, then subtitles a person wrote over auto-generated ones.
    subtitles.sort(key=lambda s: (not str(s.get("language", "")).startswith("en"),
                                  s.get("type") == "auto_generated"))
    transcript = srt_to_text(subtitles[0]["srt"]) if subtitles else None
    if not transcript and post.get("transcriptionUrl"):
        with call(post["transcriptionUrl"]) as response:
            transcript = response.read().decode("utf-8", "replace")
    if video:
        result = run_actor("epctex~youtube-video-downloader",
                           {"startUrls": [url], "quality": "720", "storageType": "apify"}, max_usd)
        output = result.get("output")
        saved = output.get("url") if isinstance(output, dict) else output
        if saved:
            download(saved, folder / "video.mp4")
        else:
            print("Apify returned no saved video.", file=sys.stderr)
    return {"title": post.get("title"), "author": post.get("channelName"), "date": post.get("date"),
            "caption": post.get("text"), "transcript": transcript}, post


def to_markdown(url, post):
    return "\n".join([
        f"# {post['title'] or 'Recipe post'}", "",
        f"- Link: {url}", f"- By: {post['author'] or 'unknown'}", f"- Date: {post['date'] or 'unknown'}",
        "", "## Caption", "", post["caption"] or "(none)",
        "", "## Transcript", "", post["transcript"] or "(none)", ""])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fetch a recipe post through Apify.")
    parser.add_argument("link", help="Instagram post/reel or YouTube video/Shorts link")
    parser.add_argument("--video", action="store_true", help="also save the video (costs more)")
    parser.add_argument("--max-usd", type=float, default=0.5,
                        help="most each Apify run may cost, in dollars (default 0.50)")
    parser.add_argument("--out", type=Path, default=ROOT / "imports", help="output folder")
    args = parser.parse_args(argv)
    try:
        site, post_id, url = parse_link(args.link)
        folder = args.out / f"{site}-{post_id}"
        folder.mkdir(parents=True, exist_ok=True)
        fetch = fetch_instagram if site == "instagram" else fetch_youtube
        post, raw = fetch(url, folder, args.video, args.max_usd)
    except FetchError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    (folder / "raw.json").write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "source.md").write_text(to_markdown(url, post), encoding="utf-8")
    if not post["caption"] and not post["transcript"]:
        print("Warning: no caption and no transcript. Try again with --video.", file=sys.stderr)
    print(folder / "source.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
