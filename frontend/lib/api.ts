export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const CATEGORIES = [
  "Auto-Detect",
  "Podcast/Talkshow",
  "Live Streaming/Gaming",
  "Edukasi/Tutorial",
  "Stand-up Comedy",
  "Review Tech",
  "F1 & MotoGP Breakdown",
  "Highlight Sepakbola",
  "Musik/Lagu",
] as const;
export type Category = (typeof CATEGORIES)[number];
export const F1_CATEGORY: Category = "F1 & MotoGP Breakdown";
export const FOOTBALL_CATEGORY: Category = "Highlight Sepakbola";
export const MUSIC_CATEGORY: Category = "Musik/Lagu";
export const categoryLabel = (c: Category) =>
  c === F1_CATEGORY ? `🏎️ ${c}` : c === FOOTBALL_CATEGORY ? `⚽ ${c}` : c === MUSIC_CATEGORY ? `🎵 ${c}` : c;
export type AspectRatio = "9:16" | "4:5" | "1:1" | "16:9";
export type FramingMode = "center_crop" | "blurred_fit";
export const defaultFraming = (c: Category): FramingMode =>
  c === F1_CATEGORY || c === FOOTBALL_CATEGORY ? "blurred_fit" : "center_crop";

export type VoiceGender = "male" | "female";
export type NarrationStyle = "intro_hook" | "full_recap";
export type SubtitleStyle = "classic_white" | "tiktok_yellow";

export const WATERMARK_POSITIONS = [
  "top_left",
  "top_right",
  "middle_left",
  "middle_right",
  "bottom_left",
  "bottom_right",
] as const;
export type WatermarkPosition = (typeof WATERMARK_POSITIONS)[number];
export const WATERMARK_LABELS: Record<WatermarkPosition, string> = {
  top_left: "Kiri Atas",
  top_right: "Kanan Atas",
  middle_left: "Kiri Tengah",
  middle_right: "Kanan Tengah",
  bottom_left: "Kiri Bawah",
  bottom_right: "Kanan Bawah",
};
export const DEFAULT_WATERMARK_TEXT = "@ClipinMoy";
export const WATERMARK_MAX_CHARS = 40;

export interface Clip {
  rank: number;
  title_hook: string;
  start_time: string;
  end_time: string;
  start_seconds: number;
  end_seconds: number;
  viral_score: number;
  reasoning: string;
  caption: string;
  hashtags: string[];
  narration_intro: string;
  narration_recap: string;
  transcript_snippet: string;
  recommended_watermark_position: WatermarkPosition;
  watermark_reason: string;
}

export interface AnalysisResult {
  video_title: string;
  detected_category: string;
  top_clips: Clip[];
}

export interface ExportResult {
  status: "ok";
  output_path: string;
  filename: string;
  duration_seconds: number;
  applied_watermark_position?: WatermarkPosition | null;
  watermark_note?: string | null;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Backend tidak terhubung di localhost:8000");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(data?.message ?? `Permintaan gagal (HTTP ${res.status})`);
  }
  return data as T;
}

export interface TrendKeyword {
  keyword: string;
  published: string;
  link: string;
}

export interface TrendsResult {
  region: string;
  keywords: TrendKeyword[];
  freshness_warning: string | null;
  trends_note: string | null;
  source_note: string;
}

export async function fetchTrends(): Promise<TrendsResult> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/trends`);
  } catch {
    throw new Error("Backend tidak terhubung di localhost:8000");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.message ?? `Permintaan gagal (HTTP ${res.status})`);
  return data as TrendsResult;
}

export const analyze = (video_url: string, category: Category) =>
  post<AnalysisResult>("/api/analyze", { video_url, category });

export const exportClip = (p: {
  video_url: string;
  start_time: string;
  end_time: string;
  rank: number;
  aspect_ratio: AspectRatio;
  use_narration?: boolean;
  narration_style?: NarrationStyle;
  narration_text?: string;
  voice_gender?: VoiceGender;
  use_subtitle?: boolean;
  subtitle_style?: SubtitleStyle;
  show_top_hook?: boolean;
  hook_text?: string;
  use_watermark?: boolean;
  watermark_text?: string;
  watermark_position?: WatermarkPosition;
  framing_mode?: FramingMode;
}) => post<ExportResult>("/api/export-clip", p);
