import asyncio
import logging

import edge_tts

log = logging.getLogger("clipinmoy")

VOICE_MAP = {"male": "id-ID-ArdiNeural", "female": "id-ID-GadisNeural"}
MAX_CHARS = {"intro_hook": 200, "full_recap": 1000}
TIMEOUT_SECONDS = 60


class TTSError(Exception):
    def __init__(self, message: str, status: int = 503):
        super().__init__(message)
        self.message = message
        self.status = status


def sanitize_text(text: str) -> str:
    """Strip control characters (keep normal whitespace). Never truncates."""
    cleaned = "".join(ch for ch in text if ch in ("\n", "\t") or ord(ch) >= 32)
    return cleaned.strip()


def validate_length(text: str, style: str) -> str:
    """Sanitize and enforce the per-style limit; raise TTSError 422 when over (no silent truncation)."""
    clean = sanitize_text(text)
    limit = MAX_CHARS[style]
    if len(clean) > limit:
        raise TTSError(f"Teks narasi terlalu panjang (maks {limit} karakter untuk {style}).", 422)
    return clean


RECAP_RATE = "+10%"


async def _synthesize(text: str, voice: str, out_path: str, rate: str | None = None) -> None:
    communicate = edge_tts.Communicate(text, voice, rate=rate) if rate else edge_tts.Communicate(text, voice)
    await communicate.save(out_path)


def generate_narration(text: str, voice_gender: str, out_path: str, rate: str | None = None) -> str:
    """Sanitize narration text, synthesize to out_path via edge-tts, return the text used."""
    clean = sanitize_text(text)
    if not clean:
        raise TTSError("Teks narasi kosong setelah dibersihkan.", 422)
    voice = VOICE_MAP.get(voice_gender, VOICE_MAP["male"])
    try:
        asyncio.run(asyncio.wait_for(_synthesize(clean, voice, out_path, rate), timeout=TIMEOUT_SECONDS))
    except Exception as exc:  # noqa: BLE001 - network error or timeout from edge-tts
        log.error("edge-tts failed: type=%s message=%s", type(exc).__name__, str(exc))
        raise TTSError("Layanan suara sedang tidak tersedia. Coba lagi nanti.", 503) from exc
    return clean
