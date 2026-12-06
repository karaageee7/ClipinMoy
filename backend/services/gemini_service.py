import logging
import os
import subprocess
import time
import uuid
from pathlib import Path

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from . import tts_service
from .timeutil import hms_to_seconds, seconds_to_hms

log = logging.getLogger("clipinmoy")

BASE_DIR = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE_DIR / "temp"
FFPROBE_TIMEOUT = 30
NARRATION_MIN_RATIO = 0.60
NARRATION_MAX_RATIO = 1.00
# Same voice/rate used for export full_recap narration (id-ID-ArdiNeural, +10%).
NARRATION_CHECK_VOICE_GENDER = "male"
# Calibrated speed: measured id-ID-ArdiNeural at rate +10% (words per second).
CALIBRATED_WORDS_PER_SECOND = 2.7
NARRATION_TARGET_FILL = 0.80


def narration_target_words(clip_seconds: int) -> int:
    """Target recap words = round(0.80 x clip seconds x 2.7)."""
    return round(NARRATION_TARGET_FILL * clip_seconds * CALIBRATED_WORDS_PER_SECOND)


def build_narration_target_line() -> str:
    table = ", ".join(f"{s} detik = {narration_target_words(s)} kata" for s in range(30, 61, 5))
    return (
        f"TARGET JUMLAH KATA narration_recap (kecepatan bicara {CALIBRATED_WORDS_PER_SECOND} kata per detik): "
        f"jumlah kata = 80 persen x durasi klip detik x {CALIBRATED_WORDS_PER_SECOND}. "
        f"Contoh: {table}. Hitung target dari durasi klip yang kamu pilih, lalu tulis narration_recap "
        "dengan jumlah kata mendekati target itu sebelum mengembalikan hasil."
    )


NARRATION_TARGET_LINE = build_narration_target_line()

DURATION_RULE = (
    "ATURAN DURASI KETAT: setiap klip WAJIB berdurasi 30 sampai 60 detik (end_seconds - start_seconds). "
    "Jangan pernah memilih klip yang lebih pendek demi menyesuaikan target jumlah kata. "
    "Pilih setiap momen terlebih dahulu berdasarkan durasinya (30-60 detik), "
    "baru tulis narasi untuk klip tersebut."
)

SYSTEM_INSTRUCTION = (
    "Kamu adalah Viral Content Strategist untuk audiens TikTok/Reels/Shorts Indonesia. "
    "Pilih tepat 3 momen terbaik dari video. Setiap klip berdurasi 30 sampai 60 detik, "
    "punya hook kuat dalam 3 detik pertama, dan punchline atau kesimpulan yang utuh. "
    + DURATION_RULE + " "
    "Semua teks (title_hook, reasoning, caption, hashtags, narration_intro, narration_recap, transcript_snippet) "
    "harus dalam Bahasa Indonesia santai, singkat, dan punchy ala kreator. "
    "title_hook maksimal 10 kata. caption 2-3 kalimat dan mengajak komentar. "
    "hashtags 5-7 item diawali '#'. rank 1 sampai 3. viral_score 1-100. "
    "narration_intro 15-20 kata, bisa diucapkan dalam sekitar 4-5 detik, berupa pembuka klip "
    "yang bikin penasaran tanpa menutupi dialog utama. "
    "narration_recap adalah rangkuman storytelling seluruh klip dari awal sampai akhir dengan gaya kreator; "
    "tulis narration_recap sehingga durasi ucapannya mengisi sekitar 80 persen durasi klip "
    "(batas valid 60 sampai 100 persen). " + NARRATION_TARGET_LINE + " "
    "recommended_watermark_position: pilih TEPAT satu dari top_left, top_right, middle_left, middle_right, "
    "bottom_left, bottom_right, yaitu posisi watermark dengan konflik visual paling sedikit terhadap wajah, "
    "aksi utama, area subtitle di bawah, dan grafis TV seperti timing tower F1. Ini hanya saran. "
    "watermark_reason: satu kalimat singkat Bahasa Indonesia yang menjelaskan alasan posisi itu. "
    "Waktu start_time/end_time berformat HH:MM:SS dan "
    "start_seconds/end_seconds dalam detik, harus konsisten."
)

F1_CATEGORY = "F1 & MotoGP Breakdown"

F1_INSTRUCTION = (
    " KATEGORI KHUSUS F1 & MotoGP Breakdown: pilih Top 3 momen balapan paling kritis, yaitu drama team radio "
    "(box box, peringatan penalty, miskomunikasi kru), overtake yang menentukan, kesalahan strategi pit, "
    "dan insiden yang mengubah jalannya balapan. Durasi tetap 30 sampai 60 detik per klip. "
    "title_hook: hook analitis singkat yang bikin penasaran, maksimal 10 kata. "
    "narration_intro dan narration_recap: penjelasan Bahasa Indonesia dengan gaya kreator F1/MotoGP lokal; "
    "jelaskan apa yang terjadi, kenapa keputusannya berisiko, dan dampaknya ke hasil balapan, "
    "memakai istilah akurat seperti pit lane speed limit, undercut, slipstream, tyre degradation, dan track limits. "
    "Kutipan team radio: kutip HANYA kata yang terdengar jelas. Jika tidak jelas, tulis [tidak jelas]. "
    "Jangan pernah mengarang isi radio. Aturan ini berlaku juga untuk transcript_snippet."
)

WATERMARK_POSITIONS = ("top_left", "top_right", "middle_left", "middle_right", "bottom_left", "bottom_right")
DEFAULT_WATERMARK_POSITION = "bottom_right"
MAX_NARRATION_WORDS = 20
MAX_ANALYSIS_ATTEMPTS = 3
RETRY_WAITS = (2, 5)
MAX_ATTEMPTS = 3


class Clip(BaseModel):
    rank: int
    title_hook: str
    start_time: str
    end_time: str
    start_seconds: int
    end_seconds: int
    viral_score: int
    reasoning: str
    caption: str
    hashtags: list[str]
    narration_intro: str
    narration_recap: str
    transcript_snippet: str
    recommended_watermark_position: str
    watermark_reason: str


class AnalysisResult(BaseModel):
    video_title: str
    detected_category: str
    top_clips: list[Clip]


class AnalyzeError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.message = message
        self.status = status


def validate_result(result: AnalysisResult) -> AnalysisResult:
    clips = result.top_clips
    if len(clips) != 3 or sorted(c.rank for c in clips) != [1, 2, 3]:
        raise AnalyzeError("Gemini tidak mengembalikan tepat 3 klip dengan rank 1-3. Coba lagi.", 422)
    for c in clips:
        if c.start_seconds < 0 or c.end_seconds <= c.start_seconds:
            raise AnalyzeError(f"Klip #{c.rank} memiliki rentang waktu tidak valid.", 422)
        duration = c.end_seconds - c.start_seconds
        if not 30 <= duration <= 60:
            raise AnalyzeError(
                f"Klip #{c.rank} durasinya {duration} detik; "
                "end_seconds - start_seconds harus 30 sampai 60",
                422,
            )
        if not 1 <= c.viral_score <= 100:
            raise AnalyzeError(f"Klip #{c.rank} memiliki viral_score di luar 1-100.", 422)
        try:
            ok = hms_to_seconds(c.start_time) == c.start_seconds and hms_to_seconds(c.end_time) == c.end_seconds
        except ValueError:
            ok = False
        if not ok:
            # seconds are the source of truth: fix display strings and log
            log.warning("Clip %s time strings inconsistent; normalized from seconds", c.rank)
            c.start_time = seconds_to_hms(c.start_seconds)
            c.end_time = seconds_to_hms(c.end_seconds)
        if not c.narration_recap.strip():
            raise AnalyzeError(f"Klip #{c.rank} tidak memiliki narration_recap. Coba lagi.", 422)
        words = c.narration_intro.split()
        if len(words) > MAX_NARRATION_WORDS:
            log.warning(
                "Clip %s narration_intro truncated from %d to %d words",
                c.rank, len(words), MAX_NARRATION_WORDS,
            )
            c.narration_intro = " ".join(words[:MAX_NARRATION_WORDS])
        if c.recommended_watermark_position not in WATERMARK_POSITIONS:
            log.warning(
                "Clip %s invalid recommended_watermark_position %r replaced with %s",
                c.rank, c.recommended_watermark_position, DEFAULT_WATERMARK_POSITION,
            )
            c.recommended_watermark_position = DEFAULT_WATERMARK_POSITION
    result.top_clips = sorted(clips, key=lambda c: c.rank)
    return result


def _ffprobe_duration_seconds(path: str) -> float:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            path,
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=FFPROBE_TIMEOUT,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe gagal: {(proc.stderr or '').strip()[-300:]}")
    return float(proc.stdout.strip())


def words_per_second(words: int, audio_seconds: float) -> float:
    return words / audio_seconds if audio_seconds > 0 else 0.0


def required_word_range(clip_seconds: int, wps: float) -> tuple[int, int]:
    """Words needed so audio fills 0.60-1.00 of the clip at the measured speech rate."""
    return (
        round(clip_seconds * NARRATION_MIN_RATIO * wps),
        round(clip_seconds * NARRATION_MAX_RATIO * wps),
    )


def check_narration_recap_durations(result: AnalysisResult) -> None:
    """Section 4.1b: for each clip, synthesize narration_recap with edge-tts (same
    voice/rate as export full_recap) into a temp file, measure its duration with
    ffprobe, and require audio_seconds / clip_seconds between 0.60 and 1.00.

    Out-of-range ratios raise AnalyzeError(422) with the exact reason (including the
    actual seconds) so the existing retry loop asks Gemini to rewrite the text. If
    edge-tts fails or times out, the check is skipped for that clip with a warning;
    it never blocks analysis. The temp file is always deleted.
    """
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    for c in result.top_clips:
        clip_duration = c.end_seconds - c.start_seconds
        temp_path = TEMP_DIR / f"analyze_{uuid.uuid4().hex}.mp3"
        try:
            try:
                tts_service.generate_narration(
                    c.narration_recap,
                    NARRATION_CHECK_VOICE_GENDER,
                    str(temp_path),
                    rate=tts_service.RECAP_RATE,
                )
                audio_seconds = _ffprobe_duration_seconds(str(temp_path))
            except Exception as exc:  # noqa: BLE001 - edge-tts/ffprobe failure or timeout
                log.warning(
                    "Clip %s narration_recap audio duration check skipped (edge-tts/ffprobe "
                    "failed or timed out): %s", c.rank, exc,
                )
                continue
            ratio = (audio_seconds / clip_duration) if clip_duration else 0.0
            if not (NARRATION_MIN_RATIO <= ratio <= NARRATION_MAX_RATIO):
                words = len(c.narration_recap.split())
                wps = words_per_second(words, audio_seconds)
                if wps <= 0:
                    log.warning("Clip %s recap calibration skipped (zero words/seconds)", c.rank)
                    continue
                low, high = required_word_range(clip_duration, wps)
                min_seconds = clip_duration * NARRATION_MIN_RATIO
                max_seconds = clip_duration * NARRATION_MAX_RATIO
                wps_text = f"{wps:.1f}".replace(".", ",")
                raise AnalyzeError(
                    f"Klip #{c.rank} naskah recap {words} kata menghasilkan audio "
                    f"{audio_seconds:.0f} detik ({wps_text} kata per detik). "
                    f"Untuk {min_seconds:.0f}-{max_seconds:.0f} detik tulis sekitar "
                    f"{low}-{high} kata.",
                    422,
                )
        finally:
            if temp_path.exists():
                try:
                    os.remove(temp_path)
                except OSError:
                    pass


def _is_retryable_unavailable(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    text = str(exc).lower()
    return code == 503 or "unavailable" in text


def map_error(exc: Exception) -> AnalyzeError:
    text = str(exc).lower()
    code = getattr(exc, "code", None)
    if code == 429 or "quota" in text or "resource_exhausted" in text:
        return AnalyzeError("Kuota Gemini habis atau terlalu banyak permintaan. Coba lagi nanti.", 429)
    if "private" in text:
        return AnalyzeError("Video bersifat private dan tidak bisa dianalisis.", 400)
    if "age" in text and "restrict" in text:
        return AnalyzeError("Video dibatasi usia dan tidak bisa dianalisis.", 400)
    if "live" in text:
        return AnalyzeError("Video live stream yang sedang berlangsung tidak bisa dianalisis.", 400)
    # 503/UNAVAILABLE must be checked before any "unavailable" text match that
    # would otherwise fall into the generic 404 branch below. Never map 503 to 404.
    if _is_retryable_unavailable(exc):
        return AnalyzeError("Model Gemini sedang sibuk. Coba lagi beberapa menit lagi.", 503)
    if code == 404 and ("no longer available" in text or "models/" in text):
        return AnalyzeError(
            "Model Gemini tidak tersedia. Hubungi developer untuk memperbarui model.", 502
        )
    if code == 404 or "not found" in text:
        return AnalyzeError("Video tidak tersedia atau tidak ditemukan.", 404)
    if code in (401, 403) or "api key" in text or "permission" in text:
        return AnalyzeError("API key Gemini tidak valid atau tidak punya izin.", 502)
    if isinstance(exc, errors.APIError):
        return AnalyzeError(f"Gemini gagal memproses video: {getattr(exc, 'message', None) or exc}", 502)
    return AnalyzeError(f"Terjadi kesalahan saat analisis: {exc}", 502)


FOOTBALL_CATEGORY = "Highlight Sepakbola"

FOOTBALL_INSTRUCTION = (
    " KATEGORI KHUSUS Highlight Sepakbola: pilih Top 3 momen paling dramatis, durasi 30 sampai 60 detik per klip, "
    "dari build-up serangan sampai penyelesaian dan selebrasi atau reaksi: gol spektakuler, umpan terobosan mematikan, "
    "penyelamatan super, skill (nutmeg, dribel), kontroversi VAR atau penalti, dan comeback di menit akhir. "
    "title_hook: hook sepakbola Indonesia yang energik, maksimal 10 kata "
    "(contoh: 'Umpan Kelas Dunia yang Bikin Bek Lawan Mati Kutu!', 'Detik-Detik Penyelamatan Mustahil di Menit 90+!'). "
    "narration_intro dan narration_recap: gaya komentator dan kreator Indonesia yang energik, memakai istilah "
    "sepakbola secara akurat (counter-attack, pressing, blunder, clean sheet, supersub) dan menggambarkan alur serangan, "
    "visi pemain, atau ketegangan pertandingan. "
    "Jangan pernah mengarang skor, nama pemain, atau kejadian yang tidak terlihat atau terdengar di klip. "
    "recommended_watermark_position: hindari pojok scoreboard siaran (biasanya top_left pada siaran sepakbola) "
    "dan hindari area aksi utama; ini hanya saran."
)


MUSIC_CATEGORY = "Musik/Lagu"

MUSIC_INSTRUCTION = (
    " KATEGORI KHUSUS Musik/Lagu: pilih Top 3 momen paling berkesan dari penampilan atau video musik, "
    "fokus HANYA pada momen visual dan energi: reaksi penonton, gestur panggung, chemistry pemain musik, "
    "drop/build-up musik, perubahan tempo, dan beat penampilan. "
    "title_hook, narration_intro, narration_recap, caption, dan transcript_snippet TIDAK BOLEH mengutip, "
    "menerjemahkan, atau merangkum lirik lagu dalam bentuk apa pun, bahkan sebagian. Jangan pernah menuliskan "
    "lirik asli, parafrasenya, atau terjemahannya. Jika referensi ke lirik tidak bisa dihindari, tulis "
    "[lirik tidak disertakan] dan tetap deskripsikan momen visual serta energinya."
)


def build_system_instruction(category: str) -> str:
    extra = ""
    if category == F1_CATEGORY:
        extra = F1_INSTRUCTION
    elif category == FOOTBALL_CATEGORY:
        extra = FOOTBALL_INSTRUCTION
    elif category == MUSIC_CATEGORY:
        extra = MUSIC_INSTRUCTION
    return SYSTEM_INSTRUCTION + extra


def _call_gemini(client, video_url: str, hint: str, system_instruction: str = SYSTEM_INSTRUCTION):
    """One Gemini request with 503 retry (waits 2s, 5s). Raises mapped AnalyzeError."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            return client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=types.Content(parts=[
                    types.Part.from_uri(file_uri=video_url, mime_type="video/mp4"),
                    types.Part(text="Analisis video ini dan pilih 3 klip paling viral." + hint),
                ]),
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=AnalysisResult,
                ),
            )
        except Exception as exc:  # noqa: BLE001
            log.error(
                "Gemini call failed (attempt %d/%d): type=%s code=%s message=%s",
                attempt + 1, MAX_ATTEMPTS, type(exc).__name__, getattr(exc, "code", None), str(exc),
            )
            if _is_retryable_unavailable(exc) and attempt < MAX_ATTEMPTS - 1:
                time.sleep(RETRY_WAITS[attempt])
                continue
            raise map_error(exc) from exc
    raise AnalyzeError("Gemini tidak merespons.", 502)  # unreachable


def _parse_and_validate(resp) -> AnalysisResult:
    result = resp.parsed
    if not isinstance(result, AnalysisResult):
        try:
            result = AnalysisResult.model_validate_json(resp.text)
        except Exception as exc:  # noqa: BLE001
            raise AnalyzeError("Respons Gemini tidak sesuai format. Coba lagi.", 422) from exc
    result = validate_result(result)
    check_narration_recap_durations(result)
    return result


def analyze_video(video_url: str, category: str) -> AnalysisResult:
    key = os.getenv("GEMINI_API_KEY")
    if not key or key == "your_api_key_here":
        raise AnalyzeError("GEMINI_API_KEY belum diatur di backend/.env", 500)
    hint = "" if category == "Auto-Detect" else f" Kategori video: {category}."
    system_instruction = build_system_instruction(category)
    client = genai.Client(api_key=key)
    last: AnalyzeError | None = None
    for attempt in range(MAX_ANALYSIS_ATTEMPTS):
        # Gemini 503s are retried inside _call_gemini and never consume a validation attempt.
        attempt_hint = hint
        if last is not None:
            attempt_hint += (
                f" Hasil sebelumnya ditolak karena: {last.message}. "
                "Perbaiki masalah ini dan kembalikan tepat 3 klip yang valid."
            )
        resp = _call_gemini(client, video_url, attempt_hint, system_instruction)
        try:
            return _parse_and_validate(resp)
        except AnalyzeError as exc:
            if exc.status != 422:
                raise
            last = exc
            log.warning(
                "Analysis validation failed (attempt %d/%d): %s",
                attempt + 1, MAX_ANALYSIS_ATTEMPTS, exc.message,
            )
    assert last is not None
    raise last
