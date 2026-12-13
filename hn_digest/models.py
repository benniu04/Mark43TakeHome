from __future__ import annotations

from dataclasses import dataclass, field

HN_ITEM_URL = "https://news.ycombinator.com/item?id={id}"


@dataclass(frozen=True)
class Story:
    id: int
    title: str
    url: str | None  # None for Ask HN, text-only Show HN, most job posts
    score: int
    comments: int
    by: str
    kind: str  # "story" | "ask" | "show" | "job"
    domain: str | None = None
    text_excerpt: str | None = None  # plain-text body for posts without a URL
    description: str | None = None  # the linked page's meta/og description, best effort

    @property
    def hn_url(self) -> str:
        return HN_ITEM_URL.format(id=self.id)

    @property
    def link(self) -> str:
        """Where the title should point: the article, or the HN thread if there is none."""
        return self.url or self.hn_url


@dataclass
class Section:
    name: str
    emoji: str
    story_ids: list[int] = field(default_factory=list)


@dataclass
class Digest:
    date_label: str
    stories: dict[int, Story]
    sections: list[Section]
    blurbs: dict[int, str]
