from __future__ import annotations

import httpx


class SlackError(Exception):
    pass


def post_webhook(url: str, payload: dict, timeout: float = 15.0) -> None:
    """POST to a Slack incoming webhook. Slack answers 200 with body 'ok' on success,
    and a 4xx with a plain-text reason (e.g. 'invalid_blocks') otherwise."""
    try:
        resp = httpx.post(url, json=payload, timeout=timeout)
    except httpx.HTTPError as e:
        raise SlackError(f"request failed: {e}") from e
    if resp.status_code != 200 or resp.text.strip() != "ok":
        raise SlackError(f"HTTP {resp.status_code}: {resp.text.strip()[:200]}")
