import logging
import subprocess
from pathlib import Path

log = logging.getLogger("clipinmoy")

# center_crop PlayRes (1080p source); blurred_fit PlayRes equals the canvas
RESOLUTIONS = {"9:16": (608, 1080), "4:5": (864, 1080), "1:1": (1080, 1080), "16:9": (1920, 1080)}
BLURRED_FIT_RESOLUTIONS = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080)}
BLURRED_FIT_MARGIN_V = 240
STYLE_COLORS = {"classic_white": "&H00FFFFFF", "tiktok_yellow": "&H0000FFFF"}
MARGIN_V_RATIO = {"9:16": 0.15, "4:5": 0.15, "1:1": 0.15, "16:9": 0.08}
MIN_WORDS, MAX_WORDS = 3, 5
FFMPEG_PROBE_TIMEOUT = 30

_whisper_model = None


class SubtitleError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.message = message
        self.status = status


def check_libass() -> None:
    """Ensure the local ffmpeg build exposes the `subtitles` filter (libass)."""
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=FFMPEG_PROBE_TIMEOUT,
        )
        found = proc.returncode == 0 and any(
            len(parts := line.split()) >= 2 and parts[1] == "subtitles" for line in proc.stdout.splitlines()
        )
    except (OSError, subprocess.TimeoutExpired):
        found = False
    if not found:
        raise SubtitleError(
            "ffmpeg Anda tidak mendukung filter 'subtitles' (libass tidak tersedia). "
            "Gunakan build ffmpeg yang menyertakan libass (lihat README).",
            503,
        )


def chunk_words(words: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    """Group (word, start, end) tuples into lines of 3-5 words -> (text, start, end)."""
    n = len(words)
    if n == 0:
        return []
    # fewest lines such that each has <= MAX_WORDS, sizes spread evenly (>= MIN_WORDS when n >= 3)
    lines = -(-n // MAX_WORDS)
    base, extra = divmod(n, lines)
    out, i = [], 0
    for k in range(lines):
        size = base + (1 if k < extra else 0)
        group = words[i:i + size]
        i += size
        out.append((" ".join(w for w, _, _ in group), group[0][1], group[-1][2]))
    return out


def words_from_text(text: str, duration: float) -> list[tuple[str, float, float]]:
    """Spread narration words evenly over 0..duration."""
    tokens = text.split()
    if not tokens or duration <= 0:
        return []
    step = duration / len(tokens)
    return [(w, i * step, (i + 1) * step) for i, w in enumerate(tokens)]


def _ass_time(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\r", " ").replace("\n", " ")


def generate_ass_subtitle(
    words: list[tuple[str, float, float]], aspect_ratio: str, style: str, out_path: str,
    framing_mode: str = "center_crop",
) -> str:
    """Write an ASS file from (word, start, end) tuples; returns out_path."""
    if aspect_ratio not in RESOLUTIONS:
        raise ValueError("aspect_ratio tidak dikenal")
    if style not in STYLE_COLORS:
        raise ValueError("subtitle_style tidak dikenal")
    if framing_mode == "blurred_fit" and aspect_ratio in BLURRED_FIT_RESOLUTIONS:
        w, h = BLURRED_FIT_RESOLUTIONS[aspect_ratio]
        margin_v = BLURRED_FIT_MARGIN_V
    else:
        w, h = RESOLUTIONS[aspect_ratio]
        margin_v = round(h * MARGIN_V_RATIO[aspect_ratio])
    fontsize = round(h * 0.05)
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Arial,{fontsize},{STYLE_COLORS[style]},&H00FFFFFF,&H00000000,&H00000000,"
        f"1,0,0,0,100,100,0,0,1,3,0,2,40,40,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = "".join(
        f"Dialogue: 0,{_ass_time(s)},{_ass_time(max(e, s + 0.1))},Default,,0,0,0,,{_ass_escape(text)}\n"
        for text, s, e in chunk_words(words)
    )
    Path(out_path).write_text(header + events, encoding="utf-8")
    return out_path


def transcribe_words(media_path: str) -> list[tuple[str, float, float]]:
    """Transcribe with faster-whisper (small, int8, cpu, auto language); returns word timestamps."""
    global _whisper_model
    try:
        if _whisper_model is None:
            from faster_whisper import WhisperModel  # lazy: model downloads on first use

            _whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _info = _whisper_model.transcribe(media_path, word_timestamps=True)
        words = [
            (wd.word.strip(), float(wd.start), float(wd.end))
            for seg in segments for wd in (seg.words or []) if wd.word.strip()
        ]
    except Exception as exc:  # noqa: BLE001
        log.error("faster-whisper failed: type=%s message=%s", type(exc).__name__, str(exc))
        raise SubtitleError(
            "Transkripsi subtitle gagal. Pastikan faster-whisper terpasang dan model dapat diunduh.", 502
        ) from exc
    if not words:
        raise SubtitleError("Tidak ada ucapan yang terdeteksi untuk dijadikan subtitle.", 422)
    return words


def build_words(
    *, use_narration: bool, narration_text: str, narration_duration: float | None, media_path: str
) -> list[tuple[str, float, float]]:
    """Narration on -> text only from narration_text (no Whisper). Otherwise transcribe the clip."""
    if use_narration:
        return words_from_text(narration_text, narration_duration or 0.0)
    return transcribe_words(media_path)
