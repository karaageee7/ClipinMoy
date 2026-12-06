import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import export_service as ex  # noqa: E402
from services import gemini_service as gs  # noqa: E402
from services import tts_service as tts  # noqa: E402
from services.gemini_service import AnalysisResult, AnalyzeError, map_error, validate_result  # noqa: E402
from services.timeutil import extract_video_id, hms_to_seconds, seconds_to_hms  # noqa: E402

# Captured before any test patches gs.check_narration_recap_durations, so dedicated
# 4.1b tests can call the real implementation directly while other analyze tests get
# a no-op default (see _no_live_narration_duration_check below) and never hit real
# edge-tts/ffprobe.
_real_check_narration_recap_durations = gs.check_narration_recap_durations


@pytest.fixture(autouse=True)
def _no_live_narration_duration_check():
    """Default-mock the 4.1b narration duration check for every test so analyze_video
    never makes a live edge-tts or ffprobe call. Tests that exercise 4.1b directly call
    _real_check_narration_recap_durations themselves instead of going through gs.check_narration_recap_durations.
    """
    with patch.object(gs, "check_narration_recap_durations", lambda result: None):
        yield


def test_time_roundtrip():
    assert hms_to_seconds("01:02:03") == 3723
    assert seconds_to_hms(3723) == "01:02:03"
    with pytest.raises(ValueError):
        hms_to_seconds("1:99:00")


def test_video_id():
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("https://example.com/watch?v=dQw4w9WgXcQ") is None


def test_duration_validation():
    assert ex.validate_range("00:00:00", "00:00:30") == (0, 30)
    for s, e in [("00:00:10", "00:00:10"), ("00:00:00", "00:00:04"), ("00:00:00", "00:03:01")]:
        with pytest.raises(ValueError):
            ex.validate_range(s, e)


def test_ffmpeg_cmd():
    c = ex.build_ffmpeg_cmd("in.mp4", "out.mp4", "9:16")
    assert "crop=ih*9/16:ih" in c and "libx264" in c and c[-1] == "out.mp4"
    assert "-vf" not in ex.build_ffmpeg_cmd("in.mp4", "out.mp4", "16:9")


def test_ducking_ffmpeg_cmd():
    c = ex.build_ducking_ffmpeg_cmd("video.mp4", "narration.mp3", "out.mp4", "9:16", 4.5)
    assert c[0:3] == ["ffmpeg", "-y", "-i"]
    assert "video.mp4" in c and "narration.mp3" in c
    assert "-filter_complex" in c
    fc = c[c.index("-filter_complex") + 1]
    assert "crop=ih*9/16:ih" in fc
    assert "between(t,0,4.50)" in fc
    assert "volume=0.2[orig]" in fc
    assert "volume=1.0[nar]" in fc
    assert "amix=inputs=2:duration=first:normalize=0[aout]" in fc
    assert "[vout]" in c and "-vf" not in c
    assert "[aout]" in c
    assert c[-1] == "out.mp4"

    c2 = ex.build_ducking_ffmpeg_cmd("video.mp4", "narration.mp3", "out.mp4", "16:9", 3.0)
    assert "-vf" not in c2
    assert "between(t,0,3.00)" in c2[c2.index("-filter_complex") + 1]


def _result(dur=40, narration="Narasi singkat yang bikin penasaran banget", recap=None,
            wm_pos="bottom_left"):
    if recap is None:
        recap = " ".join(f"rekap{i}" for i in range(dur * 2))  # non-empty placeholder recap
    clips = [dict(rank=i, title_hook="h", start_time="00:00:00", end_time=f"00:00:{dur:02d}",
                  start_seconds=0, end_seconds=dur, viral_score=80, reasoning="r",
                  caption="c", hashtags=["#a"] * 5, narration_intro=narration, narration_recap=recap,
                  transcript_snippet="t", recommended_watermark_position=wm_pos,
                  watermark_reason="Area kosong") for i in (1, 2, 3)]
    return AnalysisResult(video_title="v", detected_category="x", top_clips=clips)


def test_validate_result():
    assert len(validate_result(_result()).top_clips) == 3
    with pytest.raises(AnalyzeError):
        validate_result(_result(dur=20))


def test_narration_intro_truncation(caplog):
    long_text = " ".join(f"kata{i}" for i in range(30))
    with caplog.at_level("WARNING", logger="clipinmoy"):
        result = validate_result(_result(narration=long_text))
    for c in result.top_clips:
        assert len(c.narration_intro.split()) == 20
        assert c.narration_intro == " ".join(f"kata{i}" for i in range(20))
    assert "truncated" in caplog.text


def test_empty_recap_rejected():
    with pytest.raises(AnalyzeError) as exc_info:
        validate_result(_result(recap="   "))
    assert exc_info.value.status == 422


def test_narration_recap_below_minimum_words_per_second_rejected():
    """Old hard word-count minimum must be gone: a short recap no longer fails
    schema validation on word count (duration-based audio check handles length now)."""
    short_recap = " ".join(f"kata{i}" for i in range(5))
    result = validate_result(_result(dur=30, recap=short_recap))
    assert all(c.narration_recap == short_recap for c in result.top_clips)


def test_narration_duration_check_accepts_ratio_in_range(tmp_path):
    result = _result(dur=40)
    with patch.object(gs, "TEMP_DIR", tmp_path), \
            patch.object(gs.tts_service, "generate_narration", return_value="x") as fake_gen, \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=30.0):
        _real_check_narration_recap_durations(result)  # ratio 30/40 = 0.75, in range
    assert fake_gen.call_count == 3


def test_narration_duration_check_rejects_ratio_below_60_percent():
    result = _result(dur=50)
    with patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=20.0):  # ratio 0.4
        with pytest.raises(AnalyzeError) as exc_info:
            _real_check_narration_recap_durations(result)
    assert exc_info.value.status == 422
    assert "Klip #1" in exc_info.value.message
    # 100 words -> 20 s => 5.0 wps; 30-50 s needs 150-250 words
    assert exc_info.value.message == (
        "Klip #1 naskah recap 100 kata menghasilkan audio 20 detik (5,0 kata per detik). "
        "Untuk 30-50 detik tulis sekitar 150-250 kata."
    )


def test_words_per_second_calculation():
    assert gs.words_per_second(40, 18.0) == pytest.approx(2.2222, abs=1e-3)
    assert gs.words_per_second(100, 20.0) == 5.0
    assert gs.words_per_second(10, 0) == 0.0


def test_required_word_range_rounding():
    assert gs.required_word_range(37, 2.2222) == (49, 82)  # 37*0.6*2.2222=49.3, 37*2.2222=82.2
    assert gs.required_word_range(30, 2.0) == (36, 60)
    low, high = gs.required_word_range(45, 2.5)
    assert (low, high) == (68, 112) and low < high


def test_narration_duration_check_rejects_ratio_above_100_percent():
    result = _result(dur=30)
    with patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=35.0):  # ratio ~1.17
        with pytest.raises(AnalyzeError) as exc_info:
            _real_check_narration_recap_durations(result)
    assert exc_info.value.status == 422
    # 60 words -> 35 s => 1.7 wps; 30 s clip needs 18-30 s => 31-51 words
    assert "60 kata menghasilkan audio 35 detik (1,7 kata per detik)" in exc_info.value.message
    assert "Untuk 18-30 detik tulis sekitar 31-51 kata." in exc_info.value.message


def test_narration_duration_check_boundaries_accepted():
    result = _result(dur=40)
    with patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=24.0):  # exactly 60%
        _real_check_narration_recap_durations(result)  # must not raise
    with patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=40.0):  # exactly 100%
        _real_check_narration_recap_durations(result)  # must not raise


def test_narration_duration_check_skips_on_edge_tts_failure(caplog):
    result = _result(dur=40)
    with caplog.at_level("WARNING", logger="clipinmoy"):
        with patch.object(gs.tts_service, "generate_narration", side_effect=tts.TTSError("gagal", 503)):
            _real_check_narration_recap_durations(result)  # must not raise, just warn
    assert "skipped" in caplog.text


def test_narration_duration_check_skips_on_ffprobe_timeout(caplog):
    result = _result(dur=40)
    with caplog.at_level("WARNING", logger="clipinmoy"):
        with patch.object(gs.tts_service, "generate_narration", return_value="x"), \
                patch.object(gs, "_ffprobe_duration_seconds", side_effect=TimeoutError("ffprobe timed out")):
            _real_check_narration_recap_durations(result)  # must not raise, just warn
    assert "skipped" in caplog.text


def test_narration_duration_check_cleans_up_temp_files(tmp_path):
    result = _result(dur=40)
    created: list[Path] = []

    def fake_generate(text, voice, out_path, rate=None):
        Path(out_path).write_bytes(b"audio")
        created.append(Path(out_path))
        return text

    with patch.object(gs, "TEMP_DIR", tmp_path), \
            patch.object(gs.tts_service, "generate_narration", side_effect=fake_generate), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=30.0):
        _real_check_narration_recap_durations(result)
    assert len(created) == 3
    assert all(not p.exists() for p in created)


def test_narration_duration_check_cleans_up_temp_file_even_on_rejection(tmp_path):
    result = _result(dur=40)
    created: list[Path] = []

    def fake_generate(text, voice, out_path, rate=None):
        Path(out_path).write_bytes(b"audio")
        created.append(Path(out_path))
        return text

    with patch.object(gs, "TEMP_DIR", tmp_path), \
            patch.object(gs.tts_service, "generate_narration", side_effect=fake_generate), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=5.0):  # ratio too low
        with pytest.raises(AnalyzeError):
            _real_check_narration_recap_durations(result)
    assert created
    assert not created[0].exists()


def test_music_category_prompt_forbids_lyrics():
    instruction = gs.build_system_instruction(gs.MUSIC_CATEGORY)
    lowered = instruction.lower()
    assert "lirik" in lowered
    assert "mengutip" in lowered
    assert "menerjemahkan" in lowered
    assert "merangkum" in lowered


def _run_analyze(responses):
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = responses
    with patch.object(gs, "genai") as fake_genai, patch.object(gs.time, "sleep"), \
            patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
        fake_genai.Client.return_value = fake_client
        try:
            return gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "Auto-Detect"), fake_client
        except AnalyzeError as exc:
            return exc, fake_client


def _resp(result):
    r = MagicMock()
    r.parsed = result
    return r


def test_analyze_retries_invalid_output_then_succeeds(caplog):
    with caplog.at_level("WARNING", logger="clipinmoy"):
        out, client = _run_analyze([_resp(_result(recap="")), _resp(_result(dur=20)), _resp(_result())])
    assert isinstance(out, AnalysisResult)
    assert client.models.generate_content.call_count == 3
    assert "tidak memiliki narration_recap" in caplog.text
    assert "harus 30 sampai 60" in caplog.text


def test_analyze_invalid_output_exhausted_returns_422_with_last_reason():
    out, client = _run_analyze([_resp(_result(recap="")), _resp(_result(recap="")), _resp(_result(dur=20))])
    assert isinstance(out, AnalyzeError) and out.status == 422
    assert "harus 30 sampai 60" in out.message
    assert client.models.generate_content.call_count == 3


class _FakeAPIError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def test_map_error_model_not_found():
    exc = _FakeAPIError(404, "models/gemini-2.5-flash is not found or no longer available")
    err = map_error(exc)
    assert err.status == 502
    assert "Model Gemini tidak tersedia" in err.message


def test_map_error_video_not_found():
    exc = _FakeAPIError(404, "Requested entity was not found.")
    err = map_error(exc)
    assert err.status == 404
    assert "Video tidak tersedia" in err.message


def test_map_error_quota():
    exc = _FakeAPIError(429, "Resource exhausted: quota exceeded")
    err = map_error(exc)
    assert err.status == 429


def test_map_error_503_never_maps_to_404():
    exc = _FakeAPIError(503, "503 UNAVAILABLE. The model is overloaded.")
    err = map_error(exc)
    assert err.status == 503
    assert err.status != 404
    assert "Model Gemini sedang sibuk" in err.message


def test_analyze_video_retries_then_succeeds():
    fake_client = MagicMock()
    fail1 = _FakeAPIError(503, "503 UNAVAILABLE.")
    fail2 = _FakeAPIError(503, "503 UNAVAILABLE.")
    success = MagicMock()
    success.parsed = _result()
    fake_client.models.generate_content.side_effect = [fail1, fail2, success]

    with patch.object(gs, "genai") as fake_genai, patch.object(gs.time, "sleep") as fake_sleep, \
            patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
        fake_genai.Client.return_value = fake_client
        result = gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "Auto-Detect")

    assert isinstance(result, AnalysisResult)
    assert fake_client.models.generate_content.call_count == 3
    fake_sleep.assert_any_call(2)
    fake_sleep.assert_any_call(5)


def test_analyze_video_503_exhausted_returns_503():
    fake_client = MagicMock()
    fail = _FakeAPIError(503, "503 UNAVAILABLE.")
    fake_client.models.generate_content.side_effect = [fail, fail, fail]

    with patch.object(gs, "genai") as fake_genai, patch.object(gs.time, "sleep"), \
            patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
        fake_genai.Client.return_value = fake_client
        with pytest.raises(AnalyzeError) as exc_info:
            gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "Auto-Detect")

    assert exc_info.value.status == 503
    assert exc_info.value.status != 404
    assert fake_client.models.generate_content.call_count == 3


def test_tts_sanitize_text():
    dirty = "Halo\x00\x07 dunia\n\tini\x1f narasi"
    clean = tts.sanitize_text(dirty)
    assert "\x00" not in clean and "\x07" not in clean and "\x1f" not in clean
    assert "\n" in clean and "\t" in clean
    assert len(tts.sanitize_text("a" * 500)) == 500  # never truncates silently


def test_tts_limits_per_style():
    assert tts.MAX_CHARS == {"intro_hook": 200, "full_recap": 1000}
    assert len(tts.validate_length("a" * 200, "intro_hook")) == 200
    assert len(tts.validate_length("a" * 1000, "full_recap")) == 1000
    assert len(tts.validate_length("a" * 500, "full_recap")) == 500


@pytest.mark.parametrize("style,n", [("intro_hook", 201), ("full_recap", 1001)])
def test_tts_over_limit_raises_422(style, n):
    with pytest.raises(tts.TTSError) as exc_info:
        tts.validate_length("a" * n, style)
    assert exc_info.value.status == 422


@pytest.mark.parametrize("style,n", [("intro_hook", 201), ("full_recap", 1001)])
def test_export_over_limit_returns_422(style, n):
    with pytest.raises(ex.ExportError) as exc_info:
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                       use_narration=True, narration_style=style, narration_text="a" * n)
    assert exc_info.value.status == 422


def test_export_full_recap_allows_text_over_200(tmp_path):
    long_text = "a" * 600
    calls, _ = _narration_export(tmp_path, "full_recap", dur=25.0, text=long_text)
    assert calls


def test_tts_generate_narration_calls_edge_tts(tmp_path):
    out_path = tmp_path / "narration.mp3"

    class FakeCommunicate:
        def __init__(self, text, voice):
            self.text = text
            self.voice = voice

        async def save(self, path):
            Path(path).write_bytes(b"audio")

    with patch.object(tts, "edge_tts") as fake_edge:
        fake_edge.Communicate.side_effect = FakeCommunicate
        used_text = tts.generate_narration("Halo dunia", "female", str(out_path))

    assert used_text == "Halo dunia"
    assert out_path.exists()


def test_tts_generate_narration_error_maps_to_503(tmp_path):
    out_path = tmp_path / "narration.mp3"
    with patch.object(tts, "edge_tts") as fake_edge:
        fake_edge.Communicate.side_effect = RuntimeError("network down")
        with pytest.raises(tts.TTSError) as exc_info:
            tts.generate_narration("Halo dunia", "male", str(out_path))
    assert exc_info.value.status == 503


def test_export_with_mocked_subprocess(tmp_path):
    calls = []
    tdir, edir = tmp_path / "t", tmp_path / "e"

    def fake_run(cmd):
        calls.append(cmd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")

    with patch.object(ex, "check_tools"), patch.object(ex, "run", fake_run), \
            patch.object(ex, "TEMP_DIR", tdir), patch.object(ex, "EXPORT_DIR", edir):
        r = ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                           use_watermark=False)
    assert r["duration_seconds"] == 30 and [c[0] for c in calls] == ["yt-dlp", "ffmpeg"]
    assert not list(tdir.glob("*"))
    assert "*00:00:00-00:00:30" in calls[0]


def test_export_with_narration_mocked(tmp_path):
    calls = []
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir()

    def fake_run(cmd):
        calls.append(cmd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")

    def fake_generate_narration(text, voice_gender, out_path, rate=None):
        Path(out_path).write_bytes(b"audio")
        return text

    with patch.object(ex, "check_tools"), patch.object(ex, "run", fake_run), \
            patch.object(ex, "TEMP_DIR", tdir), patch.object(ex, "EXPORT_DIR", edir), \
            patch.object(ex.tts_service, "generate_narration", fake_generate_narration), \
            patch.object(ex, "measure_duration", return_value=4.0):
        r = ex.export_clip(
            "https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
            use_narration=True, narration_text="Halo dunia", voice_gender="male",
            use_watermark=False,
        )
    assert r["duration_seconds"] == 30
    assert [c[0] for c in calls] == ["yt-dlp", "ffmpeg"]
    assert not list(tdir.glob("*"))
    assert "-filter_complex" in calls[1]


def test_export_narration_longer_than_clip_returns_422(tmp_path):
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir()

    def fake_run(cmd):
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")

    def fake_generate_narration(text, voice_gender, out_path, rate=None):
        Path(out_path).write_bytes(b"audio")
        return text

    with patch.object(ex, "check_tools"), patch.object(ex, "run", fake_run), \
            patch.object(ex, "TEMP_DIR", tdir), patch.object(ex, "EXPORT_DIR", edir), \
            patch.object(ex.tts_service, "generate_narration", fake_generate_narration), \
            patch.object(ex, "measure_duration", return_value=999.0):
        with pytest.raises(ex.ExportError) as exc_info:
            ex.export_clip(
                "https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                use_narration=True, narration_text="Halo dunia", voice_gender="male",
            )
    assert exc_info.value.status == 422
    assert "Narasi terlalu panjang" in exc_info.value.message
    assert not list(tdir.glob("*"))


# ---------------- subtitle feature ----------------
from services import subtitle_service as sub  # noqa: E402


def _words(n, step=0.5):
    return [(f"w{i}", i * step, (i + 1) * step) for i in range(n)]


def test_chunk_words_3_to_5_and_timestamps():
    for n in range(3, 40):
        lines = sub.chunk_words(_words(n))
        counts = [len(t.split()) for t, _, _ in lines]
        assert sum(counts) == n and all(3 <= c <= 5 for c in counts), (n, counts)
    lines = sub.chunk_words(_words(8))
    assert lines[0][1] == 0.0 and lines[-1][2] == 4.0
    assert lines[0][2] == lines[1][1]


def test_ass_generation_header_and_style(tmp_path):
    out = tmp_path / "s.ass"
    sub.generate_ass_subtitle(_words(6), "9:16", "tiktok_yellow", str(out))
    txt = out.read_text(encoding="utf-8")
    assert "PlayResX: 608" in txt and "PlayResY: 1080" in txt
    style = [ln for ln in txt.splitlines() if ln.startswith("Style:")]
    assert len(style) == 1
    f = style[0].split(",")
    assert f[1] == "Arial" and f[2] == "54" and f[3] == "&H0000FFFF" and f[5] == "&H00000000"
    assert f[7] == "1" and f[15] == "1" and f[16] == "3" and f[17] == "0" and f[18] == "2"
    assert f[21] == "162"  # MarginV 15% of 1080
    assert txt.count("Dialogue:") == 2

    sub.generate_ass_subtitle(_words(4), "16:9", "classic_white", str(out))
    txt = out.read_text(encoding="utf-8")
    assert "PlayResX: 1920" in txt and "&H00FFFFFF" in txt
    assert [ln for ln in txt.splitlines() if ln.startswith("Style:")][0].split(",")[21] == "86"  # 8%


def test_subtitle_ffmpeg_filter_order_and_relative_name():
    c = ex.build_ffmpeg_cmd("in.mp4", "out.mp4", "9:16", "subtitle.ass")
    assert c[c.index("-vf") + 1] == "crop=ih*9/16:ih,subtitles=subtitle.ass"
    c = ex.build_ffmpeg_cmd("in.mp4", "out.mp4", "16:9", "subtitle.ass")
    assert c[c.index("-vf") + 1] == "subtitles=subtitle.ass"
    with pytest.raises(ValueError):
        ex.build_ffmpeg_cmd("in.mp4", "out.mp4", "9:16", "C:/x/subtitle.ass")


def _export_env(tmp_path, calls, cwds):
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir()

    def fake_run(cmd, cwd=None):
        calls.append(cmd)
        cwds.append(cwd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")
        elif cmd[0] == "ffmpeg":
            assert (tdir / "subtitle.ass").exists()

    return tdir, edir, fake_run


def test_export_subtitle_whisper_path(tmp_path):
    calls, cwds = [], []
    tdir, edir, fake_run = _export_env(tmp_path, calls, cwds)
    with patch.object(ex, "check_tools"), patch.object(ex.subtitle_service, "check_libass"), \
            patch.object(ex, "run", fake_run), patch.object(ex, "TEMP_DIR", tdir), \
            patch.object(ex, "EXPORT_DIR", edir), \
            patch.object(sub, "transcribe_words", return_value=_words(6)) as whisper:
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                       use_subtitle=True, subtitle_style="classic_white", use_watermark=False)
    whisper.assert_called_once()
    ff = calls[-1]
    assert cwds[-1] == str(tdir)
    assert ff[ff.index("-vf") + 1] == "crop=ih*9/16:ih,subtitles=subtitle.ass"
    assert not list(tdir.glob("*"))


def test_export_subtitle_with_narration_skips_whisper(tmp_path):
    calls, cwds = [], []
    tdir, edir, fake_run = _export_env(tmp_path, calls, cwds)
    captured = {}
    real_gen = sub.generate_ass_subtitle

    def spy_gen(words, ar, style, out, mode="center_crop"):
        captured["words"] = words
        return real_gen(words, ar, style, out, mode)

    def fake_tts(text, gender, out_path, rate=None):
        Path(out_path).write_bytes(b"audio")
        return text

    with patch.object(ex, "check_tools"), patch.object(ex.subtitle_service, "check_libass"), \
            patch.object(ex, "run", fake_run), patch.object(ex, "TEMP_DIR", tdir), \
            patch.object(ex, "EXPORT_DIR", edir), \
            patch.object(ex.tts_service, "generate_narration", fake_tts), \
            patch.object(ex, "measure_duration", return_value=4.0), \
            patch.object(sub, "transcribe_words") as whisper, \
            patch.object(ex.subtitle_service, "generate_ass_subtitle", spy_gen):
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "16:9",
                       use_narration=True, narration_text="satu dua tiga empat lima enam",
                       use_subtitle=True, subtitle_style="tiktok_yellow", use_watermark=False)
    whisper.assert_not_called()
    assert [w for w, _, _ in captured["words"]] == "satu dua tiga empat lima enam".split()
    assert captured["words"][-1][2] == pytest.approx(4.0)
    ff = calls[-1]
    assert "-vf" not in ff
    assert "[vbase]subtitles=subtitle.ass[vout]" in ff[ff.index("-filter_complex") + 1]
    assert not list(tdir.glob("*"))


def test_export_subtitle_missing_libass_clear_error(tmp_path):
    fake_proc = MagicMock(returncode=0, stdout=" ... scale  V->V  Scale\n", stderr="")
    with patch.object(ex, "check_tools"), patch.object(sub.subprocess, "run", return_value=fake_proc):
        with pytest.raises(ex.ExportError) as exc_info:
            ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                           use_subtitle=True)
    assert exc_info.value.status == 503 and "libass" in exc_info.value.message


# ---------------- narration styles (revision 4) ----------------
def test_ducking_full_recap_filter_has_no_enable_clause():
    c = ex.build_ducking_ffmpeg_cmd("v.mp4", "n.mp3", "o.mp4", "16:9", 12.0, narration_style="full_recap")
    fc = c[c.index("-filter_complex") + 1]
    assert fc == (
        "[0:v]null[vbase];[vbase]null[vout];"
        "[0:a]volume=0.2[orig];[1:a]volume=1.0[nar];"
        "[orig][nar]amix=inputs=2:duration=first:normalize=0[aout]"
    )
    assert "enable" not in fc and "between" not in fc


def test_ducking_intro_hook_default_has_between_clause():
    c = ex.build_ducking_ffmpeg_cmd("v.mp4", "n.mp3", "o.mp4", "16:9", 4.0)
    assert "between(t,0,4.00)" in c[c.index("-filter_complex") + 1]
    with pytest.raises(ValueError):
        ex.build_ducking_ffmpeg_cmd("v.mp4", "n.mp3", "o.mp4", "16:9", 4.0, narration_style="bogus")


def _narration_export(tmp_path, style, dur=4.0, text="Halo dunia"):
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir()
    calls, rates = [], []

    def fake_run(cmd, cwd=None):
        calls.append(cmd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")

    def fake_gen(text, gender, out_path, rate=None):
        rates.append(rate)
        Path(out_path).write_bytes(b"audio")
        return text

    with patch.object(ex, "check_tools"), patch.object(ex, "run", fake_run), \
            patch.object(ex, "TEMP_DIR", tdir), patch.object(ex, "EXPORT_DIR", edir), \
            patch.object(ex.tts_service, "generate_narration", fake_gen), \
            patch.object(ex, "measure_duration", return_value=dur):
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                       use_narration=True, narration_style=style, narration_text=text)
    return calls, rates


def test_export_full_recap_uses_rate_and_plain_volume(tmp_path):
    calls, rates = _narration_export(tmp_path, "full_recap", dur=25.0)
    assert rates == ["+10%"]
    fc = calls[-1][calls[-1].index("-filter_complex") + 1]
    assert "volume=0.2[orig]" in fc and "enable" not in fc


def test_export_intro_hook_default_style_no_rate_and_between(tmp_path):
    calls, rates = _narration_export(tmp_path, "intro_hook")
    assert rates == [None]
    assert "between(t,0,4.00)" in calls[-1][calls[-1].index("-filter_complex") + 1]


def test_export_invalid_style_rejected():
    with pytest.raises(ex.ExportError) as exc_info:
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                       use_narration=True, narration_style="bogus", narration_text="x")
    assert exc_info.value.status == 422


def test_export_request_model_style_default_and_invalid():
    import main
    from pydantic import ValidationError

    base = dict(video_url="https://youtu.be/dQw4w9WgXcQ", start_time="00:00:00", end_time="00:00:30",
                rank=1, aspect_ratio="9:16")
    assert main.ExportRequest(**base).narration_style == "intro_hook"
    assert main.ExportRequest(**base, narration_style="full_recap").narration_style == "full_recap"
    with pytest.raises(ValidationError):
        main.ExportRequest(**base, narration_style="bogus")


def test_tts_rate_passed_to_edge_tts(tmp_path):
    seen = {}

    class FakeCommunicate:
        def __init__(self, text, voice, rate="+0%"):
            seen["rate"] = rate

        async def save(self, path):
            Path(path).write_bytes(b"a")

    with patch.object(tts, "edge_tts") as fake_edge:
        fake_edge.Communicate.side_effect = FakeCommunicate
        tts.generate_narration("Halo", "male", str(tmp_path / "n.mp3"), rate=tts.RECAP_RATE)
    assert seen["rate"] == "+10%"


# ---------------- F1 category + top banner ----------------
from services import banner_service as bn  # noqa: E402


def test_f1_category_accepted_and_prompt_terms():
    import main

    assert main.AnalyzeRequest(video_url="https://youtu.be/dQw4w9WgXcQ",
                               category="F1 & MotoGP Breakdown").category == "F1 & MotoGP Breakdown"
    f1 = gs.build_system_instruction("F1 & MotoGP Breakdown")
    for term in ("box box", "penalty", "overtake", "strategi pit", "pit lane speed limit", "undercut",
                 "slipstream", "tyre degradation", "track limits", "[tidak jelas]", "30 sampai 60 detik"):
        assert term in f1, term
    assert "[tidak jelas]" not in gs.build_system_instruction("Auto-Detect")


def test_f1_prompt_sent_to_gemini_only_for_f1():
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = [_resp(_result())]
    with patch.object(gs, "genai") as fake_genai, patch.dict("os.environ", {"GEMINI_API_KEY": "k"}):
        fake_genai.Client.return_value = fake_client
        gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "F1 & MotoGP Breakdown")
    cfg = fake_client.models.generate_content.call_args.kwargs["config"]
    assert "[tidak jelas]" in cfg.system_instruction


def test_f1_clip_duration_still_30_60():
    with pytest.raises(AnalyzeError):
        validate_result(_result(dur=75))


def test_drawtext_filter_fields():
    wrapped = bn.wrap_hook("Kenapa strategi pit ini fatal bagi Verstappen", "9:16")
    assert wrapped.count("\n") <= 1
    f = bn.build_drawtext_filter("hook.txt", "9:16", wrapped)
    assert "textfile=hook.txt" in f
    assert r"fontfile='C\:/Windows/Fonts/arialbd.ttf'" in f and "\\Windows" not in f
    assert "fontcolor=white" in f and "borderw=4" in f and "bordercolor=black" in f
    assert "x=(w-text_w)/2" in f and "y=h*0.10" in f
    with pytest.raises(ValueError):
        bn.build_drawtext_filter("C:/x/hook.txt", "9:16", wrapped)


def test_filter_chain_order_crop_drawtext_subtitles():
    dt = bn.build_drawtext_filter("hook.txt", "9:16", "a\nb")
    vf = ex.build_video_filter("9:16", "subtitle.ass", dt)
    assert vf.index("crop=") < vf.index("drawtext=") < vf.index("subtitles=")


def _banner_export(tmp_path, **kw):
    kw.setdefault("use_watermark", False)
    calls, cwds, seen = [], [], {}
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir()

    def fake_run(cmd, cwd=None):
        calls.append(cmd)
        cwds.append(cwd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")
        else:
            hook = tdir / "hook.txt"
            seen["hook"] = hook.read_text(encoding="utf-8") if hook.exists() else None

    with patch.object(ex, "check_tools"), patch.object(bn, "check_font"), \
            patch.object(ex, "run", fake_run), patch.object(ex, "TEMP_DIR", tdir), \
            patch.object(ex, "EXPORT_DIR", edir):
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16", **kw)
    return calls, cwds, seen, tdir


def test_export_banner_uses_relative_textfile_and_cwd_and_cleans_up(tmp_path):
    calls, cwds, seen, tdir = _banner_export(
        tmp_path, show_top_hook=True, hook_text="Box box! Strategi pit fatal\x00 di lap 40")
    vf = calls[-1][calls[-1].index("-vf") + 1]
    assert "drawtext=textfile=hook.txt" in vf and vf.startswith("crop=ih*9/16:ih,drawtext")
    assert cwds[-1] == str(tdir)
    assert "\x00" not in seen["hook"] and "Box box!" in seen["hook"]
    assert not list(tdir.glob("*"))


def test_export_without_banner_unchanged(tmp_path):
    calls, cwds, _, _ = _banner_export(tmp_path)
    assert calls[-1][calls[-1].index("-vf") + 1] == "crop=ih*9/16:ih" and cwds[-1] is None


def test_export_banner_missing_font_returns_500():
    with patch.object(ex, "check_tools"), patch.object(bn, "FONT_PATH", "Z:/nope/missing.ttf"):
        with pytest.raises(ex.ExportError) as exc_info:
            ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                           show_top_hook=True, hook_text="Halo")
    assert exc_info.value.status == 500 and "Font" in exc_info.value.message


def test_export_banner_empty_hook_422():
    with pytest.raises(ex.ExportError) as exc_info:
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16",
                       show_top_hook=True, hook_text="  ")
    assert exc_info.value.status == 422


def test_export_request_banner_fields_default_off():
    import main

    base = dict(video_url="https://youtu.be/dQw4w9WgXcQ", start_time="00:00:00", end_time="00:00:30",
                rank=1, aspect_ratio="9:16")
    m = main.ExportRequest(**base)
    assert m.show_top_hook is False and m.hook_text == ""
    assert main.ExportRequest(**base, show_top_hook=True, hook_text="x").show_top_hook is True


# ---------------- smart AI watermark ----------------
from services import watermark_service as wm  # noqa: E402


@pytest.mark.parametrize("pos", wm.POSITIONS)
def test_analyze_watermark_position_enum_kept(pos):
    r = validate_result(_result(wm_pos=pos))
    assert all(c.recommended_watermark_position == pos for c in r.top_clips)


def test_analyze_invalid_watermark_position_replaced(caplog):
    with caplog.at_level("WARNING", logger="clipinmoy"):
        r = validate_result(_result(wm_pos="center"))
    assert all(c.recommended_watermark_position == "bottom_right" for c in r.top_clips)
    assert "recommended_watermark_position" in caplog.text


def test_analyze_prompt_mentions_watermark_positions():
    for term in ("top_left", "bottom_right", "watermark_reason", "saran"):
        assert term in gs.SYSTEM_INSTRUCTION


@pytest.mark.parametrize("pos,x,y", [
    ("top_left", "30", "40"),
    ("top_right", "w-tw-30", "40"),
    ("middle_left", "30", "(h-th)/2"),
    ("middle_right", "w-tw-30", "(h-th)/2"),
    ("bottom_left", "30", "h-th-240"),
    ("bottom_right", "w-tw-30", "h-th-240"),
])
def test_watermark_coordinates(pos, x, y):
    f = wm.build_drawtext_filter("watermark.txt", "9:16", pos)
    assert f.endswith(f":x={x}:y={y}")
    assert "textfile=watermark.txt" in f
    assert r"fontfile='C\:/Windows/Fonts/arialbd.ttf'" in f
    assert "fontcolor=white:alpha=0.65" in f and "shadowcolor=black:shadowx=2:shadowy=2" in f
    assert "fontsize=w/" in f
    with pytest.raises(ValueError):
        wm.build_drawtext_filter("C:/x/w.txt", "9:16", pos)


def test_watermark_top_remap_only_with_banner():
    assert wm.resolve_position("top_left", True)[0] == "middle_left"
    assert wm.resolve_position("top_right", True)[0] == "middle_right"
    assert "dipindah" in wm.resolve_position("top_right", True)[1]
    assert wm.resolve_position("top_right", False) == ("top_right", None)
    assert wm.resolve_position("bottom_left", True) == ("bottom_left", None)


def test_filter_order_crop_banner_watermark_subtitles():
    banner = bn.build_drawtext_filter("hook.txt", "9:16", "a\nb")
    mark = wm.build_drawtext_filter("watermark.txt", "9:16", "bottom_right")
    vf = ex.build_video_filter("9:16", "subtitle.ass", banner, mark)
    assert vf.index("crop=") < vf.index("textfile=hook.txt") < vf.index("textfile=watermark.txt") < vf.index("subtitles=")


def _wm_export(tmp_path, aspect="9:16", **kw):
    calls, cwds, seen = [], [], {}
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir(parents=True)

    def fake_run(cmd, cwd=None):
        calls.append(cmd)
        cwds.append(cwd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")
        else:
            f = tdir / "watermark.txt"
            seen["wm"] = f.read_text(encoding="utf-8") if f.exists() else None

    with patch.object(ex, "check_tools"), patch.object(bn, "check_font"), patch.object(wm, "check_font"), \
            patch.object(ex, "run", fake_run), patch.object(ex, "TEMP_DIR", tdir), patch.object(ex, "EXPORT_DIR", edir):
        r = ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, aspect, **kw)
    return r, calls, cwds, seen, tdir


def test_export_default_watermark_bottom_right_textfile_and_cleanup(tmp_path):
    r, calls, cwds, seen, tdir = _wm_export(tmp_path, watermark_text="@Moy\x00Clip")
    vf = calls[-1][calls[-1].index("-vf") + 1]
    assert vf.startswith("crop=ih*9/16:ih,drawtext=textfile=watermark.txt")
    assert "x=w-tw-30:y=h-th-240" in vf and "@Moy" not in vf  # text only via textfile
    assert seen["wm"] == "@Moy Clip" and cwds[-1] == str(tdir)
    assert r["applied_watermark_position"] == "bottom_right"
    assert not list(tdir.glob("*"))


def test_export_watermark_manual_position_and_top_remap_with_banner(tmp_path):
    r, calls, _, _, _ = _wm_export(tmp_path, watermark_position="top_right",
                                   show_top_hook=True, hook_text="Hook")
    vf = calls[-1][calls[-1].index("-vf") + 1]
    assert r["applied_watermark_position"] == "middle_right" and r["watermark_note"]
    assert vf.index("textfile=hook.txt") < vf.index("textfile=watermark.txt")
    assert "x=w-tw-30:y=(h-th)/2" in vf


def test_export_without_watermark_has_no_watermark_filter(tmp_path):
    r, calls, cwds, _, _ = _wm_export(tmp_path, use_watermark=False)
    assert calls[-1][calls[-1].index("-vf") + 1] == "crop=ih*9/16:ih" and cwds[-1] is None
    assert r["applied_watermark_position"] is None


def test_export_watermark_with_narration_and_subtitle_order(tmp_path):
    tdir, edir = tmp_path / "t", tmp_path / "e"
    tdir.mkdir()
    calls = []

    def fake_run(cmd, cwd=None):
        calls.append(cmd)
        if cmd[0] == "yt-dlp":
            name = Path(cmd[cmd.index("-o") + 1]).name.replace("%(ext)s", "mp4")
            (tdir / name).write_bytes(b"x")

    def fake_gen(text, gender, out_path, rate=None):
        Path(out_path).write_bytes(b"a")
        return text

    with patch.object(ex, "check_tools"), patch.object(wm, "check_font"), \
            patch.object(ex.subtitle_service, "check_libass"), patch.object(ex, "run", fake_run), \
            patch.object(ex, "TEMP_DIR", tdir), patch.object(ex, "EXPORT_DIR", edir), \
            patch.object(ex.tts_service, "generate_narration", fake_gen), \
            patch.object(ex, "measure_duration", return_value=4.0), \
            patch.object(sub, "transcribe_words", return_value=_words(6)):
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "16:9",
                       use_narration=True, narration_text="halo", use_subtitle=True)
    assert "-vf" not in calls[-1]
    vf = calls[-1][calls[-1].index("-filter_complex") + 1]
    assert vf.index("textfile=watermark.txt") < vf.index("subtitles=subtitle.ass")


@pytest.mark.parametrize("text", ["", "   ", "a" * 41])
def test_export_watermark_text_length_422(text):
    with pytest.raises(ex.ExportError) as exc_info:
        ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16", watermark_text=text)
    assert exc_info.value.status == 422


def test_export_watermark_text_40_ok_and_off_skips_validation(tmp_path):
    _wm_export(tmp_path / "a", watermark_text="a" * 40)
    _wm_export(tmp_path / "b", use_watermark=False, watermark_text="")


def test_export_watermark_missing_font_returns_500():
    with patch.object(ex, "check_tools"), patch.object(wm, "FONT_PATH", "Z:/nope/missing.ttf"):
        with pytest.raises(ex.ExportError) as exc_info:
            ex.export_clip("https://youtu.be/dQw4w9WgXcQ", "00:00:00", "00:00:30", 1, "9:16")
    assert exc_info.value.status == 500 and "Font" in exc_info.value.message


def test_export_request_watermark_defaults_and_invalid_position():
    import main
    from pydantic import ValidationError

    base = dict(video_url="https://youtu.be/dQw4w9WgXcQ", start_time="00:00:00", end_time="00:00:30",
                rank=1, aspect_ratio="9:16")
    m = main.ExportRequest(**base)
    assert m.use_watermark is True and m.watermark_text == "@ClipinMoy" and m.watermark_position == "bottom_right"
    with pytest.raises(ValidationError):
        main.ExportRequest(**base, watermark_position="center")


# ---------------- Highlight Sepakbola + football blur fit ----------------
from services import framing_service as fr  # noqa: E402


def test_football_category_accepted_and_prompt_rules():
    import main

    assert main.AnalyzeRequest(video_url="https://youtu.be/dQw4w9WgXcQ",
                               category="Highlight Sepakbola").category == "Highlight Sepakbola"
    p = gs.build_system_instruction("Highlight Sepakbola")
    for term in ("30 sampai 60 detik", "scoreboard", "top_left", "Jangan pernah mengarang",
                 "counter-attack", "clean sheet", "supersub", "VAR"):
        assert term in p, term
    assert "scoreboard" not in gs.build_system_instruction("Auto-Detect")
    assert "top_left, top_right, middle_left" in p  # watermark enum still listed


def test_football_prompt_sent_to_gemini():
    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = [_resp(_result())]
    with patch.object(gs, "genai") as fake_genai, patch.dict("os.environ", {"GEMINI_API_KEY": "k"}):
        fake_genai.Client.return_value = fake_client
        gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "Highlight Sepakbola")
    assert "scoreboard" in fake_client.models.generate_content.call_args.kwargs["config"].system_instruction


@pytest.mark.parametrize("aspect,size", [("9:16", "1080:1920"), ("4:5", "1080:1350"), ("1:1", "1080:1080")])
def test_blurred_fit_graph_canvas_and_parts(aspect, size):
    g = fr.build_blurred_fit_graph(aspect)
    assert f"scale={size}:force_original_aspect_ratio=increase,crop={size}" in g
    assert "boxblur=25:5" in g and "scale=1080:-2" in g and "split=2" in g
    assert "overlay=(W-w)/2:(H-h)/2" in g and g.endswith("[vbase]")


def test_framing_modes_and_16_9_fallback():
    assert fr.FRAMING_MODES == ("center_crop", "blurred_fit") and fr.DEFAULT_MODE == "center_crop"
    assert fr.effective_mode("16:9", "blurred_fit") == "center_crop"
    assert fr.effective_mode("4:5", "blurred_fit") == "blurred_fit"
    with pytest.raises(ValueError):
        fr.effective_mode("9:16", "zoom")
    with pytest.raises(ValueError):
        fr.build_blurred_fit_graph("16:9")


def test_center_crop_filters_unchanged():
    for aspect, crop in (("9:16", "crop=ih*9/16:ih"), ("4:5", "crop=ih*4/5:ih"), ("1:1", "crop=ih:ih")):
        c = ex.build_ffmpeg_cmd("i.mp4", "o.mp4", aspect)
        assert c[c.index("-vf") + 1] == crop
    assert "-vf" not in ex.build_ffmpeg_cmd("i.mp4", "o.mp4", "16:9")


def test_blurred_fit_cmd_filter_complex_only_and_post_filters_after_label():
    c = ex.build_blurred_fit_ffmpeg_cmd("in.mp4", "out.mp4", "9:16", "subtitle.ass", "drawtext=A", "drawtext=B")
    assert "-vf" not in c
    fc = c[c.index("-filter_complex") + 1]
    assert "boxblur=25:5" in fc and "crop=ih*9/16:ih" not in fc
    assert fc.endswith("[vbase]drawtext=A,drawtext=B,subtitles=subtitle.ass[vout]")
    assert fc.index("overlay") < fc.index("drawtext=A")
    assert c[c.index("-map") + 1] == "[vout]"


def test_blurred_fit_with_narration_single_graph_with_both_outputs():
    c = ex.build_ducking_ffmpeg_cmd("v.mp4", "n.mp3", "o.mp4", "4:5", 4.0, "subtitle.ass",
                                    drawtext="drawtext=A", watermark="drawtext=B", framing_mode="blurred_fit")
    assert "-vf" not in c and c.count("-filter_complex") == 1
    fc = c[c.index("-filter_complex") + 1]
    assert "[vout]" in fc and "[aout]" in fc and "scale=1080:1350" in fc and "split" in fc
    assert fc.index("overlay") < fc.index("drawtext=A") < fc.index("drawtext=B") < fc.index("subtitles=")
    assert [c[i + 1] for i, x in enumerate(c) if x == "-map"] == ["[vout]", "[aout]"]


def test_narration_center_crop_and_16_9_blurred_fit_fallback():
    c = ex.build_ducking_ffmpeg_cmd("v.mp4", "n.mp3", "o.mp4", "1:1", 4.0)
    fc = c[c.index("-filter_complex") + 1]
    assert "crop=ih:ih" in fc and "boxblur" not in fc
    c = ex.build_ducking_ffmpeg_cmd("v.mp4", "n.mp3", "o.mp4", "16:9", 4.0, framing_mode="blurred_fit")
    assert "boxblur" not in c[c.index("-filter_complex") + 1]


def test_banner_y_160_in_blurred_fit_only():
    assert ":y=160" in bn.build_drawtext_filter("hook.txt", "9:16", "a", "blurred_fit")
    assert "y=h*0.10" in bn.build_drawtext_filter("hook.txt", "9:16", "a")
    assert "y=h*0.10" in bn.build_drawtext_filter("hook.txt", "4:5", "a", "center_crop")


@pytest.mark.parametrize("aspect,rx,ry", [("9:16", 1080, 1920), ("4:5", 1080, 1350), ("1:1", 1080, 1080)])
def test_subtitle_blurred_fit_playres_and_margin(tmp_path, aspect, rx, ry):
    out = tmp_path / "s.ass"
    sub.generate_ass_subtitle(_words(6), aspect, "classic_white", str(out), "blurred_fit")
    txt = out.read_text(encoding="utf-8")
    assert f"PlayResX: {rx}" in txt and f"PlayResY: {ry}" in txt
    assert [ln for ln in txt.splitlines() if ln.startswith("Style:")][0].split(",")[21] == "240"


def test_subtitle_center_crop_4_5_and_1_1(tmp_path):
    out = tmp_path / "s.ass"
    sub.generate_ass_subtitle(_words(6), "4:5", "classic_white", str(out))
    assert "PlayResX: 864" in out.read_text(encoding="utf-8")
    sub.generate_ass_subtitle(_words(6), "1:1", "classic_white", str(out))
    assert "PlayResX: 1080" in out.read_text(encoding="utf-8")


def test_export_framing_mode_selects_graph(tmp_path):
    r, calls, _, _, _ = _wm_export(tmp_path / "a", framing_mode="blurred_fit")
    fc = calls[-1][calls[-1].index("-filter_complex") + 1]
    assert "-vf" not in calls[-1] and "boxblur=25:5" in fc and "textfile=watermark.txt" in fc
    r, calls, _, _, _ = _wm_export(tmp_path / "b")
    assert "-vf" in calls[-1] and "-filter_complex" not in calls[-1]
    r, calls, _, _, _ = _wm_export(tmp_path / "c", aspect="16:9", framing_mode="blurred_fit")
    assert "-filter_complex" not in calls[-1] and "boxblur" not in " ".join(calls[-1])
    r, calls, _, _, _ = _wm_export(tmp_path / "d", aspect="1:1", framing_mode="blurred_fit")
    assert "scale=1080:1080" in calls[-1][calls[-1].index("-filter_complex") + 1]


def test_export_request_framing_mode_default_and_football_field_removed():
    import main
    from pydantic import ValidationError

    base = dict(video_url="https://youtu.be/dQw4w9WgXcQ", start_time="00:00:00", end_time="00:00:30",
                rank=1, aspect_ratio="9:16")
    m = main.ExportRequest(**base)
    assert m.framing_mode == "center_crop" and not hasattr(m, "football_wide_fit")
    assert main.ExportRequest(**base, framing_mode="blurred_fit").framing_mode == "blurred_fit"
    for a in ("4:5", "1:1", "16:9"):
        assert main.ExportRequest(**{**base, "aspect_ratio": a}).aspect_ratio == a
    with pytest.raises(ValidationError):
        main.ExportRequest(**base, framing_mode="zoom")


# ---------------- trends + analyze retry reason ----------------
from fastapi.testclient import TestClient  # noqa: E402

import main as app_main  # noqa: E402
from services import trend_service as ts  # noqa: E402


RSS_XML = """<?xml version="1.0"?><rss xmlns:ht="x"><channel>
<item><title>kata satu</title><pubDate>{d}</pubDate><link>https://trends.google.com/a</link></item>
<item><title>kata dua</title><pubDate>{d}</pubDate><link>https://trends.google.com/b</link></item>
</channel></rss>"""


def _rss_resp(days_old=0, status=200):
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime
    d = format_datetime(datetime.now(timezone.utc) - timedelta(days=days_old))
    r = MagicMock()
    r.status_code = status
    r.text = RSS_XML.format(d=d)
    return r


def _trends_get(rss, params=None, gen=None):
    client = TestClient(app_main.app)
    with patch.dict("os.environ", {"GEMINI_API_KEY": "k"}),             patch.object(ts.httpx, "get", side_effect=rss if isinstance(rss, Exception) else None,
                         return_value=None if isinstance(rss, Exception) else rss),             patch.object(app_main.gemini_service, "genai") as fg:
        fg.Client.return_value = gen or MagicMock()
        return client.get("/api/trends", params=params or {}), fg.Client.return_value


def test_rss_parse_keywords_only():
    r, gen = _trends_get(_rss_resp())
    b = r.json()
    assert r.status_code == 200
    assert [k["keyword"] for k in b["keywords"]] == ["kata satu", "kata dua"]
    assert b["freshness_warning"] is None and b["trends_note"] is None
    assert set(b) == {"region", "keywords", "freshness_warning", "trends_note", "source_note"}
    assert b["source_note"] == ts.SOURCE_NOTE
    gen.models.generate_content.assert_not_called()


def test_rss_freshness_warning():
    r, _ = _trends_get(_rss_resp(days_old=3))
    assert r.json()["freshness_warning"] == "Data tren berumur lebih dari 2 hari. Periksa ulang sebelum memakai."
    assert len(r.json()["keywords"]) == 2


def test_rss_failure_path():
    r, gen = _trends_get(ts.httpx.ConnectError("boom"))
    b = r.json()
    assert r.status_code == 200
    assert b["keywords"] == [] and b["trends_note"] == "Google Trends RSS tidak tersedia saat ini"
    gen.models.generate_content.assert_not_called()


def test_rss_http_error_status():
    r, _ = _trends_get(_rss_resp(status=500))
    assert r.json()["keywords"] == [] and r.json()["trends_note"]


def test_no_youtube_api_key_in_repo_files():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    needle = "YOUTUBE" + "_API_KEY"
    skip = {".git", "node_modules", ".next", "__pycache__", ".venv"}
    allowed = {"PRD.md", "PROMPT_OPENCODE.md", "PROGRESS.md"}
    hits = []
    for f in root.rglob("*"):
        if f.is_dir() or skip & set(f.parts) or f.name in allowed or f.suffix in {".log", ".pyc"}:
            continue
        try:
            if needle in f.read_text(encoding="utf8"):
                hits.append(str(f))
        except (UnicodeDecodeError, OSError):
            pass
    assert hits == []


def test_analyze_retry_prompt_contains_reason_and_503_not_counted():
    fail503 = _FakeAPIError(503, "503 UNAVAILABLE.")
    out, client = _run_analyze([fail503, _resp(_result(dur=45 - 25)), fail503, _resp(_result())])
    assert isinstance(out, AnalysisResult)
    calls = client.models.generate_content.call_args_list
    assert len(calls) == 4
    first_text = calls[0].kwargs["contents"].parts[1].text
    assert "ditolak" not in first_text
    retry_text = calls[2].kwargs["contents"].parts[1].text
    assert "durasinya 20 detik; end_seconds - start_seconds harus 30 sampai 60" in retry_text


def test_analyze_422_after_attempts_with_reason():
    out, client = _run_analyze([_resp(_result(dur=20))] * 3)
    assert isinstance(out, AnalyzeError) and out.status == 422
    assert "durasinya 20 detik" in out.message
    assert client.models.generate_content.call_count == 3


def test_analyze_retry_sends_narration_duration_reason_to_gemini():
    with patch.object(gs, "check_narration_recap_durations", _real_check_narration_recap_durations), \
            patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", side_effect=[10.0, 20.0]):
        out, client = _run_analyze([_resp(_result(dur=30)), _resp(_result(dur=30))])
    assert isinstance(out, AnalysisResult)
    calls = client.models.generate_content.call_args_list
    assert len(calls) == 2
    retry_text = calls[1].kwargs["contents"].parts[1].text
    # 60 words -> 10 s => 6,0 wps; 18-30 s needs 108-180 words
    assert (
        "Klip #1 naskah recap 60 kata menghasilkan audio 10 detik (6,0 kata per detik). "
        "Untuk 18-30 detik tulis sekitar 108-180 kata."
    ) in retry_text


def test_analyze_narration_duration_exhausted_returns_422_with_exact_reason():
    with patch.object(gs, "check_narration_recap_durations", _real_check_narration_recap_durations), \
            patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=10.0):
        out, client = _run_analyze([_resp(_result(dur=30))] * 3)
    assert isinstance(out, AnalyzeError) and out.status == 422
    assert out.message == (
        "Klip #1 naskah recap 60 kata menghasilkan audio 10 detik (6,0 kata per detik). "
        "Untuk 18-30 detik tulis sekitar 108-180 kata."
    )
    assert client.models.generate_content.call_count == 3


# ---- Narration word target (2.7 wps calibration) ----

@pytest.mark.parametrize("seconds,expected", [(30, 65), (45, 97), (60, 130)])
def test_narration_target_words_formula(seconds, expected):
    assert gs.CALIBRATED_WORDS_PER_SECOND == 2.7
    assert gs.narration_target_words(seconds) == expected == round(0.80 * seconds * 2.7)


def test_first_attempt_prompt_contains_word_targets():
    fake_client = MagicMock()
    success = MagicMock()
    success.parsed = _result()
    fake_client.models.generate_content.return_value = success
    with patch.object(gs, "genai") as fake_genai, patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
        fake_genai.Client.return_value = fake_client
        gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "Auto-Detect")
    assert fake_client.models.generate_content.call_count == 1
    config = fake_client.models.generate_content.call_args.kwargs["config"]
    prompt = config.system_instruction
    for s, w in ((30, 65), (45, 97), (60, 130)):
        assert f"{s} detik = {w} kata" in prompt
    assert "2.7" in prompt


def test_analyze_prompt_contains_strict_duration_rule():
    fake_client = MagicMock()
    success = MagicMock()
    success.parsed = _result()
    fake_client.models.generate_content.return_value = success
    with patch.object(gs, "genai") as fake_genai, patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
        fake_genai.Client.return_value = fake_client
        gs.analyze_video("https://youtu.be/dQw4w9WgXcQ", "Auto-Detect")
    prompt = fake_client.models.generate_content.call_args.kwargs["config"].system_instruction
    assert "ATURAN DURASI KETAT" in prompt
    assert "30 sampai 60 detik" in prompt
    assert "Jangan pernah memilih klip yang lebih pendek" in prompt
    assert "Pilih setiap momen terlebih dahulu berdasarkan durasinya" in prompt


def test_calibrated_retry_reason_still_works():
    result = _result(dur=37)
    with patch.object(gs.tts_service, "generate_narration", return_value="x"), \
            patch.object(gs, "_ffprobe_duration_seconds", return_value=18.0):
        with pytest.raises(AnalyzeError) as exc_info:
            _real_check_narration_recap_durations(result)
    msg = exc_info.value.message
    assert exc_info.value.status == 422
    assert "kata menghasilkan audio 18 detik" in msg and "kata per detik" in msg and "tulis sekitar" in msg
