"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Banner, PageHeader, PrimaryButton } from "@/components/Shell";
import { api, startYoutubeOAuth } from "@/lib/api";

import { SettingsTabs } from "@/components/ChannelTabs";
import { AiModelsCard } from "@/components/AiModelsCard";
import { DriveBackupCard } from "@/components/DriveBackupCard";
import { MetaCard } from "@/components/MetaCard";
type Settings = {
  name: string;
  language: "en" | "hi";
  seed_keywords: string[];
  daily_script_cap: number;
  daily_render_cap: number;
  image_provider: string;
  voice_provider: string;
  pipeline_version?: "v1" | "v2";
  default_video_type?: string;
  render_config?: Record<string, unknown>;
  youtube_connected: boolean;
  made_for_kids: boolean;
  blocked_terms?: string[];
  auto_publish_public: boolean;
  sources: Array<{ kind: string; name: string; enabled: boolean }>;
  profile: {
    niche: string;
    series: string[];
    audience: string;
    visual_style: string;
    voice_style: string;
    language: string;
  } | null;
  locks: { made_for_kids: string; auto_publish_public: string };
};

function SettingsForm() {
  const params = useSearchParams();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [keywords, setKeywords] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function load() {
    const row = await api<Settings>("/api/settings");
    setSettings(row);
    setKeywords((row.seed_keywords || []).join("\n"));
  }

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, []);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!settings) return;
    setError("");
    setMessage("");
    try {
      const youtube = settings.sources.find((source) => source.kind === "youtube_search")?.enabled;
      const rss = settings.sources.find((source) => source.kind === "rss")?.enabled;
      await api<Settings>("/api/settings", {
        method: "PATCH",
        body: JSON.stringify({
          name: settings.name,
          language: settings.language,
          seed_keywords: keywords.split("\n").map((item) => item.trim()).filter(Boolean),
          made_for_kids: settings.made_for_kids,
          blocked_terms: (settings.blocked_terms || []).map((term) => term.trim()).filter(Boolean),
          daily_script_cap: Number(settings.daily_script_cap),
          daily_render_cap: Number(settings.daily_render_cap),
          image_provider: settings.image_provider,
          voice_provider: settings.voice_provider,
          pipeline_version: settings.pipeline_version || "v1",
          default_video_type: settings.default_video_type || "2d_animated",
          render_config: {
            aspect_ratio: (settings.render_config?.aspect_ratio as string) || "9:16",
            fps: Number(settings.render_config?.fps || 30),
            quality_preset: (settings.render_config?.quality_preset as string) || "standard",
            audio_mode: (settings.render_config?.audio_mode as string) || "narration_and_sfx",
            show_subtitles: Boolean(settings.render_config?.show_subtitles),
            show_title: Boolean(settings.render_config?.show_title),
            show_on_screen_text: Boolean(settings.render_config?.show_on_screen_text),
            caption_style: "none",
          },
          youtube_search_enabled: youtube,
          rss_enabled: rss,
        }),
      });
      if (settings.profile) {
        await api("/api/profile", {
          method: "PUT",
          body: JSON.stringify({ ...settings.profile, language: settings.language }),
        });
      }
      await load();
      setMessage("Settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    }
  }

  async function connect() {
    setError("");
    try {
      await startYoutubeOAuth();
    } catch (err) {
      setError(err instanceof Error ? err.message : "YouTube connection needs client credentials");
    }
  }

  if (!settings) return <p>Loading settings…</p>;
  const youtubeFlag = params.get("youtube");

  return (
    <div>
      <SettingsTabs />
      <PageHeader kicker="Settings" title="Channel" />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      {youtubeFlag === "connected" ? <Banner tone="good">YouTube account connected.</Banner> : null}
      {youtubeFlag === "error" ? <Banner tone="bad">YouTube connection did not finish.</Banner> : null}
      <form onSubmit={save} className="desk-card space-y-4 p-5">
        <label className="block text-sm">
          Channel name
          <input className="field mt-1" value={settings.name} onChange={(event) => setSettings({ ...settings, name: event.target.value })} />
        </label>
        <label className="block text-sm">
          Seed keywords, one per line
          <textarea className="field mt-1" rows={8} value={keywords} onChange={(event) => setKeywords(event.target.value)} />
        </label>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="text-sm">
            Daily script cap
            <input className="field mt-1" type="number" min={1} max={60} value={settings.daily_script_cap} onChange={(event) => setSettings({ ...settings, daily_script_cap: Number(event.target.value) })} />
          </label>
          <label className="text-sm">
            Daily render cap
            <input className="field mt-1" type="number" min={1} max={5} value={settings.daily_render_cap} onChange={(event) => setSettings({ ...settings, daily_render_cap: Number(event.target.value) })} />
          </label>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="text-sm">
            Script language
            <select
              className="field mt-1"
              value={settings.language}
              onChange={(event) => {
                const language = event.target.value === "hi" ? "hi" : "en";
                const voice_provider = language === "en" && settings.voice_provider === "hindi" ? "auto" : settings.voice_provider;
                setSettings({ ...settings, language, voice_provider });
              }}
            >
              <option value="en">English</option>
              <option value="hi">Hindi</option>
            </select>
          </label>
          <label className="text-sm">
            Narrator
            <select className="field mt-1" value={settings.voice_provider} onChange={(event) => setSettings({ ...settings, voice_provider: event.target.value })}>
              <option value="auto">Auto</option>
              <option value="azure">Azure Speech</option>
              <option value="kokoro">Kokoro (local, free)</option>
              <option value="edge">Edge neural voices</option>
              {settings.language === "hi" ? <option value="hindi">Hindi neural narrator</option> : null}
              <option value="piper">Piper</option>
              <option value="espeak">espeak-ng</option>
            </select>
          </label>
          <label className="text-sm">
            Production pipeline
            <select className="field mt-1" value={settings.pipeline_version || "v1"} onChange={(event) => setSettings({ ...settings, pipeline_version: event.target.value as "v1" | "v2" })}>
              <option value="v1">Classic</option>
              <option value="v2">Enhanced (beta): character voices, emotion, render cache, music library</option>
            </select>
          </label>
          <label className="text-sm">
            Image provider
            <select className="field mt-1" value={settings.image_provider} onChange={(event) => setSettings({ ...settings, image_provider: event.target.value })}>
              <option value="illustrated">Gemini first (paid), free illustrators as backup</option>
              <option value="local_first">This Mac first (free), Gemini as backup</option>
              <option value="local">This Mac only (free)</option>
              <option value="placeholder">Text cards</option>
              <option value="openai">OpenAI images</option>
            </select>
          </label>
          <label className="text-sm">
            Default video type
            <select
              className="field mt-1"
              value={settings.default_video_type || "2d_animated"}
              onChange={(event) => setSettings({ ...settings, default_video_type: event.target.value })}
            >
              <option value="auto">Auto (AI selects best style)</option>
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
          <label className="text-sm">
            Default aspect ratio
            <select
              className="field mt-1"
              value={String(settings.render_config?.aspect_ratio || "9:16")}
              onChange={(event) =>
                setSettings({ ...settings, render_config: { ...(settings.render_config || {}), aspect_ratio: event.target.value } })
              }
            >
              <option value="9:16">9:16 Vertical (1080×1920 Shorts)</option>
              <option value="16:9">16:9 Landscape (1920×1080)</option>
              <option value="1:1">1:1 Square (1080×1080)</option>
            </select>
          </label>
          <label className="text-sm">
            Render quality &amp; audio mix
            <div className="mt-1 grid grid-cols-2 gap-2">
              <select
                className="field"
                value={String(settings.render_config?.quality_preset || "standard")}
                onChange={(event) =>
                  setSettings({ ...settings, render_config: { ...(settings.render_config || {}), quality_preset: event.target.value } })
                }
              >
                <option value="draft">Draft (Fast)</option>
                <option value="standard">Standard</option>
                <option value="high">High</option>
              </select>
              <select
                className="field"
                value={String(settings.render_config?.audio_mode || "narration_and_sfx")}
                onChange={(event) =>
                  setSettings({ ...settings, render_config: { ...(settings.render_config || {}), audio_mode: event.target.value } })
                }
              >
                <option value="narration_and_sfx">Voice + SFX</option>
                <option value="narration_only">Voice only</option>
                <option value="sfx_and_music">SFX &amp; Music</option>
              </select>
            </div>
          </label>
          <div className="sm:col-span-2 rounded-2xl border border-line bg-card/50 p-3 text-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted">Default Optional Text Overlays (All OFF by default)</p>
            <div className="mt-2 flex flex-wrap gap-5">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={Boolean(settings.render_config?.show_subtitles)}
                  onChange={(event) =>
                    setSettings({ ...settings, render_config: { ...(settings.render_config || {}), show_subtitles: event.target.checked } })
                  }
                />
                Enable Subtitles by default
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={Boolean(settings.render_config?.show_title)}
                  onChange={(event) =>
                    setSettings({ ...settings, render_config: { ...(settings.render_config || {}), show_title: event.target.checked } })
                  }
                />
                Enable Video Title by default
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={Boolean(settings.render_config?.show_on_screen_text)}
                  onChange={(event) =>
                    setSettings({ ...settings, render_config: { ...(settings.render_config || {}), show_on_screen_text: event.target.checked } })
                  }
                />
                Enable On-Screen Text by default
              </label>
            </div>
          </div>
        </div>
        {settings.profile ? (
          <>
            <label className="block text-sm">
              Audience
              <input className="field mt-1" value={settings.profile.audience} onChange={(event) => setSettings({ ...settings, profile: { ...settings.profile!, audience: event.target.value } })} />
            </label>
            <label className="block text-sm">
              Visual style
              <textarea className="field mt-1" rows={3} value={settings.profile.visual_style} onChange={(event) => setSettings({ ...settings, profile: { ...settings.profile!, visual_style: event.target.value } })} />
            </label>
          </>
        ) : null}
        <div className="space-y-2 text-sm">
          {settings.sources.map((source) => (
            <label key={source.kind} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={source.enabled}
                onChange={(event) =>
                  setSettings({
                    ...settings,
                    sources: settings.sources.map((item) =>
                      item.kind === source.kind ? { ...item, enabled: event.target.checked } : item
                    ),
                  })
                }
              />
              {source.name}
            </label>
          ))}
        </div>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-1"
            checked={settings.made_for_kids}
            onChange={(event) => {
              const on = event.target.checked;
              if (on && !window.confirm(
                "Declare every new upload as made for kids?\n\nYouTube will turn off comments, notifications, the mini-player and personalised ads on them. " +
                "Only do this if the channel is aimed at children: that is a legal declaration (COPPA)."
              )) return;
              setSettings({ ...settings, made_for_kids: on });
            }}
          />
          <span>
            This channel is made for kids
            <span className="block text-muted">Sent to YouTube with every new upload. YouTube turns off comments, notifications and some features for these videos. Videos already published are not changed. On a general channel, a video whose story was written for children is still declared made for kids.</span>
          </span>
        </label>
        <label className="block text-sm">
          Names this channel must never use (one per line)
          <span className="block text-muted">Added to the built-in list of other people&apos;s characters, franchises, games and brands. Ideas, stories and videos that use them are stopped.</span>
          <textarea className="field mt-1" rows={3} value={(settings.blocked_terms || []).join("\n")}
            onChange={(event) => setSettings({ ...settings, blocked_terms: event.target.value.split("\n") })} />
        </label>
        <p className="text-sm text-muted">{settings.locks.auto_publish_public}</p>
        <div className="flex flex-wrap gap-2">
          <PrimaryButton type="submit">Save</PrimaryButton>
          <button className="rounded-full border border-line px-4 py-2 text-sm" type="button" onClick={connect}>
            {settings.youtube_connected ? "Reconnect YouTube" : "Connect YouTube"}
          </button>
        </div>
      </form>
      <AiModelsCard />
      <MetaCard flag={params.get("meta")} />
      <DriveBackupCard flag={params.get("drive")} />
      <p className="mt-4 text-sm text-muted">
        Ideas from trend research are sorted into <Link className="underline" href="/categories">categories</Link>. You rarely need to open these.
      </p>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <Suspense fallback={<p>Loading settings…</p>}>
      <SettingsForm />
    </Suspense>
  );
}
