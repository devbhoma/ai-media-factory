"use client";

import Link from "next/link";
import { Storyboard } from "@/components/storyboard";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import { episodeStateLabel, scriptStatusLabel } from "@/lib/labels";
import {
  ActorBeat,
  api,
  CharacterSpec,
  Episode,
  RenderConfig,
  ScriptPayload,
  approveScript,
  ScriptRecord,
  StageBackground,
  SubtitleStyle,
  TitleStyle,
} from "@/lib/api";

const DEFAULT_SUBTITLE_STYLE: SubtitleStyle = {
  font: "sans",
  size: 44,
  color: "#FFFFFF",
  outline_color: "#111318",
  bg_opacity: 0.72,
  position: "bottom",
};

const DEFAULT_TITLE_STYLE: TitleStyle = {
  position: "top",
  animation: "fade",
  duration_s: 3.0,
  color: "#FFFFFF",
};

const DEFAULT_CONFIG: RenderConfig = {
  video_type: "2d_animated",
  aspect_ratio: "9:16",
  width: 1080,
  height: 1920,
  fps: 30,
  quality_preset: "standard",
  audio_mode: "narration_and_sfx",
  show_subtitles: false,
  show_title: false,
  show_on_screen_text: false,
  subtitle_style: DEFAULT_SUBTITLE_STYLE,
  title_style: DEFAULT_TITLE_STYLE,
  caption_style: "none",
  duration_min_s: 20,
  duration_max_s: 60,
  max_budget_usd: 0.25,
};

const ENV_THEMES = [
  "modern_room",
  "forest",
  "forest_clinic",
  "clinic",
  "hospital",
  "park",
  "garden",
  "river",
  "beach",
  "kitchen",
  "library",
  "market",
  "city_street",
  "classroom",
  "office",
  "space_station",
  "underwater",
  "mountain_valley",
  "desert",
  "village",
  "laboratory",
  "cafe",
  "stage",
  "sky_field",
];

const RIG_TYPES = [
  "human", "child", "elder", "doctor", "scientist", "detective", "gamer", "stylized_hero",
  "bear", "rabbit", "bird", "owl", "lion", "tiger", "elephant", "fox", "deer", "frog",
  "monkey", "cat", "dog", "robot", "alien",
];
const POSES = [
  "idle", "walk", "run", "hop", "sit", "wave", "point", "talk", "think", "work",
  "examine", "write", "hand_over", "kneel", "reach", "fly", "jump", "celebrate",
  "throw", "climb", "carry", "hug", "fall", "lie_down",
];
const EXPRESSIONS = ["neutral", "happy", "laughing", "excited", "shocked", "confused", "determined", "proud", "skeptical", "angry", "sad"];

export default function ScriptEditorPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [script, setScript] = useState<ScriptRecord | null>(null);
  const [payload, setPayload] = useState<ScriptPayload | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [startingRender, setStartingRender] = useState(false);
  const [approving, setApproving] = useState(false);
  const [savedJson, setSavedJson] = useState("");
  const [confirm, confirmDialog] = useConfirm();
  const dirty = Boolean(payload && script?.status === "draft" && savedJson && JSON.stringify(payload) !== savedJson);

  async function load() {
    const row = await api<ScriptRecord>(`/api/scripts/${params.id}`);
    setScript(row);
    setPayload(row.payload);
    setSavedJson(JSON.stringify(row.payload));
    setAcknowledged(row.facts_acknowledged);
  }

  // Warn before leaving with unsaved edits: browser reload/close and in-app links.
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const anchor = (event.target as HTMLElement | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!anchor || anchor.target === "_blank") return;
      const url = new URL(anchor.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return;
      if (!window.confirm("You have unsaved script edits. Leave without saving?")) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty]);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [params.id]);

  function update<K extends keyof ScriptPayload>(key: K, value: ScriptPayload[K]) {
    setPayload((current) => (current ? { ...current, [key]: value } : current));
  }

  function updateConfig(changes: Partial<RenderConfig>) {
    setPayload((current) => {
      if (!current) return current;
      const merged: RenderConfig = {
        ...DEFAULT_CONFIG,
        ...(current.render_config || {}),
        ...changes,
        subtitle_style: { ...DEFAULT_SUBTITLE_STYLE, ...(current.render_config?.subtitle_style || {}), ...(changes.subtitle_style || {}) },
        title_style: { ...DEFAULT_TITLE_STYLE, ...(current.render_config?.title_style || {}), ...(changes.title_style || {}) },
      };
      if (changes.aspect_ratio === "9:16") {
        merged.width = 1080;
        merged.height = 1920;
      } else if (changes.aspect_ratio === "16:9") {
        merged.width = 1920;
        merged.height = 1080;
      } else if (changes.aspect_ratio === "1:1") {
        merged.width = 1080;
        merged.height = 1080;
      }
      return {
        ...current,
        video_type: changes.video_type ?? current.video_type,
        render_config: merged,
      };
    });
  }

  function updateCharacter(idx: number, changes: Partial<CharacterSpec>) {
    setPayload((current) => {
      if (!current) return current;
      const chars = [...(current.characters || [])];
      chars[idx] = { ...chars[idx], ...changes };
      return { ...current, characters: chars };
    });
  }

  function addCharacter() {
    setPayload((current) => {
      if (!current) return current;
      const chars = [...(current.characters || [])];
      const num = chars.length + 1;
      chars.push({
        id: `char_${num}`,
        name: `Character ${num}`,
        role: "supporting",
        rig_type: "human",
        color: "#0F766E",
        outfit_color: "#0F766E",
        accent: "#F59E0B",
        hair_style: "short",
        accessory: "none",
      });
      return { ...current, characters: chars };
    });
  }

  function updateBackground(idx: number, changes: Partial<StageBackground>) {
    setPayload((current) => {
      if (!current) return current;
      const bgs = [...(current.stage_backgrounds || [])];
      bgs[idx] = { ...bgs[idx], ...changes };
      return { ...current, stage_backgrounds: bgs };
    });
  }

  function updateScene(index: number, changes: Partial<ScriptPayload["scenes"][number]>) {
    setPayload((current) => {
      if (!current) return current;
      const scenes = current.scenes.map((scene, position) => (position === index ? { ...scene, ...changes } : scene));
      return {
        ...current,
        scenes,
        hook: scenes[0].narration.trim(),
        narration: scenes.map((scene) => scene.narration.trim()).join(" "),
        ending: scenes[scenes.length - 1].narration.trim(),
      };
    });
  }

  function updateActor(sceneIndex: number, actorIndex: number, changes: Partial<ActorBeat>) {
    setPayload((current) => {
      if (!current) return current;
      const scenes = current.scenes.map((scene, sIdx) => {
        if (sIdx !== sceneIndex) return scene;
        const actors = (scene.actors || []).map((actor, aIdx) => (aIdx === actorIndex ? { ...actor, ...changes } : actor));
        return { ...scene, actors };
      });
      return { ...current, scenes };
    });
  }

  function addScene() {
    setPayload((current) => {
      if (!current || current.scenes.length >= 12) return current;
      const scenes = [
        ...current.scenes,
        {
          visual_prompt: "Original animated story continuation scene.",
          narration: "Add the next story beat or character dialogue here.",
          duration_seconds: 3.5,
          on_screen_text: "",
          visual_role: "image" as const,
          motion: "zoom_in" as const,
          engine: "auto" as const,
          camera_angle: "medium",
          transition_in: "fade",
          actors: current.characters?.length
            ? [
                {
                  character_id: current.characters[0].id,
                  x: 0.36,
                  target_x: 0.50,
                  y: 0.72,
                  scale: 1.0,
                  facing: "right" as const,
                  pose: "walk",
                  expression: "excited",
                  talking: true,
                },
              ]
            : [],
        },
      ];
      return { ...current, scenes };
    });
  }

  function removeScene(index: number) {
    setPayload((current) => {
      if (!current || current.scenes.length <= 4) return current;
      const scenes = current.scenes.filter((_, idx) => idx !== index);
      return {
        ...current,
        scenes,
        hook: scenes[0].narration.trim(),
        narration: scenes.map((scene) => scene.narration.trim()).join(" "),
        ending: scenes[scenes.length - 1].narration.trim(),
      };
    });
  }

  async function save() {
    if (!payload) return false;
    setError("");
    setMessage("");
    try {
      const row = await api<ScriptRecord>(`/api/scripts/${params.id}`, {
        method: "PATCH",
        body: JSON.stringify({ payload }),
      });
      setScript(row);
      setPayload(row.payload);
      setSavedJson(JSON.stringify(row.payload));
      setMessage("Story, cast, environments & render settings saved.");
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
      return false;
    }
  }

  async function approve(render = false) {
    if (!script || approving) return;
    setError("");
    setMessage("");
    if (payload?.fact_claims.length && !acknowledged) {
      setError("Tick “I checked these factual claims” before approving.");
      return;
    }
    setApproving(true);
    try {
      if (script.status === "draft") {
        const saved = await save();
        if (!saved) return;
      }
      const row = await approveScript(params.id, { facts_acknowledged: acknowledged, render });
      setScript(row);
      setSavedJson(JSON.stringify(row.payload));
      if (render && row.episode_id) {
        router.push(`/production/${row.episode_id}`);
        return;
      }
      setMessage(render || row.episode_state === "rendering" ? "Script approved. Rendering started." : "Script approved! Ready to render.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    } finally {
      setApproving(false);
    }
  }

  async function renderNow() {
    if (!script || startingRender) return;
    setStartingRender(true);
    setError("");
    try {
      const ep = await api<Episode>(`/api/scripts/${script.id}/render`, { method: "POST" });
      router.push(`/production/${ep.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start render");
      setStartingRender(false);
    }
  }

  async function reject() {
    const ok = await confirm({
      title: "Reject this script?",
      message: "It won't be rendered. You can draft a new script from its story later.",
      confirmLabel: "Reject script",
      tone: "danger",
    });
    if (!ok) return;
    setError("");
    try {
      const row = await api<ScriptRecord>(`/api/scripts/${params.id}/reject`, { method: "POST" });
      setScript(row);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reject");
    }
  }

  async function writeAgain() {
    const ok = await confirm({
      title: "Write this script again?",
      message: dirty ? "Your unsaved edits will not be used. This script stays until the new one is ready." : "The same story with new lines. This script stays until the new one is ready.",
      confirmLabel: "Write again",
    });
    if (!ok || !script) return;
    setError("");
    try {
      await api(`/api/scripts/${params.id}/rewrite`, { method: "POST", body: JSON.stringify({}) });
      router.push(`/new?topic=${script.topic_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start writing");
    }
  }

  async function reopen() {
    setError("");
    setMessage("");
    try {
      const row = await api<ScriptRecord>(`/api/scripts/${params.id}/reopen`, { method: "POST" });
      setScript(row);
      setPayload(row.payload);
      setAcknowledged(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reopen the script");
    }
  }

  if (!payload || !script) return error ? <Banner tone="bad">{error}</Banner> : <p role="status">Loading script…</p>;
  const locked = script.status !== "draft";
  const canReopen = script.status === "approved" && ["script_approved", "qc_failed", "qc_passed"].includes(script.episode_state || "");
  const cfg: RenderConfig = {
    ...DEFAULT_CONFIG,
    ...(payload.render_config || {}),
    video_type: payload.video_type || "2d_animated",
    subtitle_style: { ...DEFAULT_SUBTITLE_STYLE, ...(payload.render_config?.subtitle_style || {}) },
    title_style: { ...DEFAULT_TITLE_STYLE, ...(payload.render_config?.title_style || {}) },
  };
  const totalSeconds = payload.scenes.reduce((sum, s) => sum + Number(s.duration_seconds || 0), 0);
  const characters = payload.characters || [];
  const backgrounds = payload.stage_backgrounds || [];
  let clock = 0;

  return (
    <div>
      <EpisodeRail kind="script" id={params.id} active="script" />
      <PageHeader
        kicker={`Script · ${scriptStatusLabel(script.status)}${script.episode_state ? ` · ${episodeStateLabel(script.episode_state)}` : ""}`}
        title={payload.title || "Script"}
      />
      <div className="sticky top-14 z-10 -mx-1 mb-4 flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-paper/95 px-3 py-2 shadow-desk backdrop-blur lg:top-2">
        <StatusBadge tone={script.status === "approved" ? "good" : script.status === "rejected" ? "bad" : "warn"}>
          {scriptStatusLabel(script.status)}
        </StatusBadge>
        {dirty ? <span className="text-xs font-medium text-warn">Unsaved edits</span> : null}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {script.status === "draft" ? (
            <>
              <GhostButton className="px-3 py-1.5 text-xs" onClick={save} disabled={!dirty}>Save</GhostButton>
              <GhostButton className="px-3 py-1.5 text-xs" onClick={writeAgain}>↻ Write again</GhostButton>
              <GhostButton className="px-3 py-1.5 text-xs" onClick={reject}>Reject</GhostButton>
              <GhostButton className="px-3 py-1.5 text-xs" onClick={() => approve(false)} disabled={approving}>Approve</GhostButton>
              <PrimaryButton className="px-3 py-1.5 text-xs" onClick={() => approve(true)} disabled={approving}>
                {approving ? "Working…" : "Approve & render"}
              </PrimaryButton>
            </>
          ) : null}
          {script.status === "approved" ? (
            <>
              {canReopen ? <GhostButton className="px-3 py-1.5 text-xs" onClick={reopen}>Return to draft</GhostButton> : null}
              {script.episode_id ? (
                <Link className="rounded-full border border-line bg-card px-3 py-1.5 text-xs" href={`/production/${script.episode_id}`}>
                  Open video
                </Link>
              ) : null}
              <PrimaryButton className="px-3 py-1.5 text-xs" onClick={renderNow} disabled={startingRender}>
                {startingRender ? "Starting render…" : "Render video now →"}
              </PrimaryButton>
            </>
          ) : null}
        </div>
      </div>
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      {payload.generator === "template" ? (
        <Banner>This draft used the offline template because no LLM key is configured.</Banner>
      ) : null}

      <div className="space-y-5">
        <Storyboard scriptId={script.id} version={script.updated_at || ""} />

        {/* 1. Video Format & Dedicated Pipeline Configuration */}
        <section className="desk-card space-y-4 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-2xl">Video format &amp; pipeline settings</h2>
              <p className="text-xs text-muted">Each video type routes to its own dedicated animation, lip-sync, and rendering pipeline.</p>
            </div>
            <StatusBadge tone={totalSeconds >= 20 && totalSeconds <= 60 ? "good" : "warn"}>
              Planned: {totalSeconds.toFixed(1)}s · {payload.scenes.length} scenes
            </StatusBadge>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="block text-sm">
              Video type
              <select
                className="field mt-1"
                disabled={locked}
                value={cfg.video_type}
                onChange={(e) => updateConfig({ video_type: e.target.value as RenderConfig["video_type"] })}
              >
                <option value="2d_animated">Full 2D Animated</option>
                <option value="3d_animated">Full 3D Animated</option>
                <option value="block_world">Block World 3D</option>
                <option value="cartoon">Cartoon-Style Animated</option>
                <option value="image_to_video">Image-to-Video Animation</option>
                <option value="motion_graphics">Motion Graphics</option>
                <option value="image_based">Basic Image-Based</option>
                <option value="hybrid">Hybrid (Multi-Engine)</option>
              </select>
            </label>
            <label className="block text-sm">
              Aspect ratio
              <select
                className="field mt-1"
                disabled={locked}
                value={cfg.aspect_ratio}
                onChange={(e) => updateConfig({ aspect_ratio: e.target.value as RenderConfig["aspect_ratio"] })}
              >
                <option value="9:16">9:16 Vertical (1080×1920 Shorts)</option>
                <option value="16:9">16:9 Landscape (1920×1080)</option>
                <option value="1:1">1:1 Square (1080×1080)</option>
              </select>
            </label>
            <label className="block text-sm">
              Frame rate &amp; quality
              <div className="mt-1 grid grid-cols-2 gap-2">
                <select className="field" disabled={locked} value={cfg.fps} onChange={(e) => updateConfig({ fps: Number(e.target.value) })}>
                  <option value={24}>24 fps</option>
                  <option value={30}>30 fps</option>
                  <option value={60}>60 fps</option>
                </select>
                <select
                  className="field"
                  disabled={locked}
                  value={cfg.quality_preset}
                  onChange={(e) => updateConfig({ quality_preset: e.target.value as RenderConfig["quality_preset"] })}
                >
                  <option value="draft">Draft</option>
                  <option value="standard">Standard</option>
                  <option value="high">High</option>
                </select>
              </div>
            </label>
            <label className="block text-sm">
              Audio mode
              <select
                className="field mt-1"
                disabled={locked}
                value={cfg.audio_mode}
                onChange={(e) => updateConfig({ audio_mode: e.target.value as RenderConfig["audio_mode"] })}
              >
                <option value="narration_and_sfx">Narration + Lip Sync + SFX + Music</option>
                <option value="narration_only">Narration only</option>
                <option value="sfx_and_music">SFX &amp; Music focused</option>
              </select>
            </label>
            <label className="block text-sm">
              Speaking pace
              <select
                className="field mt-1"
                disabled={locked}
                value={["slow", "brisk", "fast"].includes(payload.voice.speed.toLowerCase()) ? payload.voice.speed.toLowerCase() : "natural"}
                onChange={(event) => update("voice", { ...payload.voice, speed: event.target.value })}
              >
                <option value="natural">Natural</option>
                <option value="slow">Slow</option>
                <option value="brisk">Brisk (+8%)</option>
                <option value="fast">Fast (+15%)</option>
              </select>
            </label>
            <label className="block text-sm">
              Music mood
              <input
                className="field mt-1"
                disabled={locked}
                value={payload.music_mood || "upbeat_curious"}
                onChange={(e) => update("music_mood", e.target.value)}
              />
            </label>
          </div>
        </section>

        {/* 2. Independent Optional Text Overlays (Subtitles / Title / On-Screen Text) */}
        <section className="desk-card space-y-4 p-5">
          <div>
            <h2 className="font-display text-2xl">Optional subtitles, title &amp; on-screen text</h2>
            <p className="text-xs text-muted">All text overlays stay OFF unless explicitly enabled below so your animated frames stay clean.</p>
          </div>
          <div className="flex flex-wrap gap-6 text-sm">
            <label className="flex items-center gap-2 font-medium">
              <input
                type="checkbox"
                disabled={locked}
                checked={Boolean(cfg.show_subtitles)}
                onChange={(e) => updateConfig({ show_subtitles: e.target.checked })}
              />
              Enable Subtitles
            </label>
            <label className="flex items-center gap-2 font-medium">
              <input
                type="checkbox"
                disabled={locked}
                checked={Boolean(cfg.show_title)}
                onChange={(e) => updateConfig({ show_title: e.target.checked })}
              />
              Enable Video Title
            </label>
            <label className="flex items-center gap-2 font-medium">
              <input
                type="checkbox"
                disabled={locked}
                checked={Boolean(cfg.show_on_screen_text)}
                onChange={(e) => updateConfig({ show_on_screen_text: e.target.checked })}
              />
              Enable On-Screen Text
            </label>
          </div>

          {cfg.show_subtitles && cfg.subtitle_style ? (
            <div className="grid grid-cols-1 gap-3 rounded-2xl border border-line bg-card/50 p-3 sm:grid-cols-2 lg:grid-cols-5">
              <label className="block text-xs">
                Subtitle font
                <select
                  className="field mt-1 text-sm"
                  disabled={locked}
                  value={cfg.subtitle_style.font}
                  onChange={(e) => updateConfig({ subtitle_style: { ...cfg.subtitle_style!, font: e.target.value as SubtitleStyle["font"] } })}
                >
                  <option value="sans">Clean Sans</option>
                  <option value="rounded">Rounded</option>
                  <option value="serif">Serif</option>
                  <option value="devanagari">Devanagari (Hindi)</option>
                </select>
              </label>
              <label className="block text-xs">
                Font size (px)
                <input
                  className="field mt-1 text-sm"
                  type="number"
                  min={20}
                  max={80}
                  disabled={locked}
                  value={cfg.subtitle_style.size}
                  onChange={(e) => updateConfig({ subtitle_style: { ...cfg.subtitle_style!, size: Number(e.target.value) } })}
                />
              </label>
              <label className="block text-xs">
                Text color
                <input
                  className="field mt-1 h-10 p-1"
                  type="color"
                  disabled={locked}
                  value={cfg.subtitle_style.color}
                  onChange={(e) => updateConfig({ subtitle_style: { ...cfg.subtitle_style!, color: e.target.value } })}
                />
              </label>
              <label className="block text-xs">
                Position
                <select
                  className="field mt-1 text-sm"
                  disabled={locked}
                  value={cfg.subtitle_style.position}
                  onChange={(e) => updateConfig({ subtitle_style: { ...cfg.subtitle_style!, position: e.target.value as SubtitleStyle["position"] } })}
                >
                  <option value="bottom">Bottom</option>
                  <option value="middle">Middle</option>
                  <option value="top">Top</option>
                </select>
              </label>
              <label className="block text-xs">
                BG opacity ({Math.round(cfg.subtitle_style.bg_opacity * 100)}%)
                <input
                  className="mt-2 w-full"
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  disabled={locked}
                  value={cfg.subtitle_style.bg_opacity}
                  onChange={(e) => updateConfig({ subtitle_style: { ...cfg.subtitle_style!, bg_opacity: Number(e.target.value) } })}
                />
              </label>
            </div>
          ) : null}

          {cfg.show_title && cfg.title_style ? (
            <div className="grid grid-cols-1 gap-3 rounded-2xl border border-line bg-card/50 p-3 sm:grid-cols-2 lg:grid-cols-4">
              <label className="block text-xs lg:col-span-2">
                On-video title text (defaults to episode title)
                <input
                  className="field mt-1 text-sm"
                  disabled={locked}
                  placeholder={payload.title}
                  value={payload.hook_banner || ""}
                  onChange={(e) => update("hook_banner", e.target.value)}
                />
              </label>
              <label className="block text-xs">
                Title placement
                <select
                  className="field mt-1 text-sm"
                  disabled={locked}
                  value={cfg.title_style.position}
                  onChange={(e) => updateConfig({ title_style: { ...cfg.title_style!, position: e.target.value as TitleStyle["position"] } })}
                >
                  <option value="top">Top</option>
                  <option value="middle">Center</option>
                  <option value="bottom">Bottom</option>
                </select>
              </label>
              <label className="block text-xs">
                Title animation
                <select
                  className="field mt-1 text-sm"
                  disabled={locked}
                  value={cfg.title_style.animation}
                  onChange={(e) => updateConfig({ title_style: { ...cfg.title_style!, animation: e.target.value as TitleStyle["animation"] } })}
                >
                  <option value="fade">Fade</option>
                  <option value="slide">Slide down</option>
                  <option value="pop">Pop</option>
                  <option value="none">Static</option>
                </select>
              </label>
            </div>
          ) : null}
        </section>

        {/* 3. Original Cast & Story Environments */}
        <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <div className="desk-card space-y-3 p-5">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-2xl">Original characters ({characters.length})</h2>
                <p className="text-xs text-muted">Consistent cast generated for this idea — customize outfits, rigs, and colors.</p>
              </div>
              {!locked ? <GhostButton onClick={addCharacter}>+ Add</GhostButton> : null}
            </div>
            {characters.length === 0 ? (
              <p className="text-xs text-muted">Original characters will be generated automatically when rendered.</p>
            ) : (
              <div className="space-y-2.5">
                {characters.map((char, cIdx) => (
                  <div key={char.id} className="grid grid-cols-1 gap-2 rounded-2xl border border-line bg-card/50 p-3 text-xs sm:grid-cols-4">
                    <label className="sm:col-span-2">
                      Name
                      <input
                        className="field mt-1 text-sm"
                        disabled={locked}
                        value={char.name}
                        onChange={(e) => updateCharacter(cIdx, { name: e.target.value })}
                      />
                    </label>
                    <label>
                      Rig type
                      <select
                        className="field mt-1 text-sm"
                        disabled={locked}
                        value={char.rig_type}
                        onChange={(e) => updateCharacter(cIdx, { rig_type: e.target.value })}
                      >
                        {RIG_TYPES.map((r) => (
                          <option key={r} value={r}>{r}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Outfit / Accent
                      <div className="mt-1 flex gap-1.5">
                        <input
                          type="color"
                          className="h-9 w-full rounded border border-line"
                          disabled={locked}
                          value={char.outfit_color || char.color || "#3B82F6"}
                          onChange={(e) => updateCharacter(cIdx, { outfit_color: e.target.value, color: e.target.value })}
                        />
                        <input
                          type="color"
                          className="h-9 w-full rounded border border-line"
                          disabled={locked}
                          value={char.accent || "#F59E0B"}
                          onChange={(e) => updateCharacter(cIdx, { accent: e.target.value })}
                        />
                      </div>
                    </label>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="desk-card space-y-3 p-5">
            <div>
              <h2 className="font-display text-2xl">Original environments ({backgrounds.length})</h2>
              <p className="text-xs text-muted">Living animated worlds tailored to the story (time of day &amp; live weather).</p>
            </div>
            {backgrounds.length === 0 ? (
              <p className="text-xs text-muted">Story-matched living backgrounds will be generated automatically.</p>
            ) : (
              <div className="space-y-2.5">
                {backgrounds.map((bg, bIdx) => (
                  <div key={bg.id} className="grid grid-cols-1 gap-2 rounded-2xl border border-line bg-card/50 p-3 text-xs sm:grid-cols-3">
                    <label>
                      Setting
                      <select
                        className="field mt-1 text-sm"
                        disabled={locked}
                        value={bg.theme}
                        onChange={(e) => updateBackground(bIdx, { theme: e.target.value })}
                      >
                        {ENV_THEMES.map((t) => (
                          <option key={t} value={t}>{t.replace(/_/g, " ")}</option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Time of day
                      <select
                        className="field mt-1 text-sm"
                        disabled={locked}
                        value={bg.time_of_day || "day"}
                        onChange={(e) => updateBackground(bIdx, { time_of_day: e.target.value as StageBackground["time_of_day"] })}
                      >
                        <option value="morning">Morning</option>
                        <option value="day">Day</option>
                        <option value="sunset">Sunset</option>
                        <option value="night">Night</option>
                      </select>
                    </label>
                    <label>
                      Live weather / FX
                      <select
                        className="field mt-1 text-sm"
                        disabled={locked}
                        value={bg.weather || "clouds"}
                        onChange={(e) => updateBackground(bIdx, { weather: e.target.value as StageBackground["weather"] })}
                      >
                        <option value="clouds">Drifting clouds</option>
                        <option value="clear">Clear / Sunbeams</option>
                        <option value="rain">Rain</option>
                        <option value="snow">Snow</option>
                        <option value="stars">Twinkling stars</option>
                        <option value="bubbles">Underwater bubbles</option>
                        <option value="sparks">Floating sparks</option>
                        <option value="windy">Windy</option>
                      </select>
                    </label>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* 4. Story Arc, Metadata & Scene-by-Scene Animation Storyboard */}
        <section className="desk-card space-y-4 p-5">
          <h2 className="font-display text-2xl">Story, narration &amp; animated scenes</h2>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              Title
              <input className="field mt-1" disabled={locked} value={payload.title} onChange={(e) => update("title", e.target.value)} />
            </label>
            <label className="block text-sm">
              Description
              <input className="field mt-1" disabled={locked} value={payload.description} onChange={(e) => update("description", e.target.value)} />
            </label>
          </div>

          {payload.story_arc ? (
            <div className="grid grid-cols-1 gap-2 rounded-2xl border border-line bg-card/40 p-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
              <div><p className="font-semibold uppercase text-muted">Introduction</p><p className="mt-1">{payload.story_arc.introduction}</p></div>
              <div><p className="font-semibold uppercase text-muted">Development</p><p className="mt-1">{payload.story_arc.development}</p></div>
              <div><p className="font-semibold uppercase text-muted">Climax</p><p className="mt-1">{payload.story_arc.climax}</p></div>
              <div><p className="font-semibold uppercase text-muted">Conclusion</p><p className="mt-1">{payload.story_arc.conclusion}</p></div>
            </div>
          ) : null}

          {script.lint?.length ? (
            <div className="rounded-2xl border border-warn/30 bg-[#fff6e8] p-3 text-sm">
              <p className="font-semibold">Check before approving</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5">
                {script.lint.map((problem) => <li key={problem}>{problem}</li>)}
              </ul>
            </div>
          ) : null}

          {payload.fact_claims.length ? (
            <label className="flex items-start gap-2 rounded-2xl border border-warn/30 bg-[#fff6e8] p-3 text-sm">
              <input type="checkbox" disabled={locked} checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} />
              <span>I checked these factual claims: {payload.fact_claims.join(" ")}</span>
            </label>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
            <p className="text-sm text-muted">Customize each scene&apos;s dialogue/narration, character poses &amp; expressions, camera angle, and engine.</p>
            {!locked && payload.scenes.length < 12 ? <GhostButton onClick={addScene}>+ Add scene</GhostButton> : null}
          </div>

          <ol className="space-y-3">
            {payload.scenes.map((scene, index) => {
              const start = clock;
              clock += Number(scene.duration_seconds || 0);
              return (
                <li key={index} className="rounded-2xl border border-line bg-card/60 p-4 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-semibold">
                        Scene {index + 1} · <span className="font-normal text-muted">{start.toFixed(1)}s – {clock.toFixed(1)}s</span>
                      </p>
                      {scene.story_beat ? <StatusBadge tone="accent">{scene.story_beat}</StatusBadge> : null}
                    </div>
                    {!locked && payload.scenes.length > 4 ? (
                      <button type="button" className="text-xs text-bad underline" onClick={() => removeScene(index)}>
                        Remove scene
                      </button>
                    ) : null}
                  </div>
                  <label className="mt-2 block">
                    {index === 0 ? "Opening hook / narration" : "Spoken narration / dialogue"}
                    <textarea
                      className="field mt-1"
                      disabled={locked}
                      rows={2}
                      maxLength={400}
                      value={scene.narration}
                      onChange={(e) => updateScene(index, { narration: e.target.value })}
                    />
                  </label>

                  <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                    <label>
                      Engine
                      <select
                        className="field mt-1"
                        disabled={locked}
                        value={scene.engine || "auto"}
                        onChange={(e) => updateScene(index, { engine: e.target.value as NonNullable<ScriptPayload["scenes"][number]["engine"]> })}
                      >
                        <option value="auto">Auto (Pipeline default)</option>
                        <option value="2d_puppet">Full 2D Articulated</option>
                        <option value="cartoon_2d">Cartoon 2D</option>
                        <option value="3d_scene">Full 3D Scene</option>
                        <option value="image_to_video">Image-to-Video 2.5D</option>
                        <option value="motion_graphic">Motion Graphics</option>
                        <option value="image_ken_burns">Image + Motion</option>
                      </select>
                    </label>
                    <label>
                      Camera angle
                      <select
                        className="field mt-1"
                        disabled={locked}
                        value={scene.camera_angle || "medium"}
                        onChange={(e) => updateScene(index, { camera_angle: e.target.value })}
                      >
                        <option value="wide">Wide</option>
                        <option value="medium">Medium</option>
                        <option value="close_up">Close-up</option>
                        <option value="low_angle">Low angle</option>
                        <option value="over_shoulder">Over shoulder</option>
                        <option value="orbit">3D Orbit</option>
                      </select>
                    </label>
                    <label>
                      Transition
                      <select
                        className="field mt-1"
                        disabled={locked}
                        value={scene.transition_in || "cut"}
                        onChange={(e) => updateScene(index, { transition_in: e.target.value })}
                      >
                        <option value="cut">Cut</option>
                        <option value="fade">Smooth Fade</option>
                        <option value="whip_pan">Whip Pan</option>
                        <option value="zoom_punch">Zoom Punch</option>
                      </select>
                    </label>
                    <label>
                      Duration (s)
                      <input
                        className="field mt-1"
                        type="number"
                        disabled={locked}
                        min={1}
                        max={12}
                        step={0.1}
                        value={scene.duration_seconds}
                        onChange={(e) => updateScene(index, { duration_seconds: Number(e.target.value) })}
                      />
                    </label>
                    <label>
                      On-screen text {cfg.show_on_screen_text ? "" : "(off)"}
                      <input
                        className="field mt-1"
                        disabled={locked}
                        maxLength={120}
                        placeholder="Optional callout"
                        value={scene.on_screen_text}
                        onChange={(e) => updateScene(index, { on_screen_text: e.target.value })}
                      />
                    </label>
                  </div>

                  {/* Animated Character Actions inside this Scene */}
                  {scene.actors && scene.actors.length > 0 ? (
                    <div className="mt-3 space-y-1.5 rounded-xl border border-line/80 bg-card/40 p-2.5">
                      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">Animated character actions</p>
                      {scene.actors.map((actor, aIdx) => (
                        <div key={aIdx} className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-4">
                          <select
                            className="field py-1.5 text-xs"
                            disabled={locked}
                            value={actor.character_id}
                            onChange={(e) => updateActor(index, aIdx, { character_id: e.target.value })}
                          >
                            {characters.map((c) => (
                              <option key={c.id} value={c.id}>{c.name}</option>
                            ))}
                            {!characters.some((c) => c.id === actor.character_id) ? (
                              <option value={actor.character_id}>{actor.character_id}</option>
                            ) : null}
                          </select>
                          <select
                            className="field py-1.5 text-xs"
                            disabled={locked}
                            value={actor.pose}
                            onChange={(e) => updateActor(index, aIdx, { pose: e.target.value })}
                          >
                            {POSES.map((p) => (
                              <option key={p} value={p}>Action: {p}</option>
                            ))}
                          </select>
                          <select
                            className="field py-1.5 text-xs"
                            disabled={locked}
                            value={actor.expression}
                            onChange={(e) => updateActor(index, aIdx, { expression: e.target.value })}
                          >
                            {EXPRESSIONS.map((ex) => (
                              <option key={ex} value={ex}>Face: {ex}</option>
                            ))}
                          </select>
                          <label className="flex items-center gap-1.5 px-1">
                            <input
                              type="checkbox"
                              disabled={locked}
                              checked={actor.talking}
                              onChange={(e) => updateActor(index, aIdx, { talking: e.target.checked })}
                            />
                            Lip-sync speaking
                          </label>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  <label className="mt-2 block text-xs text-muted">
                    Scene visual / action direction
                    <textarea
                      className="field mt-1 text-sm text-ink"
                      disabled={locked}
                      rows={2}
                      value={scene.visual_prompt}
                      onChange={(e) => updateScene(index, { visual_prompt: e.target.value })}
                    />
                  </label>
                </li>
              );
            })}
          </ol>

          <div className="flex flex-wrap items-center gap-2 pt-3">
            <GhostButton disabled={locked} onClick={save}>Save draft</GhostButton>
            <PrimaryButton disabled={locked || approving} onClick={() => approve(true)}>Approve &amp; render</PrimaryButton>
            <GhostButton disabled={locked || approving} onClick={() => approve(false)}>Approve only</GhostButton>
            {script.status === "approved" ? (
              <PrimaryButton onClick={renderNow} disabled={startingRender}>
                {startingRender ? "Starting render…" : "Render video now →"}
              </PrimaryButton>
            ) : null}
            {canReopen ? <GhostButton onClick={reopen}>Return to draft</GhostButton> : null}
            {script.status !== "rejected" ? <GhostButton onClick={reject}>Reject</GhostButton> : null}
          </div>
        </section>
      </div>
      {confirmDialog}
    </div>
  );
}
