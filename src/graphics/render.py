"""Pillow rasterizer with measured text and bounded template regions."""

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from ..video.manifest import HEIGHT, WIDTH, ProductionError
from .theme import FONT_PAIRS, TYPE, Theme


@lru_cache(maxsize=256)
def font(size: int, bold: bool):
    for directory, regular, heavy in FONT_PAIRS:
        try:
            return ImageFont.truetype(str(directory / (heavy if bold else regular)), size)
        except OSError:
            continue
    raise ProductionError(
        "Brak dostępnego fontu z polskimi znakami (Segoe UI, DejaVu Sans lub Arial). "
        "Zobacz docs/GRAPHIC_PRODUCTION_ENGINE.md."
    )


def wrap(value: str, face, width: int) -> str:
    lines = []
    for paragraph in value.split("\n"):
        line = ""
        for word in paragraph.split():
            trial = f"{line} {word}" if line else word
            left, _, right, _ = face.getbbox(trial)
            if line and right - left > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return "\n".join(lines)


def fit_text(draw, value: str, box: tuple, role: str, field: str, align: str = "left"):
    """Return Pillow draw arguments only when the rendered ink fits the box."""
    x0, y0, x1, y1 = box
    largest, smallest, bold = TYPE[role]
    for size in range(largest, smallest - 1, -1):
        face = font(size, bold)
        wrapped = wrap(value, face, x1 - x0)
        options = {"font": face, "spacing": max(5, size // 4), "align": align}
        left, top, right, bottom = draw.multiline_textbbox((0, 0), wrapped, **options)
        width, height = right - left, bottom - top
        if width <= x1 - x0 and height <= y1 - y0:
            x = x0 if align == "left" else (x0 + x1 - width) // 2
            y = (y0 + y1 - height) // 2
            return (x - left, y - top), wrapped, options
    raise ProductionError(f"{field}: tekst nie mieści się w szablonie. Skróć treść.")


def write(draw, value, box, role, field, fill, *, align="left"):
    position, wrapped, options = fit_text(draw, value, box, role, field, align)
    draw.multiline_text(position, wrapped, fill=fill, **options)


def panel(draw, box, theme, *, fill=None):
    draw.rounded_rectangle(box, radius=theme.radius, fill=fill or theme.surface,
                           outline=theme.border, width=2)


def arrow(draw, left, right, y, connection, color):
    draw.line((left, y, right, y), fill=color, width=4)
    if connection["left"]:
        draw.polygon(((left, y), (left + 14, y - 9), (left + 14, y + 9)), fill=color)
    if connection["right"]:
        draw.polygon(((right, y), (right - 14, y - 9), (right - 14, y + 9)), fill=color)


def technical_diagram(draw, board, theme):
    margin = theme.margin
    panel(draw, (margin, 309, WIDTH - margin, 816), theme, fill=theme.alternate)
    for y in range(333, 800, 24):
        for x in range(margin + 24, WIDTH - margin - 12, 24):
            draw.ellipse((x, y, x + 2, y + 2), fill=theme.border)

    nodes = board["nodes"]
    count = len(nodes)
    gap = 152 if count == 4 else 212
    body = WIDTH - 2 * (margin + 30)
    width = min(490, (body - gap * (count - 1)) // count)
    start = (WIDTH - (width * count + gap * (count - 1))) // 2
    for i, node in enumerate(nodes):
        x = start + i * (width + gap)
        name = f"{board['id']}.nodes.{node['id']}"
        color = theme.blue if i < count - 1 else theme.teal
        panel(draw, (x, 421, x + width, 704), theme)
        draw.rounded_rectangle((x + 24, 450, x + 80, 455), radius=2, fill=color)
        write(draw, node["title"], (x + 24, 470, x + width - 24, 555),
              "node", f"{name}.title", theme.text)
        write(draw, node["description"], (x + 24, 570, x + width - 24, 676),
              "description", f"{name}.description", theme.muted)
        if i < count - 1:
            edge = board["connections"][i]
            left = x + width
            right = left + gap
            draw.rounded_rectangle((left + 6, 454, right - 6, 533), radius=12,
                                   fill=theme.alternate)
            write(draw, edge["label"], (left + 11, 460, right - 11, 527), "label",
                  f"{board['id']}.connections[{i}].label", theme.teal, align="center")
            arrow(draw, left + 6, right - 6, 555, edge, theme.teal)


def technology_comparison(draw, board, theme):
    x0 = theme.margin
    x3 = WIDTH - x0
    x1 = x0 + 304
    x2 = (x1 + x3) // 2
    panel(draw, (x0, 309, x3, 816), theme)
    for i, (subject, left, right, accent) in enumerate(zip(
        board["subjects"], (x1, x2), (x2, x3), (theme.blue, theme.teal), strict=True
    )):
        name = f"{board['id']}.subjects[{i}]"
        write(draw, subject["title"], (left + 26, 324, right - 26, 386),
              "subject", f"{name}.title", accent)
        write(draw, subject["description"], (left + 26, 394, right - 26, 461),
              "description", f"{name}.description", theme.muted)
    row_height = 327 // len(board["rows"])
    for i, row in enumerate(board["rows"]):
        top = 475 + i * row_height
        bottom = top + row_height
        if i % 2 == 0:
            draw.rectangle((x0 + 2, top, x3 - 2, bottom - 1), fill=theme.alternate)
        draw.line((x0 + 2, top, x3 - 2, top), fill=theme.border, width=2)
        for key, left, right in (("label", x0, x1), ("left", x1, x2), ("right", x2, x3)):
            write(draw, row[key], (left + 26, top + 5, right - 26, bottom - 5),
                  "label" if key == "label" else "cell", f"{board['id']}.rows[{i}].{key}",
                  theme.muted if key == "label" else theme.text)
    for x in (x1, x2):
        draw.line((x, 326, x, 800), fill=theme.border, width=2)


TEMPLATES = {
    "technical_diagram": technical_diagram,
    "technology_comparison": technology_comparison,
}


def render(board: dict, theme: Theme, stream) -> None:
    with Image.new("RGB", (WIDTH, HEIGHT), theme.background) as image:
        draw = ImageDraw.Draw(image)
        margin = theme.margin
        extent = WIDTH - margin
        name = board["id"]
        draw.rounded_rectangle((margin, 62, margin + 62, 68), radius=3, fill=theme.blue)
        draw.rounded_rectangle((margin + 70, 62, margin + 98, 68), radius=3, fill=theme.teal)
        write(draw, board["title"], (margin, 82, extent, 192),
              "title", f"{name}.title", theme.text)
        write(draw, board["subtitle"], (margin, 200, extent, 278),
              "subtitle", f"{name}.text.subtitle", theme.muted)
        TEMPLATES[board["template"]](draw, board, theme)

        panel(draw, (margin, 850, extent, 953), theme)
        draw.rounded_rectangle((margin + 22, 878, margin + 28, 925),
                               radius=3, fill=theme.teal)
        write(draw, board["takeaway"], (margin + 50, 860, extent - 27, 943),
              "takeaway", f"{name}.text.takeaway", theme.text)
        source_titles = "Źródła · " + " / ".join(source["title"] for source in board["sources"])
        write(draw, source_titles, (margin, 974, extent, 1030),
              "source", f"{name}.sources", theme.muted)
        image.save(stream, format="PNG")
