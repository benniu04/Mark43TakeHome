"""Hacker News fetching. Pure deterministic code: no LLM involved."""

from __future__ import annotations

import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx

from .models import Story

log = logging.getLogger(__name__)

API = "https://hacker-news.firebaseio.com/v0"
EXCERPT_CHARS = 500
# Over-fetch so dead/deleted/non-story items don't leave us short of `limit`.
BUFFER = 10


def fetch_top_stories(limit: int = 20, client: httpx.Client | None = None) -> list[Story]:
    own_client = client is None
    client = client or httpx.Client(timeout=10.0)
    try:
        ids = _get_json(client, f"{API}/topstories.json")[: limit + BUFFER]
        with ThreadPoolExecutor(max_workers=10) as pool:
            items = list(pool.map(lambda i: _get_item(client, i), ids))
    finally:
        if own_client:
            client.close()

    stories = [s for s in (parse_item(it) for it in items if it) if s][:limit]
    if len(stories) < limit:
        log.warning("Only %d usable stories found (wanted %d)", len(stories), limit)
    return stories  # pool.map preserves order, so HN ranking is kept


def add_descriptions(stories: list[Story]) -> list[Story]:
    """Best effort: grab each linked page's meta description so blurbs are grounded
    in more than the title. Failures (paywalls, bot blocks, timeouts) are ignored."""
    def one(s: Story) -> Story:
        if not s.url:
            return s
        desc = fetch_description(s.url)
        return replace(s, description=desc) if desc else s

    with ThreadPoolExecutor(max_workers=10) as pool:
        out = list(pool.map(one, stories))
    log.info("Found page descriptions for %d/%d linked stories",
             sum(1 for s in out if s.description), sum(1 for s in out if s.url))
    return out


def fetch_description(url: str, timeout: float = 5.0) -> str | None:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; hn-digest/0.1)"}
    try:
        with httpx.stream("GET", url, headers=headers, timeout=timeout,
                          follow_redirects=True) as resp:
            if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
                return None
            head = b""
            for chunk in resp.iter_bytes():  # the <head> is all we need
                head += chunk
                if len(head) > 300_000 or b"</head>" in head.lower():
                    break
    except httpx.HTTPError:
        return None
    parser = _MetaParser()
    parser.feed(head.decode("utf-8", errors="replace"))
    desc = parser.best()
    return html_to_text(desc, 300) if desc else None


class _MetaParser(HTMLParser):
    KEYS = ("og:description", "twitter:description", "description")

    def __init__(self):
        super().__init__()
        self.found: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        if tag != "meta":
            return
        a = {k: v for k, v in attrs if v}
        key = (a.get("property") or a.get("name") or "").lower()
        if key in self.KEYS and a.get("content"):
            self.found.setdefault(key, a["content"])

    def best(self) -> str | None:
        return next((self.found[k] for k in self.KEYS if k in self.found), None)


def _get_json(client: httpx.Client, url: str, retries: int = 1):
    for attempt in range(retries + 1):
        try:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError:
            if attempt == retries:
                raise
            log.debug("Retrying %s", url)


def _get_item(client: httpx.Client, item_id: int) -> dict | None:
    try:
        return _get_json(client, f"{API}/item/{item_id}.json")
    except httpx.HTTPError as e:
        log.warning("Skipping item %s: %s", item_id, e)
        return None


def parse_item(item: dict) -> Story | None:
    """Turn a raw HN item into a Story, or None if it shouldn't be in the digest."""
    if item.get("deleted") or item.get("dead") or not item.get("title"):
        return None
    if item.get("type") not in ("story", "job"):
        return None

    title = item["title"]
    url = item.get("url")
    return Story(
        id=item["id"],
        title=title,
        url=url,
        score=item.get("score", 0),
        comments=item.get("descendants", 0),
        by=item.get("by", "unknown"),
        kind=classify(item),
        domain=domain_of(url),
        text_excerpt=html_to_text(item.get("text"), EXCERPT_CHARS),
    )


def classify(item: dict) -> str:
    if item.get("type") == "job":
        return "job"
    title = item.get("title", "")
    if title.startswith("Ask HN"):
        return "ask"
    if title.startswith("Show HN"):
        return "show"
    return "story"


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).netloc.lower()
    return host.removeprefix("www.") or None


_TAG = re.compile(r"<[^>]+>")


def html_to_text(raw: str | None, max_chars: int) -> str | None:
    """HN `text` fields are HTML fragments; flatten to a short plain-text excerpt."""
    if not raw:
        return None
    text = raw.replace("<p>", "\n\n")
    text = html.unescape(_TAG.sub("", text))
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0] + "…"
    return text or None
