"""Text watermark (ffmpeg drawtext). Text goes through a UTF-8 textfile so the filter needs no escaping."""
import os
import re

FONT_PATH = "C:/Windows/Fonts/arialbd.ttf"
WATERMARK_FILENAME = "watermark.txt"
DEFAULT_TEXT = "@ClipinMoy"
MIN_CHARS, MAX_CHARS = 1, 40
DEFAULT_POSITION = "bottom_right"
PADDING = 30

# (x, y) drawtext expressions; tw/th are drawtext's text width/height.
POSITIONS = {
    "top_left": (f"{PADDING}", "40"),
    "top_right": (f"w-tw-{PADDING}", "40"),
    "middle_left": (f"{PADDING}", "(h-th)/2"),
    "middle_right": (f"w-tw-{PADDING}", "(h-th)/2"),
    "bottom_left": (f"{PADDING}", "h-th-240"),
    "bottom_right": (f"w-tw-{PADDING}", "h-th-240"),
}

# font-size divisor of output width
_FONT_DIV = {"9:16": 20, "4:5": 20, "1:1": 20, "16:9": 40}

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class WatermarkError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.message = message
        self.status = status


def sanitize_text(text: str) -> str:
    return " ".join(_CONTROL_RE.sub(" ", text or "").split())


def validate_text(text: str) -> str:
    clean = sanitize_text(text)
    if not MIN_CHARS <= len(clean) <= MAX_CHARS:
        raise WatermarkError(f"watermark_text harus {MIN_CHARS}-{MAX_CHARS} karakter", 422)
    return clean


def validate_position(position: str) -> str:
    if position not in POSITIONS:
        raise WatermarkError(f"watermark_position harus salah satu dari: {', '.join(POSITIONS)}", 422)
    return position


def resolve_position(position: str, show_top_hook: bool) -> tuple[str, str | None]:
    """Return (applied_position, note). top_* moves to middle_* on the same side when the banner is on."""
    validate_position(position)
    if show_top_hook and position.startswith("top_"):
        applied = "middle_" + position.split("_", 1)[1]
        return applied, f"Posisi watermark {position} dipindah ke {applied} karena banner judul aktif."
    return position, None


def check_font() -> None:
    if not os.path.isfile(FONT_PATH):
        raise WatermarkError(
            f"Font watermark tidak ditemukan di {FONT_PATH}. Install Arial Bold atau ubah FONT_PATH di watermark_service.py.",
            500,
        )


def write_watermark_file(text: str, path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def build_drawtext_filter(text_file: str, aspect_ratio: str, position: str) -> str:
    """drawtext filter. text_file must be a RELATIVE name (ffmpeg runs with cwd=temp)."""
    if aspect_ratio not in _FONT_DIV:
        raise ValueError("aspect_ratio tidak dikenal")
    validate_position(position)
    if os.path.basename(text_file) != text_file or ":" in text_file:
        raise ValueError("text_file harus nama file relatif tanpa path/drive letter")
    x, y = POSITIONS[position]
    font = FONT_PATH.replace("\\", "/").replace(":", "\\:")
    return (
        f"drawtext=textfile={text_file}"
        f":fontfile='{font}'"
        f":fontsize=w/{_FONT_DIV[aspect_ratio]}"
        ":fontcolor=white:alpha=0.65"
        ":shadowcolor=black:shadowx=2:shadowy=2"
        f":x={x}:y={y}"
    )
