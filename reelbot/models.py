"""Validated script format shared by the writer, the renderer and the publisher."""
from __future__ import annotations

import unicodedata
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Language = Literal["en", "hi"]
Mood = Literal["ember", "night", "dawn", "mystic", "storm", "gold"]
Backdrop = Literal["mountains", "ocean", "forest", "city", "palace", "battlefield", "space", "desert", "library", "circuit", "datacenter"]
Subject = Literal[
    "archer", "warrior", "sage", "king", "mountain_bearer", "army", "crowd", "ship", "book", "sword", "crown",
    "lotus", "clock", "controller", "clapperboard", "television", "eye", "flame", "magnifier", "lightning",
    "letter", "cubes", "laptop", "code", "server", "robot", "chip", "cloud", "network", "database", "lock", "loop", "none",
]
MOODS, BACKDROPS, SUBJECTS = (list(get_args(t)) for t in (Mood, Backdrop, Subject))
TECH_SUBJECTS = ["laptop", "code", "server", "robot", "chip", "cloud", "network", "database", "lock", "loop"]
SHARED_SUBJECTS = ["clock", "magnifier", "lightning", "letter", "cubes", "eye", "book", "crowd", "none"]
TECH_BACKDROPS = ["circuit", "datacenter", "city", "space", "library"]
# What each art style may use, so a server never appears in the Ramayana and a sword never appears in a DevOps reel.
ART = {
    "classic": (BACKDROPS[:9], [s for s in SUBJECTS if s not in TECH_SUBJECTS]),
    "tech": (TECH_BACKDROPS, TECH_SUBJECTS + SHARED_SUBJECTS),
}

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


MAX_HASHTAGS = 5  # Instagram's own limit per post


def unique_tags(tags: list[str]) -> list[str]:
    """Drops characters a hashtag cannot hold (keeping Hindi vowel signs) and case-insensitive repeats."""
    unique: dict[str, str] = {}
    for tag in tags:
        cleaned = "".join(c for c in tag if c.isalnum() or c == "_" or unicodedata.category(c)[0] == "M")
        if cleaned:
            unique.setdefault(cleaned.casefold(), cleaned)
    return list(unique.values())


class Scene(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: Annotated[Text, Field(max_length=260)]
    mood: Mood
    backdrop: Backdrop
    subject: Subject
    image_prompt: Annotated[str, Field(max_length=600)] = ""


class Script(BaseModel):
    model_config = ConfigDict(extra="ignore")
    language: Language = "en"
    topic: Annotated[Text, Field(max_length=120)]
    title: Annotated[Text, Field(max_length=80)]
    caption: Annotated[Text, Field(max_length=1500)]
    hashtags: Annotated[list[str], Field(min_length=1)]
    scenes: Annotated[list[Scene], Field(min_length=4, max_length=10)]
    series: dict | None = None  # which episode of which series this is, for the history

    @field_validator("hashtags")
    @classmethod
    def clean_hashtags(cls, tags: list[str]) -> list[str]:
        unique = unique_tags(tags)
        if not unique:
            raise ValueError("no usable hashtags")
        return unique[:MAX_HASHTAGS]

    @field_validator("caption")
    @classmethod
    def no_tags_in_caption(cls, caption: str) -> str:
        return caption.replace("#", "")  # stray tags would break Instagram's limit

    def add_popular_tags(self, popular: list[str]) -> None:
        """Keeps the reel's own tags first and always leaves room for two popular ones."""
        popular = unique_tags(popular)
        self.hashtags = unique_tags([*self.hashtags[:MAX_HASHTAGS - 2], *popular[:2], *self.hashtags])[:MAX_HASHTAGS]

    def full_caption(self) -> str:
        return f"{self.caption}\n\n{' '.join('#' + t for t in self.hashtags)}"


class Episode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: Annotated[Text, Field(max_length=60)]
    summary: Annotated[Text, Field(max_length=500)]
    wikipedia_title: Text


class SeriesPlan(BaseModel):
    """A whole story split into episodes, decided once so every part follows on from the last."""
    model_config = ConfigDict(extra="ignore")
    name: Annotated[Text, Field(max_length=50)]
    language: Language
    wikipedia_title: Text
    episodes: Annotated[list[Episode], Field(min_length=6, max_length=30)]
