import os
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path

from . import banner_service, framing_service, subtitle_service, tts_service, watermark_service
from .timeutil import hms_to_seconds

BASE = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE / "temp"
EXPORT_DIR = BASE / "exports"
TIMEOUT = 600
FFPROBE_TIMEOUT = 30


class ExportError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.message = message
        self.status = status


def check_tools() -> None:
    missing = [t for t in ("yt-dlp", "ffmpeg", "ffprobe") if shutil.which(t) is None]
    if missing:
        raise ExportError(
            f"{' dan '.join(missing)} tidak ditemukan di PATH. Install terlebih dahulu (lihat README).", 503
        )


def validate_range(start: str, end: str) -> tuple[int, int]:
    s, e = hms_to_seconds(start), hms_to_seconds(end)
    if e <= s:
        raise ValueError("end_time harus lebih besar dari start_time")
    if not 5 <= e - s <= 180:
        raise ValueError("Durasi klip harus antara 5 dan 180 detik")
    return s, e


def build_ytdlp_cmd(url: str, start: str, end: str, out_template: str) -> list[str]:
    return [
        "yt-dlp",
        "--no-playlist",
        "--download-sections", f"*{start}-{end}",
        "--force-keyframes-at-cuts",
        "-f", "bv*+ba/b",
        "--merge-output-format", "mp4",
        "-o", out_template,
        url,
    ]


SUBTITLE_FILENAME = "subtitle.ass"
NARRATION_STYLES = ("intro_hook", "full_recap")


def build_video_filter(
    aspect_ratio: str, subtitle_file: str | None = None, drawtext: str | None = None,
    watermark: str | None = None,
) -> str | None:
    """crop (9:16, 4:5, 1:1; none for 16:9), then drawtext banner, then drawtext watermark, then subtitles.

    subtitle_file must be a RELATIVE name (ffmpeg runs with cwd=temp).
    """
    if aspect_ratio not in framing_service.ASPECT_RATIOS:
        raise ValueError("aspect_ratio tidak dikenal")
    parts = []
    crop = framing_service.crop_filter(aspect_ratio)
    if crop:
        parts.append(crop)
    if drawtext:
        parts.append(drawtext)
    if watermark:
        parts.append(watermark)
    if subtitle_file:
        if Path(subtitle_file).name != subtitle_file or ":" in subtitle_file:
            raise ValueError("subtitle_file harus nama file relatif tanpa path/drive letter")
        parts.append(f"subtitles={subtitle_file}")
    return ",".join(parts) or None


def build_ffmpeg_cmd(
    src: str, dst: str, aspect_ratio: str, subtitle_file: str | None = None, drawtext: str | None = None,
    watermark: str | None = None,
) -> list[str]:
    cmd = ["ffmpeg", "-y", "-i", src]
    vf = build_video_filter(aspect_ratio, subtitle_file, drawtext, watermark)
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", dst]
    return cmd


def build_video_graph(
    aspect_ratio: str, framing_mode: str = "center_crop", subtitle_file: str | None = None,
    drawtext: str | None = None, watermark: str | None = None,
) -> str:
    """Video part of a -filter_complex graph, ending in [vout].

    blurred_fit (or crop / passthrough) produces [vbase]; banner, watermark and
    subtitles are then applied to it in that order.
    """
    if framing_service.effective_mode(aspect_ratio, framing_mode) == "blurred_fit":
        base = framing_service.build_blurred_fit_graph(aspect_ratio, "0:v", "vbase")
    else:
        base = f"[0:v]{framing_service.crop_filter(aspect_ratio) or 'null'}[vbase]"
    # build_video_filter(16:9) yields only the post-processing filters
    post = build_video_filter("16:9", subtitle_file, drawtext, watermark) or "null"
    return f"{base};[vbase]{post}[vout]"


def build_blurred_fit_ffmpeg_cmd(
    src: str, dst: str, aspect_ratio: str, subtitle_file: str | None = None,
    drawtext: str | None = None, watermark: str | None = None,
) -> list[str]:
    """blurred_fit without narration: one -filter_complex, no -vf."""
    graph = build_video_graph(aspect_ratio, "blurred_fit", subtitle_file, drawtext, watermark)
    return [
        "ffmpeg", "-y", "-i", src,
        "-filter_complex", graph,
        "-map", "[vout]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", dst,
    ]


def build_ducking_ffmpeg_cmd(
    video_src: str, narration_src: str, dst: str, aspect_ratio: str, duration: float,
    subtitle_file: str | None = None, narration_style: str = "intro_hook",
    drawtext: str | None = None, watermark: str | None = None, framing_mode: str = "center_crop",
) -> list[str]:
    """ffmpeg command mixing original audio (20%) with narration.

    intro_hook: original ducked only while narration plays (0..D). full_recap: 20% for the whole clip.
    Video and audio are built in ONE -filter_complex with labeled outputs [vout] and [aout]; no -vf.
    """
    if narration_style not in NARRATION_STYLES:
        raise ValueError("narration_style tidak dikenal")
    video_graph = build_video_graph(aspect_ratio, framing_mode, subtitle_file, drawtext, watermark)
    d = f"{duration:.2f}"
    if narration_style == "full_recap":
        orig = "[0:a]volume=0.2[orig];"
    else:
        orig = f"[0:a]volume=enable='between(t,0,{d})':volume=0.2[orig];"
    filter_complex = (
        f"{video_graph};"
        f"{orig}"
        f"[1:a]volume=1.0[nar];"
        f"[orig][nar]amix=inputs=2:duration=first:normalize=0[aout]"
    )
    return [
        "ffmpeg", "-y", "-i", video_src, "-i", narration_src,
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac",
        dst,
    ]


def run(cmd: list[str], cwd: str | None = None) -> None:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd)
    try:
        _, err = proc.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise ExportError(f"Proses {cmd[0]} melebihi batas waktu {TIMEOUT} detik", 504)
    if proc.returncode != 0:
        raise ExportError(f"{cmd[0]} gagal: {(err or '').strip()[-400:]}", 502)


def measure_duration(path: str) -> float:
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
        raise ExportError(f"ffprobe gagal mengukur durasi narasi: {(proc.stderr or '').strip()[-300:]}", 502)
    try:
        return float(proc.stdout.strip())
    except ValueError as exc:
        raise ExportError("ffprobe tidak mengembalikan durasi narasi yang valid.", 502) from exc


def export_clip(
    url: str,
    start: str,
    end: str,
    rank: int,
    aspect_ratio: str,
    use_narration: bool = False,
    narration_style: str = "intro_hook",
    narration_text: str = "",
    voice_gender: str = "male",
    use_subtitle: bool = False,
    subtitle_style: str = "classic_white",
    show_top_hook: bool = False,
    hook_text: str = "",
    use_watermark: bool = True,
    watermark_text: str = watermark_service.DEFAULT_TEXT,
    watermark_position: str = watermark_service.DEFAULT_POSITION,
    framing_mode: str = "center_crop",
) -> dict:
    if narration_style not in NARRATION_STYLES:
        raise ExportError("narration_style harus intro_hook atau full_recap", 422)
    try:
        mode = framing_service.effective_mode(aspect_ratio, framing_mode)
    except ValueError as exc:
        raise ExportError(str(exc), 422) from exc
    if show_top_hook:
        try:
            hook_text = banner_service.validate_hook(hook_text)
        except banner_service.BannerError as exc:
            raise ExportError(exc.message, exc.status) from exc
    applied_position = None
    position_note = None
    if use_watermark:
        try:
            watermark_text = watermark_service.validate_text(watermark_text)
            applied_position, position_note = watermark_service.resolve_position(watermark_position, show_top_hook)
        except watermark_service.WatermarkError as exc:
            raise ExportError(exc.message, exc.status) from exc
    s, e = validate_range(start, end)
    clip_duration = e - s
    if use_narration:
        try:
            tts_service.validate_length(narration_text, narration_style)
        except tts_service.TTSError as exc:
            raise ExportError(exc.message, exc.status) from exc
    check_tools()
    if show_top_hook:
        try:
            banner_service.check_font()
        except banner_service.BannerError as exc:
            raise ExportError(exc.message, exc.status) from exc
    if use_watermark:
        try:
            watermark_service.check_font()
        except watermark_service.WatermarkError as exc:
            raise ExportError(exc.message, exc.status) from exc
    if use_subtitle:
        try:
            subtitle_service.check_libass()
        except subtitle_service.SubtitleError as exc:
            raise ExportError(exc.message, exc.status) from exc
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex
    template = str(TEMP_DIR / f"{uid}.%(ext)s")
    filename = f"clipinmoy_rank{rank}_{datetime.now():%Y%m%d_%H%M%S}.mp4"
    out = EXPORT_DIR / filename
    narration_path = TEMP_DIR / f"narration_{uid}.mp3"
    subtitle_path = TEMP_DIR / SUBTITLE_FILENAME
    hook_path = TEMP_DIR / banner_service.HOOK_FILENAME
    watermark_path = TEMP_DIR / watermark_service.WATERMARK_FILENAME
    try:
        run(build_ytdlp_cmd(url, start, end, template))
        downloaded = [p for p in TEMP_DIR.glob(f"{uid}.*") if p.suffix != ".part"]
        if not downloaded:
            raise ExportError("File hasil unduhan tidak ditemukan", 502)
        video_src = str(downloaded[0])

        narration_duration = None
        if use_narration:
            try:
                rate = tts_service.RECAP_RATE if narration_style == "full_recap" else None
                tts_service.generate_narration(narration_text, voice_gender, str(narration_path), rate=rate)
            except tts_service.TTSError as exc:
                raise ExportError(exc.message, exc.status) from exc
            narration_duration = measure_duration(str(narration_path))
            if narration_duration > clip_duration:
                raise ExportError(
                    "Narasi terlalu panjang untuk durasi klip. Persingkat teks.", 422
                )

        sub_name = None
        if use_subtitle:
            try:
                words = subtitle_service.build_words(
                    use_narration=use_narration,
                    narration_text=tts_service.sanitize_text(narration_text),
                    narration_duration=narration_duration,
                    media_path=video_src,
                )
                subtitle_service.generate_ass_subtitle(words, aspect_ratio, subtitle_style, str(subtitle_path), mode)
            except subtitle_service.SubtitleError as exc:
                raise ExportError(exc.message, exc.status) from exc
            sub_name = SUBTITLE_FILENAME

        drawtext = None
        if show_top_hook:
            wrapped = banner_service.write_hook_file(hook_text, aspect_ratio, str(hook_path))
            drawtext = banner_service.build_drawtext_filter(banner_service.HOOK_FILENAME, aspect_ratio, wrapped, mode)

        wm_filter = None
        if use_watermark:
            watermark_service.write_watermark_file(watermark_text, str(watermark_path))
            wm_filter = watermark_service.build_drawtext_filter(
                watermark_service.WATERMARK_FILENAME, aspect_ratio, applied_position
            )

        cwd = str(TEMP_DIR) if (sub_name or drawtext or wm_filter) else None
        fit = mode == "blurred_fit"
        if use_narration:
            cmd = build_ducking_ffmpeg_cmd(
                video_src, str(narration_path), str(out), aspect_ratio, narration_duration, sub_name,
                narration_style=narration_style, drawtext=drawtext, watermark=wm_filter,
                framing_mode=mode,
            )
        elif fit:
            cmd = build_blurred_fit_ffmpeg_cmd(video_src, str(out), aspect_ratio, sub_name, drawtext, wm_filter)
        else:
            cmd = build_ffmpeg_cmd(video_src, str(out), aspect_ratio, sub_name, drawtext, wm_filter)
        if cwd:
            run(cmd, cwd=cwd)
        else:
            run(cmd)
    finally:
        for p in TEMP_DIR.glob(f"{uid}.*"):
            try:
                os.remove(p)
            except OSError:
                pass
        for extra in (narration_path, subtitle_path, hook_path, watermark_path):
            if extra.exists():
                try:
                    os.remove(extra)
                except OSError:
                    pass
    return {
        "status": "ok",
        "output_path": str(out.resolve()),
        "filename": filename,
        "duration_seconds": clip_duration,
        "applied_watermark_position": applied_position,
        "watermark_note": position_note,
    }
