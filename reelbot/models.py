"""Validated script format shared by the writer, the renderer and the publisher."""
from __future__ import annotations

import unicodedata
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

Language = Literal["en", "hi"]
Mood = Literal["ember", "night", "dawn", "mystic", "storm", "gold"]
Backdrop = Literal["mountains", "ocean", "forest", "city", "palace", "battlefield", "space", "desert", "library", "court", "river", "circuit", "datacenter"]
Subject = Literal[
    "archer", "warrior", "sage", "king", "mountain_bearer", "army", "crowd", "ship", "book", "sword", "crown",
    "lotus", "clock", "controller", "clapperboard", "television", "eye", "flame", "magnifier", "lightning",
    "letter", "cubes", "laptop", "code", "server", "robot", "chip", "cloud", "network", "database", "lock", "loop",
    "princess", "ten_headed_king", "monkey_warrior", "demon", "flute_player", "archer_resting", "chariot", "deer", "eagle",
    "elephant", "serpent", "bridge", "hut", "bow", "trident", "cradle", "lamp", "none",
]
MOODS, BACKDROPS, SUBJECTS = (list(get_args(t)) for t in (Mood, Backdrop, Subject))
TECH_SUBJECTS = ["laptop", "code", "server", "robot", "chip", "cloud", "network", "database", "lock", "loop"]
SHARED_SUBJECTS = ["clock", "magnifier", "lightning", "letter", "cubes", "eye", "book", "crowd", "none"]
TECH_BACKDROPS = ["circuit", "datacenter", "city", "space", "library"]
# What each art style may use, so a server never appears in the Ramayana and a sword never appears in a DevOps reel.
ART = {
    "classic": (BACKDROPS[:11], [s for s in SUBJECTS if s not in TECH_SUBJECTS]),
    "tech": (TECH_BACKDROPS, TECH_SUBJECTS + SHARED_SUBJECTS),
}

# Characters that can share a scene, facing each other
FIGURES = ["archer", "archer_resting", "warrior", "sage", "king", "princess", "ten_headed_king", "monkey_warrior", "demon",
           "flute_player", "eagle", "deer", "serpent", "elephant"]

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


# Icon name -> character in fonts/Icons.ttf (Material Design Icons)
ICONS = {
    "user": 0xF0004, "users": 0xF0849, "phone": 0xF011C, "laptop": 0xF0322, "browser": 0xF059F, "monitor": 0xF0379,
    "server": 0xF048B, "database": 0xF01BC, "cloud": 0xF015F, "lock": 0xF033E, "key": 0xF030B, "shield": 0xF0565,
    "gear": 0xF0493, "code": 0xF0174, "file": 0xF0219, "folder": 0xF024B, "queue": 0xF1296, "box": 0xF03D7,
    "container": 0xF01A7, "globe": 0xF01E7, "network": 0xF0317, "robot": 0xF06A9, "brain": 0xF09D1, "chip": 0xF061A,
    "image": 0xF02E9, "chat": 0xF0369, "search": 0xF0349, "bolt": 0xF140B, "clock": 0xF0150, "check": 0xF05E0,
    "error": 0xF0028, "bug": 0xF00E4, "cart": 0xF0110, "payment": 0xF0FEF, "mail": 0xF01EE, "chart": 0xF012A,
    "api": 0xF109B, "branch": 0xF062C, "rocket": 0xF14DE, "test": 0xF0668, "wrench": 0xF05B7, "layers": 0xF0328,
    "eye": 0xF0208, "click": 0xF0CFD, "router": 0xF0469, "factory": 0xF020F, "truck": 0xF053D, "store": 0xF04DC,
    "book": 0xF14F7, "pencil": 0xF03EB, "dice": 0xF01CE, "link": 0xF0339, "memory": 0xF035B, "palette": 0xF03D8,
    "tree": 0xF0645, "speed": 0xF04C5, "balance": 0xF05D1, "trash": 0xF01B4, "sync": 0xF04E6, "upload": 0xF0552,
    "download": 0xF01DA, "bell": 0xF009A, "camera": 0xF0100, "star": 0xF04CE, "school": 0xF0474, "calculator": 0xF00EC,
    "grid": 0xF02C1, "film": 0xF0FCE, "game": 0xF0297, "music": 0xF075A, "money": 0xF0114, "calendar": 0xF00ED,
    "map": 0xF034E, "trophy": 0xF0538, "flask": 0xF0093, "lightbulb": 0xF06E8, "hammer": 0xF08EA, "ship": 0xF0213,
    "plane": 0xF001D, "train": 0xF052C, "heart": 0xF02D1, "fire": 0xF0238, "question": 0xF02D7, "stop": 0xF0666,
    "play": 0xF040C, "list": 0xF0279, "text": 0xF0284, "filter": 0xF0232, "home": 0xF02DC, "food": 0xF0A70,
    "water": 0xF058C,
}
VISUAL_KINDS = Literal["flow", "fanout", "cycle", "steps", "layers", "compare", "table", "code", "term"]
Label = Annotated[Text, Field(max_length=44)]


class VisualItem(BaseModel):
    label: Label
    icon: str = "lightbulb"

    @field_validator("icon")
    @classmethod
    def known_icon(cls, icon: str) -> str:
        return icon if icon in ICONS else "lightbulb"


class Column(BaseModel):
    title: Annotated[Text, Field(max_length=24)]
    points: Annotated[list[Label], Field(min_length=1, max_length=4)]


class Visual(BaseModel):
    """A diagram that shows what one scene is explaining."""
    model_config = ConfigDict(extra="ignore")
    kind: VISUAL_KINDS
    heading: Annotated[str, Field(max_length=44)] = ""
    items: Annotated[list[VisualItem], Field(max_length=6)] = []
    columns: Annotated[list[Column], Field(max_length=3)] = []
    code: Annotated[str, Field(max_length=420)] = ""
    highlight: int = 0  # 1-based item, row or line to point out; 0 for none

    @model_validator(mode="after")
    def has_enough_content(self) -> Visual:
        size = {"flow": (2, 4), "fanout": (4, 6), "cycle": (3, 5), "steps": (2, 5), "layers": (2, 5), "term": (1, 6)}
        if self.kind in size and not size[self.kind][0] <= len(self.items) <= size[self.kind][1]:
            raise ValueError(f"{self.kind} has {len(self.items)} items")
        if self.kind == "compare" and len(self.columns) != 2:
            raise ValueError("compare needs two columns")
        if self.kind == "table" and (len(self.columns) < 2 or len({len(c.points) for c in self.columns}) != 1):
            raise ValueError("table columns must match")
        lines = self.code.strip("\n").splitlines()
        if self.kind == "code" and not (1 <= len(lines) <= 9 and max(map(len, lines)) <= 40):
            raise ValueError("code must be 1 to 9 lines of at most 40 characters")
        if self.kind == "term" and not self.heading.strip():
            raise ValueError("term needs a heading")
        return self


class Scene(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: Annotated[Text, Field(max_length=260)]
    mood: Mood
    backdrop: Backdrop
    subject: Subject
    image_prompt: Annotated[str, Field(max_length=600)] = ""
    partner: str = "none"  # a second character, facing the subject
    tag: str = ""          # who or where this is, shown on screen
    visual: Visual | None = None
    photo_query: Annotated[str, Field(max_length=100)] = ""

    @field_validator("partner")
    @classmethod
    def known_partner(cls, partner: str) -> str:
        return partner if partner in FIGURES else "none"

    @field_validator("tag")
    @classmethod
    def short_tag(cls, tag: str) -> str:
        tag = " ".join(tag.split())
        return tag if len(tag) <= 28 else ""

    @field_validator("visual", mode="before")
    @classmethod
    def drop_broken_visual(cls, value: object) -> object:
        """A diagram that cannot be drawn is left out; the writer decides whether too many are missing."""
        try:
            return Visual.model_validate(value) if value else None
        except ValidationError:
            return None


class Script(BaseModel):
    model_config = ConfigDict(extra="ignore")
    language: Language = "en"
    topic: Annotated[Text, Field(max_length=120)]
    title: Annotated[Text, Field(max_length=80)]
    caption: Annotated[Text, Field(max_length=1900)]  # Instagram allows 2,200 with hashtags
    hashtags: Annotated[list[str], Field(min_length=1)]
    scenes: Annotated[list[Scene], Field(min_length=4, max_length=10)]
    source_title: str = ""      # Wikipedia article the script is based on, also a source of pictures
    photo_credit: str = ""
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
        credit = f"\n\n{self.photo_credit}" if self.photo_credit else ""
        return f"{self.caption}{credit}\n\n{' '.join('#' + t for t in self.hashtags)}"


class Episode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: Annotated[Text, Field(max_length=60)]
    summary: Annotated[Text, Field(max_length=500)]
    wikipedia_title: Text


class Character(BaseModel):
    """How one character always looks, so paintings match from part to part."""
    model_config = ConfigDict(extra="ignore")
    name: Annotated[Text, Field(max_length=60)]
    look: Annotated[Text, Field(max_length=300)]


class SeriesPlan(BaseModel):
    """A whole story split into episodes, decided once so every part follows on from the last."""
    model_config = ConfigDict(extra="ignore")
    name: Annotated[Text, Field(max_length=50)]
    language: Language
    wikipedia_title: Text
    episodes: Annotated[list[Episode], Field(min_length=6, max_length=30)]
    cast: Annotated[list[Character], Field(max_length=14)] = []
