"use client";

import { ChevronDown, ChevronUp, ExternalLink, Flame, Loader2 } from "lucide-react";
import { useState } from "react";
import { fetchTrends, TrendsResult } from "@/lib/api";

export default function TrendPanel() {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<TrendsResult | null>(null);

  async function load() {
    setBusy(true);
    setError(null);
    try {
      setData(await fetchTrends());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Gagal memuat tren");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-6 rounded-2xl border border-white/10 bg-white/5 p-5">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between text-left font-semibold"
      >
        <span className="flex items-center gap-2">
          <Flame className="h-5 w-5 text-violet-400" /> Ide Tren Hari Ini
        </span>
        {open ? <ChevronUp className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}
      </button>

      {open && (
        <div className="mt-4 space-y-4">
          <button
            type="button"
            onClick={load}
            disabled={busy}
            className="flex items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-2 font-semibold text-white transition hover:opacity-90 disabled:opacity-60"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Flame className="h-4 w-4" />}
            Muat Tren
          </button>

          {error && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-300">{error}</div>
          )}

          {data && (
            <>
              <p className="text-sm text-zinc-400">{data.source_note}</p>
              {data.freshness_warning && <p className="text-sm text-amber-400">{data.freshness_warning}</p>}
              {data.trends_note && <p className="text-sm text-amber-400">{data.trends_note}</p>}

              {data.keywords.length > 0 && (
                <ul className="grid gap-2 sm:grid-cols-2">
                  {data.keywords.map((k) => (
                    <li key={k.keyword} className="rounded-lg border border-white/10 bg-black/30 px-3 py-2 text-sm">
                      <span className="block font-medium">{k.keyword}</span>
                      <span className="block text-xs text-zinc-500">{k.published}</span>
                      <a
                        href={`https://www.youtube.com/results?search_query=${encodeURIComponent(k.keyword)}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-1 inline-flex items-center gap-1 text-xs text-emerald-400 hover:underline"
                      >
                        Cari di YouTube <ExternalLink className="h-3 w-3" />
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
