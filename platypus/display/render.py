"""Draw the status onto a 1-bit image sized for the 2.13 inch panel (landscape)."""

from pathlib import Path
from typing import Union

from PIL import Image, ImageDraw, ImageFont

from .status import DisplayStatus

WIDTH = 250
HEIGHT = 122
WHITE = 1
BLACK = 0
MARGIN = 6
LABEL_WIDTH = 62


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow older than 10.1 has no sized default font
        return ImageFont.load_default()


def _fit(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, width: int) -> str:
    """Shorten ``text`` with ``...`` until it fits ``width`` pixels."""

    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text + "..."


def _row(draw, y: int, label: str, value: str, font, label_font) -> None:
    draw.text((MARGIN, y), label, font=label_font, fill=BLACK)
    value_x = MARGIN + LABEL_WIDTH
    value_width = WIDTH - value_x - MARGIN
    draw.text((value_x, y), _fit(draw, value, font, value_width), font=font, fill=BLACK)


def render(status: DisplayStatus) -> Image.Image:
    image = Image.new("1", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    body = _font(15)
    small = _font(13)

    if status.armed:
        # One large banner so an armed device is obvious from across the room.
        draw.rectangle((0, 0, WIDTH - 1, 50), fill=BLACK)
        banner = _font(44)
        text_width = draw.textlength("ARMED", font=banner)
        draw.text(((WIDTH - text_width) / 2, 1), "ARMED", font=banner, fill=WHITE)
        rows_top = 56
        payload_value = status.staged_payload or ""
    else:
        draw.text((MARGIN, 3), "PLATYPUS", font=_font(18), fill=BLACK)
        status_text = "NOT ARMED"
        status_width = draw.textlength(status_text, font=small)
        draw.text((WIDTH - MARGIN - status_width, 8), status_text, font=small, fill=BLACK)
        draw.line((0, 30, WIDTH - 1, 30), fill=BLACK)
        rows_top = 38
        payload_value = "none"

    current = status.current_mode or "(none)"
    next_mode = status.staged_mode or "(not set)"
    if status.staged_mode_is_default and status.staged_mode:
        next_mode += " (default)"

    line = 22 if status.armed else 26
    _row(draw, rows_top, "Payload", payload_value, body, small)
    _row(draw, rows_top + line, "Next", next_mode, body, small)
    _row(draw, rows_top + 2 * line, "Current", current, body, small)
    return image


def write_preview(status: DisplayStatus, path: Union[str, Path]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    render(status).save(target, format="PNG")
    return target
