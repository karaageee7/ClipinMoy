"""Top headline banner (ffmpeg drawtext). Text goes through a UTF-8 textfile so the filter needs no escaping."""
import math
import os
import re
import textwrap

FONT_PATH = "C:/Windows/Fonts/arialbd.ttf"
HOOK_FILENAME = "hook.txt"
MAX_HOOK_CHARS = 200

# (font-size divisor of frame width, max chars per line at that size)
_LAYOUT = {"9:16": (14, 20), "4:5": (14, 20), "1:1": (14, 20), "16:9": (28, 40)}
BLURRED_FIT_Y = 160  # inside the top blur area

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class BannerError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.message = message
        self.status = status


def sanitize_hook(text: str) -> str:
    cleaned = _CONTROL_RE.sub(" ", text or "")
    return " ".join(cleaned.split())


def validate_hook(text: str) -> str:
    clean = sanitize_hook(text)
    if not clean:
        raise BannerError("hook_text wajib diisi ketika show_top_hook true", 422)
    if len(clean) > MAX_HOOK_CHARS:
        raise BannerError(f"hook_text maksimal {MAX_HOOK_CHARS} karakter", 422)
    return clean


def check_font() -> None:
    if not os.path.isfile(FONT_PATH):
        raise BannerError(
            f"Font banner tidak ditemukan di {FONT_PATH}. Install Arial Bold atau ubah FONT_PATH di banner_service.py.",
            500,
        )


def wrap_hook(text: str, aspect_ratio: str) -> str:
    """Balanced wrap into at most 2 lines."""
    clean = sanitize_hook(text)
    longest_word = max((len(w) for w in clean.split()), default=1)
    width = max(math.ceil(len(clean) / 2), longest_word)
    lines = textwrap.wrap(clean, width=width, break_long_words=False)
    if len(lines) > 2:  # rare rounding case: fold the rest into line 2
        lines = [lines[0], " ".join(lines[1:])]
    return "\n".join(lines)


def write_hook_file(text: str, aspect_ratio: str, path: str) -> str:
    wrapped = wrap_hook(text, aspect_ratio)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(wrapped)
    return wrapped


def build_drawtext_filter(hook_file: str, aspect_ratio: str, wrapped: str, framing_mode: str = "center_crop") -> str:
    """drawtext filter. hook_file must be a RELATIVE name (ffmpeg runs with cwd=temp)."""
    if aspect_ratio not in _LAYOUT:
        raise ValueError("aspect_ratio tidak dikenal")
    if os.path.basename(hook_file) != hook_file or ":" in hook_file:
        raise ValueError("hook_file harus nama file relatif tanpa path/drive letter")
    div, cap = _LAYOUT[aspect_ratio]
    longest = max((len(ln) for ln in wrapped.split("\n")), default=1)
    if longest > cap:  # shrink font so the longest line still fits the frame
        div = round(div * longest / cap, 2)
    font = FONT_PATH.replace("\\", "/").replace(":", "\\:")
    y = str(BLURRED_FIT_Y) if framing_mode == "blurred_fit" else "h*0.10"
    return (
        f"drawtext=textfile={hook_file}"
        f":fontfile='{font}'"
        f":fontsize=w/{div:g}"
        ":fontcolor=white:borderw=4:bordercolor=black"
        ":box=1:boxcolor=black@0.35:boxborderw=14"
        ":line_spacing=8"
        f":x=(w-text_w)/2:y={y}"
    )
