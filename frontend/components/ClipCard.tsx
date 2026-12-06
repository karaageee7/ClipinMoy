"use client";

import { Check, Clipboard, Download, Loader2 } from "lucide-react";
import { useState } from "react";
import { AspectRatio, Category, Clip, exportClip, F1_CATEGORY, ExportResult, FramingMode, NarrationStyle, SubtitleStyle, VoiceGender, WATERMARK_LABELS, WATERMARK_POSITIONS, WatermarkPosition } from "@/lib/api";
import { extractVideoId, hmsToSeconds } from "@/lib/time";

const NARRATION_MAX_CHARS: Record<NarrationStyle, number> = { intro_hook: 200, full_recap: 1000 };

function CopyButton({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        await navigator.clipboard.writeText(text);
        setDone(true);
        setTimeout(() => setDone(false), 1500);
      }}
      className="flex items-center gap-1.5 rounded-md bg-white/10 px-2.5 py-1 text-xs hover:bg-white/20"
    >
      {done ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Clipboard className="h-3.5 w-3.5" />}
      {done ? "Tersalin" : label}
    </button>
  );
}

export default function ClipCard({
  clip,
  videoUrl,
  aspect,
  framing,
  category,
  watermarkText,
}: {
  clip: Clip;
  videoUrl: string;
  aspect: AspectRatio;
  framing: FramingMode;
  category: Category;
  watermarkText: string;
}) {
  const isF1 = category === F1_CATEGORY;
  const blurredFit = framing === "blurred_fit" && aspect !== "16:9";
  const [showTopHook, setShowTopHook] = useState(isF1);
  const [useWatermark, setUseWatermark] = useState(true);
  const [watermarkPosition, setWatermarkPosition] = useState<WatermarkPosition>(clip.recommended_watermark_position);
  const [start, setStart] = useState(clip.start_time);
  const [end, setEnd] = useState(clip.end_time);
  const [rendering, setRendering] = useState(false);
  const [result, setResult] = useState<ExportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [useNarration, setUseNarration] = useState(false);
  const [narrationStyle, setNarrationStyle] = useState<NarrationStyle>("intro_hook");
  const [narrationTexts, setNarrationTexts] = useState<Record<NarrationStyle, string>>({
    intro_hook: clip.narration_intro,
    full_recap: clip.narration_recap,
  });
  const narrationText = narrationTexts[narrationStyle];
  const maxChars = NARRATION_MAX_CHARS[narrationStyle];
  const overLimit = narrationText.length > maxChars;
  const setNarrationText = (v: string) => setNarrationTexts((prev) => ({ ...prev, [narrationStyle]: v }));
  const [voiceGender, setVoiceGender] = useState<VoiceGender>("male");
  const [useSubtitle, setUseSubtitle] = useState(false);
  const [subtitleStyle, setSubtitleStyle] = useState<SubtitleStyle>("classic_white");

  const s = hmsToSeconds(start);
  const e = hmsToSeconds(end);
  let trimError: string | null = null;
  if (s === null || e === null) trimError = "Format waktu harus HH:MM:SS";
  else if (e <= s) trimError = "End harus lebih besar dari Start";
  else if (e - s < 5 || e - s > 180) trimError = "Durasi harus 5-180 detik";

  const watermarkBlocked = useWatermark && (watermarkText.trim().length === 0 || watermarkText.length > 40);
  const narrationBlocked = useNarration && (narrationText.trim().length === 0 || narrationText.length > NARRATION_MAX_CHARS[narrationStyle]);

  const videoId = extractVideoId(videoUrl);
  const embed =
    videoId && !trimError
      ? `https://www.youtube.com/embed/${videoId}?start=${s}&end=${e}`
      : videoId
        ? `https://www.youtube.com/embed/${videoId}?start=${clip.start_seconds}&end=${clip.end_seconds}`
        : null;
  const captionText = `${clip.caption}\n\n${clip.hashtags.join(" ")}`;

  async function doExport() {
    setRendering(true);
    setResult(null);
    setError(null);
    try {
      setResult(
        await exportClip({
          video_url: videoUrl,
          start_time: start,
          end_time: end,
          rank: clip.rank,
          aspect_ratio: aspect,
          use_narration: useNarration,
          ...(useNarration ? { narration_style: narrationStyle, narration_text: narrationText, voice_gender: voiceGender } : {}),
          use_subtitle: useSubtitle,
          ...(useSubtitle ? { subtitle_style: subtitleStyle } : {}),
          show_top_hook: showTopHook,
          ...(showTopHook ? { hook_text: clip.title_hook } : {}),
          use_watermark: useWatermark,
          ...(useWatermark ? { watermark_text: watermarkText, watermark_position: watermarkPosition } : {}),
          ...(aspect !== "16:9" ? { framing_mode: framing } : {}),
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Export gagal");
    } finally {
      setRendering(false);
    }
  }

  const inputCls =
    "w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 font-mono text-sm outline-none focus:border-violet-500";

  return (
    <article className="space-y-4 rounded-2xl border border-white/10 bg-white/5 p-5">
      <div className="flex items-center justify-between">
        <span
          className={`rounded-full px-3 py-1 text-sm font-semibold ${
            clip.rank === 1 ? "bg-emerald-500/20 text-emerald-300" : "bg-violet-500/20 text-violet-300"
          }`}
        >
          {clip.rank === 1 ? "#1 Top Pick" : `#${clip.rank}`}
        </span>
        <div className="text-right">
          <div className="text-4xl font-extrabold leading-none text-emerald-400">{clip.viral_score}</div>
          <div className="text-xs text-zinc-400">viral score</div>
        </div>
      </div>

      <div className="rounded-lg bg-black/40 p-3">
        <div className="mb-1 flex items-center justify-between">
          <span className="text-xs uppercase tracking-wide text-zinc-400">On-screen Hook</span>
          <CopyButton text={clip.title_hook} label="Copy Hook" />
        </div>
        <p className="text-lg font-semibold">{clip.title_hook}</p>
      </div>

      <p className="text-sm text-zinc-400">{clip.reasoning}</p>

      {clip.transcript_snippet && (
        <div className="rounded-lg bg-black/40 p-3">
          <span className="mb-1 block text-xs uppercase tracking-wide text-zinc-400">Transcript Snippet</span>
          <p className="text-sm">{clip.transcript_snippet}</p>
          {isF1 && <p className="mt-2 text-xs text-amber-400">Verifikasi kutipan team radio sebelum diunggah.</p>}
        </div>
      )}

      <div className="rounded-lg bg-black/40 p-3">
        <div className="mb-1 flex items-center justify-between">
          <span className="text-xs uppercase tracking-wide text-zinc-400">Caption &amp; Hashtags</span>
          <CopyButton text={captionText} label="Copy Caption & Hashtag" />
        </div>
        <p className="whitespace-pre-line text-sm">{captionText}</p>
      </div>

      {embed && (
        <div className="aspect-video overflow-hidden rounded-lg">
          <iframe
            key={embed}
            src={embed}
            title={`Preview klip ${clip.rank}`}
            className="h-full w-full"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; picture-in-picture"
            allowFullScreen
          />
        </div>
      )}

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="mb-1 block text-xs text-zinc-400">Start Time</label>
          <input value={start} onChange={(ev) => setStart(ev.target.value)} className={inputCls} placeholder="HH:MM:SS" />
        </div>
        <div>
          <label className="mb-1 block text-xs text-zinc-400">End Time</label>
          <input value={end} onChange={(ev) => setEnd(ev.target.value)} className={inputCls} placeholder="HH:MM:SS" />
        </div>
      </div>
      {trimError && <p className="text-sm text-red-400">{trimError}</p>}

      <div className="space-y-2 rounded-lg bg-black/40 p-3">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={useNarration}
            onChange={(ev) => setUseNarration(ev.target.checked)}
            className="h-4 w-4 rounded border-white/20 bg-black/40 accent-violet-600"
          />
          Tambahkan Suara Narasi AI
        </label>
        {useNarration && (
          <div className="space-y-2">
            <div className="space-y-1.5 text-sm">
              {(
                [
                  ["intro_hook", "Intro Hook (4-5 Detik Pembuka)", "cocok untuk Podcast, Interview, Stand-up"],
                  ["full_recap", "Full Recap (Storytelling Penuh)", "cocok untuk Gaming, Momen Visual, Kompilasi"],
                ] as [NarrationStyle, string, string][]
              ).map(([value, label, hint]) => (
                <label key={value} className="flex items-start gap-2">
                  <input
                    type="radio"
                    name={`narration-style-${clip.rank}`}
                    checked={narrationStyle === value}
                    onChange={() => setNarrationStyle(value)}
                    className="mt-1 h-4 w-4 accent-violet-600"
                  />
                  <span>
                    {label}
                    <span className="block text-xs text-zinc-500">{hint}</span>
                  </span>
                </label>
              ))}
            </div>
            <div>
              <textarea
                value={narrationText}
                onChange={(ev) => setNarrationText(ev.target.value)}
                maxLength={maxChars}
                rows={3}
                className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm outline-none focus:border-violet-500"
                placeholder="Teks narasi..."
              />
              <div className={`mt-1 text-right text-xs ${overLimit ? "text-red-400" : "text-zinc-500"}`}>
                {narrationText.length}/{maxChars}
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs text-zinc-400">Suara</label>
              <select
                value={voiceGender}
                onChange={(ev) => setVoiceGender(ev.target.value as VoiceGender)}
                className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm outline-none focus:border-violet-500"
              >
                <option value="male">Pria - Ardi</option>
                <option value="female">Wanita - Gadis</option>
              </select>
            </div>
            {narrationBlocked && <p className="text-sm text-red-400">Teks narasi tidak boleh kosong.</p>}
          </div>
        )}
      </div>

      <div className="space-y-2 rounded-lg bg-black/40 p-3">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={useSubtitle}
            onChange={(ev) => setUseSubtitle(ev.target.checked)}
            className="h-4 w-4 rounded border-white/20 bg-black/40 accent-violet-600"
          />
          Tambahkan Auto-Subtitle (Burn-in)
        </label>
        {useSubtitle && (
          <div className="space-y-1.5 text-sm">
            {(
              [
                ["classic_white", "Putih Klasik (Bold Outline)"],
                ["tiktok_yellow", "Kuning Viral (TikTok Style)"],
              ] as [SubtitleStyle, string][]
            ).map(([value, label]) => (
              <label key={value} className="flex items-center gap-2">
                <input
                  type="radio"
                  name={`subtitle-style-${clip.rank}`}
                  checked={subtitleStyle === value}
                  onChange={() => setSubtitleStyle(value)}
                  className="h-4 w-4 accent-violet-600"
                />
                {label}
              </label>
            ))}
          </div>
        )}
      </div>

      <div className="rounded-lg bg-black/40 p-3">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={showTopHook}
            onChange={(ev) => setShowTopHook(ev.target.checked)}
            className="h-4 w-4 rounded border-white/20 bg-black/40 accent-violet-600"
          />
          Tampilkan Judul Hook di Atas Video (Gaya F1/MotoGP Shorts)
        </label>
      </div>

      <div className="space-y-2 rounded-lg bg-black/40 p-3">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={useWatermark}
            onChange={(ev) => setUseWatermark(ev.target.checked)}
            className="h-4 w-4 rounded border-white/20 bg-black/40 accent-violet-600"
          />
          Gunakan Watermark
        </label>
        {useWatermark && (
          <div className="space-y-2">
            <span
              title={clip.watermark_reason}
              className="inline-block cursor-help rounded-full bg-indigo-500/20 px-2.5 py-1 text-xs text-indigo-300"
            >
              Posisi AI: {WATERMARK_LABELS[clip.recommended_watermark_position] ?? WATERMARK_LABELS.bottom_right}
            </span>
            <select
              value={watermarkPosition}
              onChange={(ev) => setWatermarkPosition(ev.target.value as WatermarkPosition)}
              className="w-full rounded-lg border border-white/10 bg-black/40 px-2 py-1.5 text-xs outline-none focus:border-violet-500"
            >
              {WATERMARK_POSITIONS.map((p) => (
                <option key={p} value={p}>
                  {WATERMARK_LABELS[p]}
                </option>
              ))}
            </select>
            {blurredFit && watermarkPosition.startsWith("middle_") && (
              <p className="text-xs text-amber-400">Posisi tengah dapat menutupi area video.</p>
            )}
            {watermarkBlocked && <p className="text-sm text-red-400">Teks watermark harus 1-40 karakter.</p>}
          </div>
        )}
      </div>

      <button
        type="button"
        disabled={!!trimError || narrationBlocked || watermarkBlocked || rendering}
        onClick={doExport}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {rendering ? <Loader2 className="h-5 w-5 animate-spin" /> : <Download className="h-5 w-5" />}
        {rendering ? "Rendering klip..." : `Export Clip (${aspect})`}
      </button>

      {result && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm">
          <p className="font-semibold text-emerald-300">Export berhasil ({result.duration_seconds} detik)</p>
          <p className="break-all text-zinc-300">{result.filename}</p>
          <p className="break-all font-mono text-xs text-zinc-400">{result.output_path}</p>
          {result.applied_watermark_position && (
            <p className="text-xs text-zinc-400">
              Posisi watermark: {WATERMARK_LABELS[result.applied_watermark_position]}
              {result.watermark_note ? ` — ${result.watermark_note}` : ""}
            </p>
          )}
        </div>
      )}
      {error && <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300">{error}</div>}
    </article>
  );
}
