# HN Daily Digest → Slack

Fetches the top 20 Hacker News stories and has Claude (`claude-haiku-4-5`) write a short
"why you should care" blurb for each and group them into 3–4 themes. The digest is posted
to Slack through an incoming webhook with Block Kit formatting.

## Run it

```bash
uv run hn-digest            # one command: fetch → LLM → format → post
```

Configuration comes from environment variables or a `.env` file (see `.env.example`):

| Variable | Needed? | Effect |
|---|---|---|
| `ANTHROPIC_API_KEY` | optional | Without it you get a ranked list with no blurbs or themes, plus a warning |
| `SLACK_WEBHOOK_URL` | optional | Without it the digest is written to `digest.md` and printed to the console |
| `HN_DIGEST_MODEL` | optional | Defaults to `claude-haiku-4-5` |

`digest.md` is written on every run. Flags: `--dry-run` (don't post), `--limit N`,
`--no-cache`, `--out PATH`, `-v`. Tests: `uv run pytest`.

**Slack webhook:** api.slack.com/apps → Create New App → From scratch → Incoming Webhooks
(turn on) → Add New Webhook to Workspace → pick a channel → copy the URL into `SLACK_WEBHOOK_URL`.

## How it works

```
HN API ──► hn.py ──► llm.py (2 calls) ──► render.py ──► slack.py / digest.md
 fetch, filter,      blurbs + themes       Block Kit +     POST, check "ok",
 classify, clean     validated, cached     Markdown        fall back to file
```

| File | Role |
|---|---|
| `hn_digest/hn.py` | Concurrent fetch, skips dead/deleted items, labels Ask/Show HN and jobs, turns HTML into plain text |
| `hn_digest/llm.py` | Prompts, Pydantic schemas, the two calls, validation and repair |
| `hn_digest/cache.py` | JSON file cache (`.cache/`), written atomically |
| `hn_digest/render.py` | Slack Block Kit + Markdown, enforces Slack's limits |
| `hn_digest/__main__.py` | CLI, orchestration, fallbacks |

## Design decisions

**LLM only where judgment is needed.** Writing a blurb and deciding which stories belong
together are language and judgment tasks. Fetching, filtering, ranking, ID checks,
formatting, escaping and Slack limits are deterministic, so plain code does them: cheaper,
testable, and never wrong in surprising ways. The LLM returns data (ids, names, text), never
markup, so formatting can't drift between runs.

**Two batched calls, not 20 (and not 1).**
- *Blurbs:* one call for every story that isn't cached. Batching gives one round trip, one
  consistent voice, and the model can see the other stories (less repetition). Blurbs are
  cached per story, so on later runs only new stories are sent.
- *Themes:* a separate small call that runs after blurbs and gets them as context.
  Grouping depends on the whole set, so it can't be cached per story, and keeping it
  separate means a cached blurb never forces a re-theme (or the reverse).

**Structured output plus verification in code.** Both calls use `client.messages.parse` with
Pydantic schemas, so the response is guaranteed to parse. A schema can't check the
rules that matter, though ("every story exactly once", "3–4 sections"), so `validate_plan`
checks them. If they fail, the retry is a follow-up turn: the model sees its own answer and
the specific errors, and edits that plan. If it still fails, `repair_plan` fixes it deterministically: it drops unknown or
duplicate ids, folds extra sections together, and puts leftovers in "Everything Else". Blurbs
the model skipped get one targeted retry.

**Consistent themes across runs.** The prompt has a preferred theme vocabulary with fixed
emoji, and yesterday's section names are passed back in. Sections are ordered by
code (the section containing the #1 story comes first, and stories keep HN rank order).

**Grounding and safety.** Before writing blurbs, code fetches each linked page's
`og:description` / meta description (in parallel, best effort, only for uncached stories).
The model sees title, domain, that description and, for text posts, an excerpt. The prompt
lets it use well-known background facts but not invent specifics about the news. Story data goes inside a
`<stories>` block that is marked as data, a light defense since HN text is user-generated.

**Stories without a URL.** Ask HN, text-only Show HN and job posts link to the HN thread. Their
body text is cleaned and given to the model as context, and they're labeled in the digest.

**Failure behavior.** HN unreachable → exit 2. LLM unavailable → the digest still ships
without blurbs or themes. Slack rejects the post → error logged, `digest.md` kept, exit 1.
Re-runs are cheap thanks to the cache.

## What changed after reading real output

The first real run worked, but reading `digest.md` showed problems the tests couldn't:

1. **Theme grouping dropped and duplicated stories.** Haiku copied 8-digit HN ids wrong.
   The model now sees short refs (1–20) and code maps them back. Id errors went away.
2. **Vague blurbs** ("Radius appears to be a new project; check the site"), because the
   model only had titles. Added page-description fetching and relaxed the prompt to allow
   well-known background knowledge.
3. **"🤖 🤖 AI & ML":** the model also put emoji in the name. Fixed in the prompt and
   stripped in code (`clean_name`).
4. **Grouped by domain:** titles alone put GitHub-hosted hardware and maths under Dev Tools.
   The theme call now gets the blurbs.
5. **The retry produced the same 6 sections**, so the code fallback dumped 7 unrelated
   stories into "Everything Else". The retry only had the error text, not the model's
   previous answer. Making it a follow-up turn ("here's your plan, merge it to 4") fixed it.
6. **Stale cache risk:** the blurb cache key now includes a hash of the prompt, so editing
   the prompt regenerates blurbs instead of serving old ones.

## Taking it further (interview notes)

- **7am schedule:** cron / launchd locally, or a GitHub Actions `schedule:` workflow (secrets
  in repo settings, cache persisted with `actions/cache`), or a cloud scheduler + container.
  Mind time zones: cron runs in UTC on most hosted runners.
- **Crash partway through:** each stage is restartable. Blurbs are cached as soon as they're
  generated and the cache is written atomically, so a re-run only redoes what's missing. To
  guard against double-posting, write a "posted for date X" marker after the Slack 200 and
  check it at startup.
- **No duplicate stories across days:** keep a sent-ids store (a JSON file → SQLite → Redis)
  with a TTL of a few days. Filter those ids out before taking the top N, or move repeats
  into a short "still trending" line.
- **1,000 personalized digests:** fetch HN once and write blurbs once per story (shared and
  cached; blurbs don't depend on the user). Personalization is a ranking/filter step per
  user (interests → embedding similarity or a cheap classifier) plus maybe a per-user theme
  call. Fan out through a queue with workers, use the Message Batches API for 50% cheaper
  non-urgent calls, rate-limit Slack posts, and store users, preferences and webhooks in a
  database instead of env vars.
