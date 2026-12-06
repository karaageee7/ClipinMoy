"use client";

import { Loader2, Search } from "lucide-react";
import { useState } from "react";
import { AspectRatio, CATEGORIES, Category, categoryLabel, defaultFraming, FramingMode, WATERMARK_MAX_CHARS } from "@/lib/api";
import { extractVideoId } from "@/lib/time";

interface Props {
  loading: boolean;
  url: string;
  onUrl: (u: string) => void;
  aspect: AspectRatio;
  onAspect: (a: AspectRatio) => void;
  framing: FramingMode;
  onFraming: (f: FramingMode) => void;
  onCategoryChange: (c: Category) => void;
  watermarkText: string;
  onWatermarkText: (t: string) => void;
  onSubmit: (url: string, category: Category) => void;
}

export default function InputPanel({ loading, url, onUrl, aspect, onAspect, framing, onFraming, onCategoryChange, watermarkText, onWatermarkText, onSubmit }: Props) {
  const [category, setCategory] = useState<Category>("Auto-Detect");
  const [touched, setTouched] = useState(false);
  const valid = extractVideoId(url) !== null;

  return (
    <form
      className="space-y-4 rounded-2xl border border-white/10 bg-white/5 p-5"
      onSubmit={(e) => {
        e.preventDefault();
        setTouched(true);
        if (valid && !loading) onSubmit(url.trim(), category);
      }}
    >
      <div>
        <label htmlFor="video-url" className="mb-1 block text-sm text-zinc-300">URL YouTube</label>
        <input
          id="video-url"
          value={url}
          onChange={(e) => onUrl(e.target.value)}
          onBlur={() => setTouched(true)}
          placeholder="https://www.youtube.com/watch?v=..."
          className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 outline-none focus:border-violet-500"
        />
        {touched && !valid && (
          <p className="mt-1 text-sm text-red-400">Masukkan URL YouTube yang valid (watch, youtu.be, atau shorts).</p>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-sm text-zinc-300">Kategori</label>
          <select
            value={category}
            onChange={(e) => {
              const c = e.target.value as Category;
              setCategory(c);
              onCategoryChange(c);
            }}
            className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 outline-none focus:border-violet-500"
          >
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-sm text-zinc-300">Aspect Ratio</label>
          <div className="grid grid-cols-2 gap-2">
            {(
              [
                ["9:16", "9:16 Vertical"],
                ["4:5", "4:5 Portrait"],
                ["1:1", "1:1 Square"],
                ["16:9", "16:9 Horizontal"],
              ] as const
            ).map(([v, label]) => (
              <button
                type="button"
                key={v}
                onClick={() => onAspect(v)}
                className={`rounded-lg border px-3 py-2 text-sm transition ${
                  aspect === v
                    ? "border-violet-500 bg-violet-600/30 text-white"
                    : "border-white/10 bg-black/40 text-zinc-400 hover:border-white/30"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {aspect !== "16:9" && (
        <div>
          <label className="mb-1 block text-sm text-zinc-300">Framing</label>
          <div className="grid gap-2 sm:grid-cols-2">
            {(
              [
                ["center_crop", "Fokus Tengah (Center Crop)", "Cocok untuk wajah pembicara / Podcast"],
                ["blurred_fit", "Layar Utuh + Blur (Blurred Background Fit)", "Cocok untuk Sepakbola, F1, & MotoGP"],
              ] as [FramingMode, string, string][]
            ).map(([v, label, hint]) => (
              <button
                type="button"
                key={v}
                onClick={() => onFraming(v)}
                className={`rounded-lg border px-3 py-2 text-left text-sm transition ${
                  framing === v
                    ? "border-emerald-500 bg-emerald-600/20 text-white"
                    : "border-white/10 bg-black/40 text-zinc-400 hover:border-white/30"
                }`}
              >
                {label}
                <span className="block text-xs text-zinc-500">{hint}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      <div>
        <label className="mb-1 block text-sm text-zinc-300">Teks Watermark</label>
        <input
          value={watermarkText}
          onChange={(e) => onWatermarkText(e.target.value)}
          maxLength={WATERMARK_MAX_CHARS}
          className="w-full rounded-lg border border-white/10 bg-black/40 px-3 py-2 outline-none focus:border-violet-500"
        />
        <p className="mt-1 text-right text-xs text-zinc-500">
          {watermarkText.length}/{WATERMARK_MAX_CHARS} (berlaku untuk semua klip)
        </p>
      </div>

      <button
        type="submit"
        disabled={loading}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-3 font-semibold text-white transition hover:opacity-90 disabled:opacity-60"
      >
        {loading ? <Loader2 className="h-5 w-5 animate-spin" /> : <Search className="h-5 w-5" />}
        {loading ? "Gemini sedang menganalisis video... (bisa beberapa menit)" : "Cari Top 3 Klip Potensial"}
      </button>
    </form>
  );
}
