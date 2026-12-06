"use client";

import { useState } from "react";
import ClipCard from "@/components/ClipCard";
import Header from "@/components/Header";
import InputPanel from "@/components/InputPanel";
import TrendPanel from "@/components/TrendPanel";
import { analyze, AnalysisResult, AspectRatio, Category, DEFAULT_WATERMARK_TEXT, defaultFraming, FramingMode } from "@/lib/api";

export default function Home() {
  const [aspect, setAspect] = useState<AspectRatio>("9:16");
  const [framing, setFraming] = useState<FramingMode>("center_crop");
  const [watermarkText, setWatermarkText] = useState(DEFAULT_WATERMARK_TEXT);
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<{ url: string; category: Category; result: AnalysisResult } | null>(null);

  async function run(url: string, category: Category) {
    setLoading(true);
    setError(null);
    setData(null);
    try {
      setData({ url, category, result: await analyze(url, category) });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Analisis gagal");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto max-w-6xl px-4 pb-16">
      <Header />
      <InputPanel loading={loading} url={url} onUrl={setUrl} aspect={aspect} onAspect={setAspect}
        framing={framing}
        onFraming={setFraming}
        onCategoryChange={(c) => setFraming(defaultFraming(c))}
        watermarkText={watermarkText}
        onWatermarkText={setWatermarkText}
        onSubmit={run}
      />
      <TrendPanel />

      {error && (
        <div className="mt-6 rounded-lg border border-red-500/30 bg-red-500/10 p-4 text-red-300">{error}</div>
      )}

      {data && (
        <section className="mt-8">
          <h2 className="text-xl font-semibold">{data.result.video_title}</h2>
          <p className="mb-4 text-sm text-zinc-400">Kategori terdeteksi: {data.result.detected_category}</p>
          <div className="grid gap-5 lg:grid-cols-3">
            {data.result.top_clips.map((c) => (
              <ClipCard key={`${data.url}-${c.rank}`} clip={c} videoUrl={data.url} aspect={aspect}
                framing={framing}
                category={data.category}
                watermarkText={watermarkText}
              />
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
