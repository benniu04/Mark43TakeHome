"""Entry point: `uv run hn-digest` (or `python -m hn_digest`)."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .cache import JsonCache
from .hn import add_descriptions, fetch_top_stories
from .llm import DigestLLM, LLMUnavailable
from .models import Digest, Section, Story
from .render import to_markdown, to_slack
from .slack import SlackError, post_webhook

log = logging.getLogger("hn_digest")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Post a daily Hacker News digest to Slack.")
    p.add_argument("--limit", type=int, default=20, help="number of top stories (default 20)")
    p.add_argument("--out", type=Path, default=Path("digest.md"), help="Markdown output file")
    p.add_argument("--cache", type=Path, default=Path(".cache/llm_cache.json"), help="LLM cache file")
    p.add_argument("--no-cache", action="store_true", help="ignore and don't write the LLM cache")
    p.add_argument("--dry-run", action="store_true", help="build the digest but don't post to Slack")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def build_digest(stories: list[Story], cache: JsonCache) -> tuple[Digest, int]:
    """Returns the digest and how many LLM calls were made."""
    by_id = {s.id: s for s in stories}
    label = date.today().strftime("%A, %B %-d, %Y")
    try:
        llm = DigestLLM(cache)
        blurbs = llm.blurbs(stories, enrich=add_descriptions)
        sections = llm.themes(stories, blurbs)
        return Digest(label, by_id, sections, blurbs), llm.calls
    except LLMUnavailable as e:
        # Still ship something useful: ranked stories with no blurbs and no themes.
        log.warning("LLM unavailable (%s). Building the digest without blurbs or themes.", e)
        fallback = [Section("Top Stories", "🔥", [s.id for s in stories])]
        return Digest(label, by_id, fallback, {}), 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    for noisy in ("httpx", "httpcore", "anthropic"):  # their per-request logs drown ours
        logging.getLogger(noisy).setLevel(logging.WARNING)

    log.info("Fetching top %d Hacker News stories…", args.limit)
    try:
        stories = fetch_top_stories(args.limit)
    except httpx.HTTPError as e:
        log.error("Couldn't reach the Hacker News API: %s", e)
        return 2
    if not stories:
        log.error("Hacker News returned no usable stories")
        return 2
    log.info("Got %d stories", len(stories))

    cache = JsonCache(args.cache, enabled=not args.no_cache)
    digest, calls = build_digest(stories, cache)
    log.info("Digest ready: %d sections, %d/%d blurbs, %d LLM call(s)",
             len(digest.sections), len(digest.blurbs), len(stories), calls)

    markdown = to_markdown(digest)
    args.out.write_text(markdown)  # always keep a local copy
    log.info("Wrote %s", args.out)

    webhook = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if not webhook or args.dry_run:
        reason = "--dry-run" if args.dry_run else "SLACK_WEBHOOK_URL not set"
        log.info("Not posting to Slack (%s); printing the digest.", reason)
        print(markdown)
        return 0

    try:
        post_webhook(webhook, to_slack(digest))
    except SlackError as e:
        log.error("Slack post failed: %s (the digest is still in %s)", e, args.out)
        return 1
    log.info("Posted digest to Slack ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
