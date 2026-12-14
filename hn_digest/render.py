"""Turn a Digest into a Slack Block Kit payload or Markdown. Deterministic, no LLM."""

from __future__ import annotations

from .models import Digest, Story

# Slack limits: https://api.slack.com/reference/block-kit/blocks
MAX_BLOCKS = 50
MAX_SECTION_TEXT = 3000
MAX_HEADER_TEXT = 150

KIND_LABEL = {"ask": "Ask HN", "show": "Show HN", "job": "Job"}


# ---------- Slack ----------

def slack_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _slack_link(url: str, text: str) -> str:
    safe_url = url.replace("|", "%7C").replace(">", "%3E").replace("<", "%3C")
    return f"<{safe_url}|{slack_escape(text)}>"


def _meta_parts(s: Story) -> list[str]:
    parts = []
    if s.kind != "job":  # job posts have no score or comments
        parts += [f"▲ {s.score}", f"💬 {s.comments}"]
    if s.kind in KIND_LABEL:
        parts.append(KIND_LABEL[s.kind])
    if s.domain:
        parts.append(s.domain)
    return parts


def _story_mrkdwn(s: Story, blurb: str | None) -> str:
    lines = [f"*{_slack_link(s.link, s.title)}*"]
    if blurb:
        lines.append(slack_escape(blurb))
    meta = _meta_parts(s) + [_slack_link(s.hn_url, "discuss")]
    lines.append("_" + "  ·  ".join(meta) + "_")
    text = "\n".join(lines)
    return text if len(text) <= MAX_SECTION_TEXT else text[: MAX_SECTION_TEXT - 1] + "…"


def to_slack(d: Digest) -> dict:
    n = sum(len(sec.story_ids) for sec in d.sections)
    blocks: list[dict] = [
        {"type": "header",
         "text": {"type": "plain_text", "text": f"📰 Hacker News Daily — {d.date_label}"[:MAX_HEADER_TEXT],
                  "emoji": True}},
        {"type": "context",
         "elements": [{"type": "mrkdwn",
                       "text": f"Today's top {n} stories, grouped by theme, with why each one matters."}]},
    ]
    for sec in d.sections:
        blocks.append({"type": "divider"})
        blocks.append({"type": "section",
                       "text": {"type": "mrkdwn", "text": f"{sec.emoji}  *{slack_escape(sec.name)}*"}})
        for sid in sec.story_ids:
            blocks.append({"type": "section",
                           "text": {"type": "mrkdwn",
                                    "text": _story_mrkdwn(d.stories[sid], d.blurbs.get(sid))}})

    if len(blocks) > MAX_BLOCKS:  # can't happen with 20 stories / 4 sections, but don't let Slack 400
        blocks = blocks[: MAX_BLOCKS - 1]
        blocks.append({"type": "context",
                       "elements": [{"type": "mrkdwn", "text": "_…truncated to fit Slack's limits_"}]})

    # `text` is what shows in push notifications and in clients that can't render blocks.
    return {
        "text": f"Hacker News Daily — {d.date_label}: top {n} stories",
        "blocks": blocks,
        # Without these Slack appends link-preview cards for some of the 40 links, which
        # land under the last section and swamp the digest.
        "unfurl_links": False,
        "unfurl_media": False,
    }


# ---------- Markdown ----------

def _md_escape(text: str) -> str:
    return text.replace("[", r"\[").replace("]", r"\]")


def to_markdown(d: Digest) -> str:
    out = [f"# 📰 Hacker News Daily — {d.date_label}", ""]
    for sec in d.sections:
        out += [f"## {sec.emoji} {sec.name}", ""]
        for sid in sec.story_ids:
            s = d.stories[sid]
            out.append(f"- **[{_md_escape(s.title)}]({s.link})**")
            if blurb := d.blurbs.get(sid):
                out.append(f"  {blurb}")
            meta = _meta_parts(s) + [f"[discuss]({s.hn_url})"]
            out.append(f"  <sub>{' · '.join(meta)}</sub>")
            out.append("")
    return "\n".join(out).rstrip() + "\n"
