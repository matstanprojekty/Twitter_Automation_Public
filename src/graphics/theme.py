"""Visual identity, system font choices and type sizes."""

from dataclasses import dataclass
from os import environ
from pathlib import Path


@dataclass(frozen=True)
class Theme:
    background: str = "#081326"
    surface: str = "#10233B"
    alternate: str = "#0C1C32"
    border: str = "#284763"
    text: str = "#F3F8FF"
    muted: str = "#B8CCE1"
    blue: str = "#81B4FF"
    teal: str = "#63E5D4"
    margin: int = 104
    radius: int = 22


THEMES = {"educational-dark": Theme()}
FONT_PAIRS = (
    (Path(environ.get("WINDIR", "C:/Windows")) / "Fonts", "segoeui.ttf", "segoeuib.ttf"),
    (Path("/usr/share/fonts/truetype/dejavu"), "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
    (Path("/System/Library/Fonts/Supplemental"), "Arial.ttf", "Arial Bold.ttf"),
)
TYPE = {
    "title": (78, 50, True),
    "subtitle": (34, 30, False),
    "node": (42, 28, True),
    "subject": (44, 30, True),
    "description": (31, 25, False),
    "label": (25, 21, True),
    "cell": (31, 25, False),
    "takeaway": (32, 27, True),
    "source": (23, 19, False),
}
