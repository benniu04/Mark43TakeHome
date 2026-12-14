from hn_digest.cache import JsonCache
from hn_digest.hn import html_to_text, parse_item
from hn_digest.llm import ThemePlan, ThemeSection, order_sections, repair_plan, validate_plan
from hn_digest.models import Digest, Section, Story
from hn_digest.render import MAX_BLOCKS, to_markdown, to_slack


def story(i, **kw):
    base = dict(id=i, title=f"Story {i}", url=f"https://ex{i}.com/a", score=10 * i,
                comments=i, by="pg", kind="story", domain=f"ex{i}.com")
    return Story(**{**base, **kw})


# ---------- HN parsing ----------

def test_parse_ask_hn_without_url():
    s = parse_item({"id": 1, "type": "story", "title": "Ask HN: Favorite editor?",
                    "text": "I&#x27;m curious.<p>Vim or <i>Emacs</i>?", "score": 5, "by": "a"})
    assert s.kind == "ask" and s.url is None
    assert s.link == "https://news.ycombinator.com/item?id=1"
    assert s.text_excerpt == "I'm curious.\n\nVim or Emacs?"


def test_parse_skips_dead_and_comments():
    assert parse_item({"id": 1, "type": "story", "title": "x", "dead": True}) is None
    assert parse_item({"id": 2, "type": "comment", "text": "hi"}) is None


def test_parse_job_and_domain():
    s = parse_item({"id": 3, "type": "job", "title": "Acme is hiring",
                    "url": "https://www.acme.com/jobs"})
    assert s.kind == "job" and s.domain == "acme.com"


def test_html_to_text_truncates_on_word_boundary():
    out = html_to_text("word " * 200, 50)
    assert len(out) <= 51 and out.endswith("…")


# ---------- Theme validation / repair ----------

def test_validate_plan_reports_all_problems():
    plan = ThemePlan(sections=[ThemeSection(name="A", emoji="🤖", refs=[1, 2, 99]),
                               ThemeSection(name="B", emoji="💻", refs=[2])])
    errs = " | ".join(validate_plan(plan, [1, 2, 3]))
    assert "unknown refs [99]" in errs
    assert "refs in more than one section [2]" in errs
    assert "refs missing from every section [3]" in errs
    assert "2 sections" in errs


def test_repair_places_every_id_exactly_once():
    ids = list(range(1, 11))
    plan = ThemePlan(sections=[
        ThemeSection(name="🤖 A", emoji="🤖", refs=[1, 2, 2, 42]),
        ThemeSection(name="B", emoji="💻", refs=[3, 4]),
        ThemeSection(name="C", emoji="🔬", refs=[5]),
        ThemeSection(name="D", emoji="🔒", refs=[6]),
        ThemeSection(name="E", emoji="🔧", refs=[7]),
        ThemeSection(name="Empty", emoji="", refs=[]),
    ])
    sections = repair_plan(plan, ids)
    placed = [i for s in sections for i in s.story_ids]
    assert sorted(placed) == ids
    assert len(sections) <= 4
    assert sections[-1].name == "Everything Else"
    assert sections[0].name == "A"  # emoji stripped from the name


def test_order_sections_follows_hn_rank():
    ids = [30, 10, 20]
    secs = order_sections([Section("X", "x", [20]), Section("Y", "y", [10, 30])], ids)
    assert [s.name for s in secs] == ["Y", "X"]
    assert secs[0].story_ids == [30, 10]


# ---------- Rendering ----------

def make_digest(n=20):
    stories = {i: story(i) for i in range(1, n + 1)}
    stories[2] = story(2, title="Ask HN: <script> & you", url=None, kind="ask", domain=None)
    ids = list(stories)
    sections = [Section(f"T{k}", "🤖", ids[k::4]) for k in range(4)]
    return Digest("Friday", stories, sections, {i: f"Blurb {i} <b>" for i in ids})


def test_slack_payload_shape_and_limits():
    p = to_slack(make_digest())
    assert p["text"] and len(p["blocks"]) <= MAX_BLOCKS
    assert p["unfurl_links"] is False and p["unfurl_media"] is False
    assert p["blocks"][0]["type"] == "header"
    story_texts = [b["text"]["text"] for b in p["blocks"]
                   if b["type"] == "section" and "discuss" in b["text"]["text"]]
    assert len(story_texts) == 20
    ask = next(t for t in story_texts if "Ask HN" in t)
    assert "&lt;script&gt; &amp; you" in ask           # escaped for Slack mrkdwn
    assert "news.ycombinator.com/item?id=2|" in ask     # no-URL story links to HN thread


def test_slack_truncates_when_over_block_limit():
    assert len(to_slack(make_digest(60))["blocks"]) == MAX_BLOCKS


def test_markdown_contains_every_story():
    md = to_markdown(make_digest())
    assert md.count("[discuss]") == 20 and "## 🤖 T0" in md


# ---------- Cache ----------

def test_cache_roundtrip_and_disabled(tmp_path):
    path = tmp_path / "c.json"
    JsonCache(path).set("k", "v")
    assert JsonCache(path).get("k") == "v"
    assert JsonCache(path, enabled=False).get("k") is None
