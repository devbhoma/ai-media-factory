export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export function getWsBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_WS_URL;
  if (configured) return configured.replace(/\/+$/, "");
  const base = API_URL.replace(/\/+$/, "");
  if (base.startsWith("https://")) return `wss://${base.slice("https://".length)}`;
  if (base.startsWith("http://")) return `ws://${base.slice("http://".length)}`;
  if (typeof window !== "undefined") {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}${base.startsWith("/") ? base : `/${base}`}`;
  }
  return base;
}

export type Breakdown = {
  momentum?: number;
  audience_interest?: number;
  competition?: number;
  originality?: number;
  feasibility?: number;
  total?: number;
  decision?: string;
};

export type Topic = {
  id: string;
  title: string;
  angle: string;
  series: string;
  format_hint: string;
  status: string;
  is_manual: boolean;
  latest_score: number;
  decision: string | null;
  breakdown: Breakdown;
  source_urls: Array<{
    title: string;
    url: string;
    source_kind: string;
    channel_name?: string;
    views?: number | null;
    views_per_hour?: number | null;
  }>;
  first_seen_at: string | null;
  last_seen_at: string | null;
};

export type ScriptRecord = {
  id: string;
  topic_id: string;
  status: string;
  title: string;
  facts_acknowledged: boolean;
  payload: ScriptPayload;
  episode_id: string | null;
  episode_state: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type ScriptDraftRun = {
  id: string;
  topic_id: string;
  script_id: string | null;
  status: "queued" | "running" | "completed" | "failed";
  phase: string;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export type VideoType =
  | "auto"
  | "image_based"
  | "image_to_video"
  | "2d_animated"
  | "3d_animated"
  | "cartoon"
  | "motion_graphics"
  | "hybrid";

export type SubtitleStyle = {
  font: "sans" | "serif" | "rounded" | "devanagari";
  size: number;
  color: string;
  outline_color: string;
  bg_opacity: number;
  position: "top" | "middle" | "bottom";
};

export type TitleStyle = {
  position: "top" | "middle" | "bottom";
  animation: "none" | "fade" | "slide" | "pop";
  duration_s: number;
  color: string;
};

export type RenderConfig = {
  video_type: VideoType;
  aspect_ratio: "9:16" | "16:9" | "1:1";
  width: number;
  height: number;
  fps: number;
  quality_preset: "draft" | "standard" | "high";
  audio_mode: "narration_and_sfx" | "narration_only" | "sfx_and_music";
  show_subtitles?: boolean;
  show_title?: boolean;
  show_on_screen_text?: boolean;
  subtitle_style?: SubtitleStyle;
  title_style?: TitleStyle;
  caption_style: "top_hook_plus_kinetic" | "bottom_pill" | "none";
  duration_min_s: number;
  duration_max_s: number;
  max_budget_usd: number;
};

export type CharacterSpec = {
  id: string;
  name: string;
  role?: string;
  rig_type: string;
  color: string;
  skin_color?: string;
  outfit_color?: string;
  accent: string;
  hair_style?: string;
  hair_color?: string;
  accessory?: string;
  personality?: string;
  appearance_prompt?: string;
};

export type StageBackground = {
  id: string;
  theme: string;
  time_of_day?: "morning" | "day" | "sunset" | "night";
  weather?: "clear" | "clouds" | "rain" | "snow" | "windy" | "stars" | "bubbles" | "sparks";
  description?: string;
  prompt?: string;
  elements?: string[];
};

export type ActorBeat = {
  character_id: string;
  x: number;
  y: number;
  target_x?: number | null;
  target_y?: number | null;
  scale: number;
  facing: "left" | "right";
  pose: string;
  expression: string;
  talking: boolean;
  dialogue?: string;
  interact_with?: string | null;
};

export type StoryArc = {
  introduction: string;
  development: string;
  climax: string;
  conclusion: string;
};

export type ScriptPayload = {
  topic: string;
  audience: string;
  language?: "en" | "hi" | null;
  format: string;
  video_type?: VideoType;
  render_config?: RenderConfig | null;
  visual_style?: string;
  music_mood?: string;
  story_arc?: StoryArc | null;
  characters?: CharacterSpec[];
  stage_backgrounds?: StageBackground[];
  hook_banner?: string;
  hook: string;
  narration: string;
  title: string;
  description: string;
  tags: string[];
  fact_claims: string[];
  series: string;
  scenes: Array<{
    visual_prompt: string;
    narration: string;
    duration_seconds: number;
    on_screen_text: string;
    visual_role?: "image" | "graphic" | "punch_in";
    motion?: "zoom_in" | "zoom_out" | "pan_left" | "snap";
    engine?: "auto" | "image_ken_burns" | "image_to_video" | "2d_puppet" | "cartoon_2d" | "motion_graphic" | "3d_scene" | "ai_video";
    story_beat?: string | null;
    setting_description?: string;
    action_description?: string;
    camera_angle?: string;
    dialogue_speaker?: string | null;
    background_id?: string | null;
    transition_in?: string;
    actors?: ActorBeat[];
  }>;
  voice: { tone: string; speed: string; emotion: string };
  ending: string;
  cta: string;
  thumbnail_concept: string;
  generator?: string;
  duration_target_seconds: number;
  character?: string | null;
};

export type RenderProgress = {
  phase: "queued" | "preparing" | "narration" | "scenes" | "assembly" | "quality" | "ready";
  completed: number | null;
  total: number | null;
  activity: "illustrating" | "encoding" | "provider_wait" | null;
  updated_at: string;
  provider_retry_at: string | null;
};

export type SceneRenderRow = {
  scene_index: number;
  engine: string;
  status: string;
  cost_usd: number;
  qc_passed: boolean | null;
  qc_notes: string | null;
  attempts: number;
  updated_at: string | null;
};

export type Episode = {
  id: string;
  script_id: string;
  topic_id: string;
  state: string;
  format: string;
  video_type?: VideoType;
  render_config?: RenderConfig | Record<string, unknown>;
  title: string | null;
  duration_seconds: number | null;
  qc_report: { passed?: boolean; failures?: string[] } | null;
  error: string | null;
  youtube_video_id: string | null;
  published_at: string | null;
  render_started_at: string | null;
  render_progress: RenderProgress | null;
  render_retry_at: string | null;
  created_at: string | null;
  has_video: boolean;
  has_thumbnail: boolean;
  has_captions: boolean;
};

export type Snapshot = {
  id: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  item_count: number;
  topic_count: number;
  warnings: string[];
  error: string | null;
};

export type YouTubeCategory = {
  id: string;
  name: string;
};

export type PublishJob = {
  id: string;
  episode_id: string;
  title?: string | null;
  status: "pending" | "uploading" | "uploaded" | "failed" | string;
  privacy: "public" | "unlisted" | "private" | "scheduled" | string;
  scheduled_for: string | null;
  youtube_video_id: string | null;
  youtube_url: string | null;
  error: string | null;
  detail: string | null;
  progress?: number;
  stage?: string | null;
  created_at?: string | null;
};

export type PublishStatus = {
  episode_id: string;
  status: "idle" | "pending" | "uploading" | "uploaded" | "failed" | string;
  progress: number;
  stage: string | null;
  privacy: string | null;
  scheduled_for: string | null;
  youtube_video_id: string | null;
  youtube_url: string | null;
  error: string | null;
  detail: string | null;
};

export type PublishSettings = {
  episode_id: string;
  state: string;
  title: string;
  description: string;
  tags: string[];
  category_id: string;
  made_for_kids: boolean;
  has_thumbnail: boolean;
  has_video: boolean;
  duration_seconds: number | null;
  youtube_video_id: string | null;
  youtube_url: string | null;
  job: Omit<PublishJob, "episode_id"> | null;
  categories: YouTubeCategory[];
};

function detailMessage(body: unknown, fallback: string) {
  if (!body || typeof body !== "object" || !("detail" in body)) return fallback;
  const detail = (body as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String(item.msg) : String(item)))
      .join(" ");
  }
  return fallback;
}

export function authHeaders(): HeadersInit {
  const token = typeof window === "undefined" ? "" : sessionStorage.getItem("mf_token") || "";
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const extra = authHeaders();
  Object.entries(extra).forEach(([key, value]) => headers.set(key, value));
  const response = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (response.status === 401) {
    if (typeof window !== "undefined") {
      sessionStorage.removeItem("mf_token");
      if (window.location.pathname !== "/login") window.location.href = "/login";
    }
    throw new Error("Login required");
  }
  if (!response.ok) {
    let message = response.statusText;
    try {
      message = detailMessage(await response.json(), message);
    } catch {
      /* keep the status text */
    }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

export async function login(username: string, password: string) {
  const response = await fetch(`${API_URL}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(detailMessage(body, "Login failed"));
  sessionStorage.setItem("mf_token", body.token);
  return body as { username: string; token: string };
}

export async function createWsTicket() {
  return api<{ ticket: string; expires_in: number }>("/api/auth/ws-ticket", {
    method: "POST",
  });
}

export async function mediaBlob(episodeId: string, kind: string, signal?: AbortSignal) {
  const response = await fetch(`${API_URL}/api/episodes/${episodeId}/media/${kind}`, {
    headers: authHeaders(),
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw new Error("Media is not ready");
  return response.blob();
}
