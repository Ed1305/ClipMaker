export type Stage = "queued" | "import" | "transcribe" | "curate" | "refine" | "render" | "complete" | "failed" | "cancelled";

export interface Project {
  id: string; title: string; source_path: string; duration_ms: number; width: number; height: number; fps: number;
  has_audio: number; language: string; stage: Stage; progress: number; stage_detail: string; error: string | null;
  model: string; prompt: string; recipe_id: string | null; brand_kit_id: string | null; curation: Curation;
  render: RenderOpts; thumb_path: string | null; clip_count: number; source_exists: boolean; created_at: number;
}
export interface Curation { model?: string; genre?: string; clip_length?: string; prompt?: string; range?: [number, number] | null; topic_keywords?: string[]; max_clips?: number }
export interface Toggles { captions: boolean; hook: boolean; filler_removal: boolean; silence_removal: boolean; reframe: boolean; music: boolean }
export interface RenderOpts { aspect?: string; layout?: string; toggles?: Partial<Toggles> }

export interface Clip {
  id: string; project_id: string; rank: number; title: string; description: string; hashtags: string[]; hook_text: string;
  ranges: [number, number][]; duration_ms: number; score: number; score_hook: number; score_flow: number; score_value: number;
  score_trend: number; score_relevance: number; reason: string; reaction: "none" | "liked" | "disliked";
  edit: ClipEdit; preview_path: string | null; thumb_path: string | null; preview_status: string; layout: string; updated_at: number;
}
export interface ClipEdit { layout?: string; aspect?: string; hook_text?: string; caption?: Partial<CaptionStyle>; toggles?: Partial<Toggles>; crop?: { cx: number; cy: number } | null }

export interface Job { id: string; kind: string; ref_id: string; status: string; progress: number; detail: string; error: string | null; result: any }

export interface CaptionStyle {
  enabled: boolean; font: string; size: number; color: string; highlight: string; outline_color: string; outline: number;
  shadow: number; uppercase: boolean; position: number; words_per_line: number; highlight_mode: string;
}
export interface Kit {
  caption: CaptionStyle;
  hook: { enabled: boolean; font: string; size: number; text_color: string; bg: string; seconds: number };
  layout: string;
  logo: { path: string; position: string; scale: number; opacity: number };
  intro_path: string; outro_path: string;
  music: { path: string; volume: number };
}
export interface BrandKit { id: string; name: string; is_default: number; kit: Kit }
export interface Recipe { id: string; name: string; is_builtin: number; is_default: number; recipe: { clipping: Curation; toggles: Toggles; aspect: string } }
export interface Collection { id: string; name: string; n: number }
export interface Account { id: string; platform: "youtube" | "tiktok" | "instagram" | "facebook"; ext_id: string; name: string; avatar: string; status: string }
export interface Post {
  id: string; clip_id: string; account_id: string; title: string; description: string; privacy: string; publish_at: number;
  status: string; ext_url: string | null; error: string | null; platform: string; account_name: string; clip_title: string; thumb_path: string | null;
}
export interface Settings { [k: string]: any }
export interface SystemInfo { ffmpeg: string; encoders: Record<string, boolean>; uhd_encoder: string; data_dir: string; cpu_count: number }
export interface Probe { path: string; size_bytes: number; duration_ms: number; width: number; height: number; fps: number; vcodec: string; has_audio: boolean; is_uhd: boolean; warnings: string[] }

export interface ObsSession {
  id: string; path: string | null; files: number; started_at: number; elapsed_ms: number | null;
  marks: { kind: "start" | "end"; t_ms: number }[]; transcribed_ms: number; words: number;
  live: "waiting" | "running" | "off" | "unreadable" | "split"; state: "recording" | "finishing" | "processing" | "saving" | "done" | "failed";
  message: string; project_id: string | null; export_dir: string | null; posts: number; translating: boolean;
}
export interface ObsStatus { enabled: boolean; state: "off" | "connecting" | "connected" | "error"; error: string; obs_version: string; recording: boolean; streaming: boolean; auto_recording: boolean; session: ObsSession | null; history: ObsSession[] }
