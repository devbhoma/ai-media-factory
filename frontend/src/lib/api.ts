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
  /** The show this row belongs to (null: not part of a show). */
  show?: { id: string; name: string } | null;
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
  category_id?: string | null;
  description?: string;
  keywords?: string[];
  template_id?: string | null;
  config?: ContentConfig;
  automation?: Partial<TopicAutomation>;
  last_story_at?: string | null;
  category_path?: string[];
  related_categories?: Array<{ id: string; path: string[] }>;
  template_name?: string | null;
  stats?: Partial<TopicStats>;
  performance?: ActualPerformance | null;
};

/* ------------------------------------------------------------------ content library */

export type Option = { id: string; label: string; video_type?: string; hint?: string };

export type ContentOptions = {
  production_styles: Option[];
  character_types: Option[];
  visual_styles: Option[];
  storytelling_styles: Option[];
  music_moods: Option[];
  formats: Option[];
  aspect_ratios: Option[];
  languages: Option[];
};

export type ContentConfig = {
  production_style?: string | null;
  character_types?: string[] | null;
  custom_characters?: string | null;
  visual_style?: string | null;
  storytelling_styles?: string[] | null;
  format?: "short" | "long" | null;
  duration_min_s?: number | null;
  duration_max_s?: number | null;
  aspect_ratio?: "9:16" | "16:9" | "1:1" | null;
  narration?: boolean | null;
  narration_style?: string | null;
  voice_style?: string | null;
  music?: string | null;
  sound_effects?: boolean | null;
  subtitles?: boolean | null;
  language?: "en" | "hi" | null;
  target_audience?: string | null;
  objectives?: string | null;
};

export type TopicAutomation = {
  enabled: boolean;
  stories_per_run: number;
  max_stories_per_day: number;
  frequency_days: number;
  require_approval: boolean;
  auto_script: boolean;
};

export type TopicStats = {
  stories_total: number;
  stories_draft: number;
  stories_approved: number;
  stories_rejected: number;
  scripts: number;
  published: number;
};

/** Measured results only. Predictions live on stories and are labelled separately. */
export type ActualPerformance = {
  videos: number;
  avg_views: number | null;
  avg_view_percentage: number | null;
  basis: "actual";
};

export type Category = {
  id: string;
  parent_id: string | null;
  name: string;
  slug: string;
  depth: number;
  sort_order: number;
  description: string;
  content_type: string;
  is_evergreen: boolean;
  status: "active" | "archived";
  automation_enabled: boolean;
  preferences: ContentConfig;
  source: string;
  path: string[];
  topic_count: number;
  performance: ActualPerformance | null;
};

export type TemplateEngine = "toon_on_plate" | "cinematic" | "motion_graphics" | "puppet_2d" | "cartoon_2d" | "scene_3d" | "block_world";

/** A template's style recipe (backend app/modules/templates/spec.py). Only the parts the UI reads are typed. */
export type TemplateSpec = {
  look?: { art_style?: string; avoid?: string; palettes?: string[]; lighting?: string[]; line?: string };
  characters?: { source?: string; grammar?: { description?: string; heads?: string[] }; expressions?: string[] };
  places?: { source?: string; style?: string; cutaway_allowed?: boolean };
  camera?: { avg_shot_s?: number; moves?: string[]; transitions?: string[] };
  motion?: { character?: string[]; effects?: string[] };
  text?: { captions?: "word_pop" | "karaoke" | "beat_pill" | "none"; caption_position?: "bottom" | "middle" | "top"; callouts?: string[] };
  audio?: { narration?: boolean; emotion?: string; music_moods?: string[]; sfx_density?: string };
  story?: { patterns?: string[]; hooks?: string[]; guidance?: string };
  formats?: { short?: { aspect?: string; seconds?: number[] }; long?: { aspect?: string; seconds?: number[] } };
  [key: string]: unknown;
};

export type ContentTemplate = {
  id: string;
  name: string;
  description: string;
  config: ContentConfig;
  status: "active" | "archived";
  topic_count: number;
  updated_at: string | null;
  /** "template": a full video template (engine + spec); "profile": an older preferences-only profile. */
  kind?: "template" | "profile";
  slug?: string | null;
  engine?: TemplateEngine | null;
  video_type?: string | null;
  spec?: TemplateSpec | null;
  version?: number;
  is_builtin?: boolean;
  parent_id?: string | null;
  tags?: string[];
  est_render_s?: number | null;
  is_default?: boolean;
  preview_url?: string | null;
  /** A copy has drawn its own preview; and it shows the current version (built-ins: always). */
  own_preview?: boolean;
  preview_current?: boolean;
  /** Published results of videos made with this template; null until one is published and measured. */
  performance?: TemplatePerformance | null;
};

export type TemplatePerformance = {
  videos: number;
  avg_views: number;
  views_total: number;
  avg_view_percentage?: number | null;
  /** Average views relative to the channel average (1.0 = same). */
  vs_channel?: number | null;
  /** Enough videos to trust the comparison. */
  trusted: boolean;
  updated_at?: string | null;
};

export type StoryCharacter = { name: string; kind?: string; description?: string; role?: string };

export type StoryStage =
  | "not_scripted"
  | "scripting"
  | "script_draft"
  | "script_approved"
  | "script_rejected"
  | "script_failed"
  | "rendering"
  | "qc_failed"
  | "ready"
  | "published";

export type Story = {
  /** The show this row belongs to (null: not part of a show). */
  show?: { id: string; name: string } | null;
  id: string;
  topic_id: string;
  topic_title: string | null;
  status: "draft" | "approved" | "rejected" | "archived";
  title: string;
  summary: string | null;
  concept: string | null;
  hook: string | null;
  characters: StoryCharacter[];
  setting: string | null;
  progression: string[];
  conflict: string | null;
  climax: string | null;
  ending: string | null;
  estimated_duration_s: number | null;
  target_audience: string | null;
  production_style: Record<string, unknown>;
  content_nature: string | null;
  config_overrides: ContentConfig;
  /** The story's own video template (null: the topic's, series' or channel default). */
  template_id?: string | null;
  originality_score: number;
  similar_to_id: string | null;
  predicted_engagement: number;
  priority_score: number;
  score_breakdown: Record<string, unknown> & {
    review?: { checks: Record<string, boolean>; failed: string[]; reviewer_score: number; score: number; note: string } | null;
    language_suggestion?: { language?: string; reason?: string };
  };
  quality_flags: string[];
  source: "ai" | "manual" | "legacy";
  prompt_version: string | null;
  gen_model: string | null;
  gen_cost_usd: number;
  approved_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  production: {
    stage: StoryStage;
    script_versions: number;
    script_id?: string | null;
    script_status?: string | null;
    episode_id?: string | null;
    episode_state?: string | null;
    youtube_video_id?: string | null;
    draft?: StoryDraftAttempt | null;
  };
  category_path?: string[];
  resolved_config?: ResolvedConfig;
};

/** The latest script-draft attempt for a story, so progress and failures show on the story itself. */
export type StoryDraftAttempt = {
  id: string;
  status: "queued" | "running" | "completed" | "failed";
  phase: string;
  error: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type StoryRun = {
  id: string;
  topic_id: string;
  status: "queued" | "running" | "completed" | "partial" | "failed";
  trigger: string;
  requested: number;
  created_count: number;
  skipped_duplicates: number;
  story_ids: string[];
  cost_usd: number;
  error: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type ConfigSource = { kind: "default" | "channel" | "category" | "template" | "topic" | "story" | "request"; name: string };

export type ResolvedConfig = {
  config: ContentConfig & { video_type?: string };
  sources: Record<string, ConfigSource>;
  layers: Array<{ kind: string; name: string; values: ContentConfig }>;
};

export type TopicHistoryRow = {
  script_id: string;
  story_id: string | null;
  story_title: string | null;
  title: string;
  version: number;
  script_status: string;
  video_type: string | null;
  episode_id: string | null;
  episode_state: string | null;
  youtube_video_id: string | null;
  published_at: string | null;
  created_at: string | null;
};

export type RollupMetrics = {
  videos?: number;
  views_total?: number;
  avg_views?: number;
  avg_view_percentage?: number | null;
  avg_view_duration_s?: number | null;
  watch_minutes_total?: number;
  likes_total?: number;
  comments_total?: number;
  shares_total?: number;
  subscribers_gained?: number;
  impressions_total?: number;
  avg_ctr?: number | null;
  revenue_total?: number;
  engagement_rate?: number | null;
  cost_total_usd?: number;
  cost_per_1k_views?: number | null;
};

export type Rollup = {
  dimension: string;
  dimension_label: string;
  key: string;
  label: string;
  videos: number;
  metrics: RollupMetrics;
  basis: "actual";
  updated_at: string | null;
};

export type Insight = {
  id: string;
  kind: string;
  dimension: string;
  key: string;
  label: string;
  summary: string;
  action: string;
  basis: "actual" | "exploration";
  confidence: "high" | "medium" | "low" | "none";
  evidence: {
    videos?: number;
    avg_views?: number | null;
    channel_avg_views?: number;
    ratio?: number;
    avg_view_percentage?: number | null;
    engagement_rate?: number | null;
    cost_per_1k_views?: number | null;
  };
};

export type InsightReport = {
  generated_at: string;
  baseline: { videos?: number; avg_views?: number; avg_view_percentage?: number | null; avg_ctr?: number | null; cost_per_1k_views?: number | null };
  insights: Insight[];
  calibration: {
    stories_with_actuals: number;
    high_prediction_count?: number;
    high_prediction_hit_rate?: number | null;
    note?: string;
  };
};

export type PublishPrivacy = "scheduled" | "public" | "unlisted" | "private";
export type FactCheckMode = "llm" | "review" | "off";

export type ChannelAutomation = {
  enabled: boolean;
  run_hour_ist: number;
  research_first: boolean;
  catalog_fallback: boolean;
  max_scripts_per_run: number;
  max_renders_per_run: number;
  auto_publish: boolean;
  publish_privacy: PublishPrivacy;
  publish_slots_ist: string[];
  fact_check: FactCheckMode;
  daily_story_cap: number;
  max_topics_per_run: number;
  max_pending_stories: number;
  explore_ratio: number;
  auto_accept_topics: boolean;
  auto_accept_min_score: number;
  auto_approve_min_score: number;
  auto_script: boolean;
  auto_produce: boolean;
  monthly_budget_usd: number;
};

export type AutomationSettingsView = {
  settings: ChannelAutomation;
  daily_script_cap: number;
  daily_render_cap: number;
  approval_required: boolean;
  month_spend_usd: number;
  stories_today: number;
  pending_stories: number;
};

export type PlanItem = {
  topic_id: string;
  title: string;
  category_path: string[];
  score: number;
  bucket: "proven" | "experimental" | "underperforming";
  evergreen: boolean;
  basis: "actual" | "prior";
  reasons: string[];
  stories_per_run: number;
  remaining_today: number;
  require_approval: boolean;
  auto_script: boolean;
  count?: number;
};

export type AutomationPlan = {
  selected: PlanItem[];
  candidates: PlanItem[];
  notes: string[];
  story_slots: number;
  budget_left_usd: number | null;
  pending_stories?: number;
};

export type AutomationRun = {
  id: string;
  trigger: "manual" | "scheduled";
  run_date: string | null;
  status: "queued" | "running" | "completed" | "failed";
  summary: {
    rollups?: number;
    topics_accepted?: Array<{ topic_id: string; title: string; score: number }>;
    decisions?: Array<PlanItem & { created: number; duplicates_skipped: number }>;
    skipped?: Array<{ topic_id: string; title: string; reason: string }>;
    notes?: string[];
    stories_created?: number;
    stories_approved?: string[];
    scripts_drafted?: string[];
    renders_started?: string[];
    cost_usd?: number;
    publishing?: string;
  };
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
};

export type ScriptRecord = {
  /** The show this row belongs to (null: not part of a show). */
  show?: { id: string; name: string } | null;
  id: string;
  topic_id: string;
  status: string;
  title: string;
  facts_acknowledged: boolean;
  payload: ScriptPayload;
  /** Problems a viewer would notice (unknown speaker, self-addressed line, car indoors…); recomputed on every read. */
  lint?: string[];
  episode_id: string | null;
  episode_state: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type ScriptDraftRun = {
  id: string;
  topic_id: string;
  story_id?: string | null;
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
  | "block_world"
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
    engine?: "auto" | "image_ken_burns" | "image_to_video" | "2d_puppet" | "cartoon_2d" | "motion_graphic" | "3d_scene" | "ai_video" | "block_world";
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
  /** The show this row belongs to (null: not part of a show). */
  show?: { id: string; name: string } | null;
  id: string;
  script_id: string;
  topic_id: string;
  state: string;
  format: string;
  video_type?: VideoType;
  render_config?: RenderConfig | Record<string, unknown>;
  title: string | null;
  duration_seconds: number | null;
  qc_report: {
    passed?: boolean;
    failures?: string[];
    warnings?: string[];
    picture_check_summary?: { checked: number; passed: number; average_score: number | null; repainted: number; skipped: number };
    picture_checks?: PictureCheck[];
  } | null;
  error: string | null;
  youtube_video_id: string | null;
  published_at: string | null;
  render_started_at: string | null;
  render_progress: RenderProgress | null;
  render_retry_at: string | null;
  created_at: string | null;
  has_video: boolean;
  video_cleared?: boolean;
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
  /** The show this row belongs to (null: not part of a show). */
  show?: { id: string; name: string } | null;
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
  made_for_kids_reason?: string;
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

/** True when a 401 body is the backend's session check (api/deps.py), not some other service's 401. */
function isSessionExpired(body: unknown) {
  return detailMessage(body, "") === "Login required";
}

/* ------------------------------------------------------------------ auth token */

const TOKEN_KEY = "mf_token";

/** The login token lives in localStorage so it survives new tabs and browser restarts. */
export function getToken(): string {
  if (typeof window === "undefined") return "";
  try {
    const stored = localStorage.getItem(TOKEN_KEY);
    if (stored) return stored;
    // One-time migration from the old per-tab storage.
    const legacy = sessionStorage.getItem(TOKEN_KEY);
    if (legacy) {
      localStorage.setItem(TOKEN_KEY, legacy);
      sessionStorage.removeItem(TOKEN_KEY);
      return legacy;
    }
  } catch {
    /* storage unavailable */
  }
  return "";
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  if (typeof window === "undefined") return;
  try {
    localStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable */
  }
}

export function authHeaders(): HeadersInit {
  const token = getToken();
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
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      /* no JSON body */
    }
    // Only the app's own session check ends the login. Other 401s (e.g. a provider rejecting
    // its own credentials) are shown as errors instead of signing the user out.
    if (response.status === 401 && isSessionExpired(body)) {
      if (typeof window !== "undefined") {
        clearToken();
        if (window.location.pathname !== "/login") window.location.href = "/login";
      }
      throw new Error("Login required");
    }
    throw new Error(body ? detailMessage(body, response.statusText) : response.statusText);
  }
  return response.json() as Promise<T>;
}

async function startSession(path: string, body: unknown, fallback: string) {
  const response = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(detailMessage(data, fallback));
  setToken(data.token);
  return data as { username: string; token: string };
}

export function login(identifier: string, password: string) {
  return startSession("/api/auth/login", { identifier, password }, "Login failed");
}

export function acceptInvitation(body: { token: string; full_name: string; phone: string; password: string }) {
  return startSession("/api/invitations/accept", body, "Could not create the account");
}

export async function readInvitation(token: string) {
  const response = await fetch(`${API_URL}/api/invitations/${encodeURIComponent(token)}`);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(detailMessage(data, "This invitation is no longer valid"));
  return data as { email: string };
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

/* ------------------------------------------------------------------ autopilot, inbox, ops */

export type FactVerdict = { claim: string; verdict: string; note?: string };

export type FactReview = {
  status: "verified" | "needs_review" | "not_needed" | "approved_by_operator" | string;
  claims: FactVerdict[];
};

export type SystemAlert = {
  id: string;
  kind: string;
  severity: "error" | "warning" | "info" | string;
  message: string;
  detail: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
  resolved_at?: string | null;
};

type InboxBase = {
  id: string;
  entity_id: string | null;
  severity: "error" | "warning" | "action" | "info";
  title: string;
  detail: string;
  created_at: string | null;
  link?: string;
};

export type InboxItem =
  | (InboxBase & {
      type: "review_video";
      meta: {
        episode: Episode;
        language?: string | null;
        hook?: string | null;
        fact_claims: string[];
        fact_review: FactReview | null;
        qc_warnings: string[];
        spoken_lines: string[];
      };
    })
  | (InboxBase & { type: "approve_script"; meta: { fact_claims: string[]; language?: string | null } })
  | (InboxBase & { type: "approve_story"; meta: { flags: string[]; priority: number; language?: string | null } })
  | (InboxBase & { type: "triage_topics"; meta: { topics: Array<{ id: string; title: string; score: number }> } })
  | (InboxBase & { type: "failed_render"; meta: { episode: Episode; script_id: string } })
  | (InboxBase & { type: "failed_upload"; meta: { privacy: string; scheduled_for: string | null } })
  | (InboxBase & { type: "failed_draft"; meta: { topic_id: string; story_id: string | null } })
  | (InboxBase & { type: "empty_slots"; meta: { show: { id: string; name: string }; rule: string; slots: string[] } })
  | (InboxBase & { type: "alert"; meta: SystemAlert });

export type InboxItemType = InboxItem["type"];

export type InboxCounts = {
  needs_me: number;
  review_video: number;
  failures: number;
  alerts: number;
  draft_stories: number;
  new_topics: number;
};

export type AutopilotSummary = {
  enabled: boolean;
  auto_publish: boolean;
  publish_privacy: PublishPrivacy;
  publish_slots_ist: string[];
  run_hour_ist: number;
  fact_check: FactCheckMode;
  next_slot: string | null;
};

export type UpcomingRelease = {
  episode_id: string;
  scheduled_for: string | null;
  status: string;
  privacy: string;
  title: string | null;
};

export type Inbox = {
  items: InboxItem[];
  counts: InboxCounts;
  autopilot: AutopilotSummary;
  upcoming: UpcomingRelease[];
  generated_at: string;
};

export type OpsStatus = {
  workers: {
    inline: boolean;
    ok: boolean;
    error?: string;
    queues: Record<string, { alive: boolean; age_s: number | null }>;
  };
  youtube_quota: { limit: number; used: number; remaining: number; uploads_left: number; resets_at: string };
  storage: Record<string, unknown>;
};

export type ScheduleEntry = {
  episode_id: string;
  title: string | null;
  when: string | null;
  scheduled: boolean;
  status: string;
  privacy: string;
  youtube_video_id: string | null;
};

export type ReadyVideo = {
  episode_id: string;
  title: string | null;
  state: string;
  duration_seconds: number | null;
  passed_checks: boolean;
  failures: string[];
  updated_at: string | null;
};

export type Schedule = {
  entries: ScheduleEntry[];
  free_slots: string[];
  slots_ist: string[];
  ready?: ReadyVideo[];
};

export type ReleaseOptions = {
  privacy?: PublishPrivacy;
  publish_at?: string;
  title?: string;
  description?: string;
  tags?: string[];
  /** Publish a video that failed the automatic checks; the reason is kept on the episode. */
  override_reason?: string;
};

export type BulkResult = { id: string; ok: boolean; scheduled_for?: string | null; error?: string };

export const getInbox = () => api<Inbox>("/api/inbox");
export const getOpsStatus = () => api<OpsStatus>("/api/ops/status");
export const getSchedule = (days = 30) => api<Schedule>(`/api/schedule?days=${days}`);
export const syncSchedule = () =>
  api<{ checked: number; changed: number }>("/api/schedule/sync", { method: "POST" });
export const getNextSlot = () => api<{ next_slot: string | null }>("/api/autopilot/next-slot");
export const getAutomationSettings = () => api<AutomationSettingsView>("/api/automation/settings");

export const releaseEpisode = (episodeId: string, options: ReleaseOptions = {}) =>
  api<PublishJob>(`/api/episodes/${episodeId}/release`, { method: "POST", body: JSON.stringify(options) });

export const releaseEpisodes = (ids: string[]) =>
  api<{ results: BulkResult[] }>("/api/episodes/release-bulk", { method: "POST", body: JSON.stringify({ ids }) });

export const discardEpisode = (episodeId: string) =>
  api<ScriptRecord>(`/api/episodes/${episodeId}/discard`, { method: "POST" });

export const sendEpisodeBack = (episodeId: string) =>
  api<ScriptRecord>(`/api/episodes/${episodeId}/send-back`, { method: "POST" });

export const resolveAlert = (alertId: string) => api<SystemAlert>(`/api/alerts/${alertId}/resolve`, { method: "POST" });

export const bulkTopics = (ids: string[], action: "accept" | "dismiss" | "restore") =>
  api<{ action: string; results: BulkResult[] }>("/api/topics/bulk", { method: "POST", body: JSON.stringify({ ids, action }) });

export const restoreTopic = (topicId: string) => api<Topic>(`/api/topics/${topicId}/restore`, { method: "POST" });

export const approveScript = (scriptId: string, options: { facts_acknowledged: boolean; render?: boolean }) =>
  api<ScriptRecord>(`/api/scripts/${scriptId}/approve`, { method: "POST", body: JSON.stringify(options) });

export const renderScript = (scriptId: string) => api<Episode>(`/api/scripts/${scriptId}/render`, { method: "POST" });

const REVIEW_CONCERN = "Reviewer concern:";

/** Approval can be held by the story reviewer's opinion (not by a banned word): show it and let the owner overrule it. */
export async function withReviewOverride<T>(call: (acceptReview: boolean) => Promise<T>): Promise<T> {
  try {
    return await call(false);
  } catch (error) {
    const message = error instanceof Error ? error.message : "";
    if (!message.startsWith(REVIEW_CONCERN) || typeof window === "undefined") throw error;
    if (!window.confirm(`${message.slice(REVIEW_CONCERN.length).trim()}\n\nApprove anyway?`)) throw new Error("Not approved.");
    return call(true);
  }
}

export const approveStory = (storyId: string, draft = false) =>
  withReviewOverride((accept) => {
    const query = [draft ? "draft=true" : "", accept ? "accept_review=true" : ""].filter(Boolean).join("&");
    return api<Story & { draft_run?: ScriptDraftRun }>(`/api/stories/${storyId}/approve${query ? `?${query}` : ""}`, { method: "POST" });
  });

export const startYoutubeOAuth = async () => {
  const row = await api<{ authorization_url: string }>("/api/youtube/oauth/start");
  window.location.href = row.authorization_url;
};

/** Any signed-in file (storyboard pictures, cast reference pictures) as a blob. */
export async function authedBlob(path: string, signal?: AbortSignal) {
  const response = await fetch(`${API_URL}${path}`, { headers: authHeaders(), cache: "no-store", signal });
  if (!response.ok) throw new Error("Picture is not ready");
  return response.blob();
}

export type PictureCheck = {
  scene_index: number;
  engine: string;
  score: number;
  passed: boolean;
  visible: string[];
  missing: string[];
  stray_text: boolean;
  franchise_lookalike: boolean;
  problems: string[];
  repaints?: number;
  skipped?: string;
};

export type ResolvedTemplate = { template: ContentTemplate | null; level: string | null; reason: string };

/** "+ New video": where one video is, from story ideas to review. */
export type NewVideoStatus = {
  topic: { id: string; title: string; template_id: string | null; series_id: string | null; pick_story: "me" | "best"; after_script: "review" | "render" };
  stage: "ideas" | "choose" | "writing" | "script" | "rendering" | "review" | "failed";
  message: string;
  stories: { id: string; title: string; summary: string; hook: string; status: string; score: number; review_note: string; blocking: string[]; flags: string[] }[];
  draft: { id: string; status: string; phase: string | null; error: string | null; story_id: string | null } | null;
  script_id: string | null;
  script_status: "draft" | "approved" | null;
  episode: { id: string; state: string } | null;
};

/** One line of the review checklist on the video page. */
export type ReviewCheck = { key: string; label: string; status: "pass" | "warn" | "fail"; detail: string; fix: string };
export type ReviewSummary = { verdict: "ready" | "check" | "fix"; checks: ReviewCheck[] };

export type DriveStatus = {
  connected: boolean;
  videos_on_disk: number;
  disk_mb: number;
  backed_up: number;
  keep_days: number;
  rejected_keep_days: number;
};

export const startDriveOAuth = async () => {
  const row = await api<{ authorization_url: string }>("/api/drive/oauth/start");
  window.location.href = row.authorization_url;
};

/** Facebook Page and Instagram account of the channel. */
export type MetaStatus = {
  configured: boolean;
  signed_in: boolean;
  page: { id: string; name: string } | null;
  instagram: { id: string; name: string | null } | null;
};

/** Shorts that go to Facebook and Instagram by themselves. */
export type MetaAuto = {
  on: boolean;
  /** Why it stopped by itself, or "". */
  stopped: string;
  old_hours: number[];
  new_waiting: number;
  old_waiting: number;
  no_file: number;
  posted: number;
};

export const startMetaOAuth = async () => {
  const row = await api<{ authorization_url: string }>("/api/meta/oauth/start");
  window.location.href = row.authorization_url;
};

/* ------------------------------------------------------------------ shows */

export type ShowSummary = {
  /** "other" sums up the videos that belong to no show. */
  id: string;
  name: string;
  premise: string;
  status: "active" | "paused" | "archived";
  rule: string;
  counts: { ideas: number; scripts: number; videos: number; published: number; scheduled: number; waiting: number };
  /** Newest episodes with a picture, for the card. */
  covers: string[];
  next_video: { at: string; title: string | null; episode_id: string | null } | null;
  next_empty: string | null;
};

export async function getShows(): Promise<ShowSummary[]> {
  return (await api<{ shows: ShowSummary[] }>("/api/shows")).shows;
}
