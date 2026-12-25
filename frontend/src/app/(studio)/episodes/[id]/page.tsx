"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { EpisodeRail } from "@/components/EpisodeRail";
import { Tabs, flagLabel } from "@/components/content";
import { Storyboard } from "@/components/storyboard";
import { draftStoryScript, storyAction } from "@/components/stories";
import { playsOnYouTube, YouTubePlayer } from "@/components/YouTubePlayer";
import { api, approveStory, Episode, mediaBlob, Story, Topic } from "@/lib/api";
import { episodeStateLabel, episodeStateTone, scriptStatusLabel } from "@/lib/labels";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

type Stage = "idea" | "story" | "script" | "video";
type ScriptInfo = { id: string; status: string; title: string; updated_at: string | null; payload: { scenes?: unknown[] } };

const CHECKS: Record<string, string> = {
  hook_fast: "Hook in 2 seconds", places_ok: "At most two places", one_lesson: "One lesson", kid_safe: "Safe for kids",
  drawable: "Can be drawn", on_cast: "Uses the cast", original: "Original", on_brief: "Follows the topic",
};

function stageFor(story: Story): Stage {
  if (story.status !== "approved") return "story";
  const stage = story.production.stage;
  if (["rendering", "qc_failed", "ready", "published"].includes(stage)) return "video";
  if (["script_draft", "script_approved", "scripting"].includes(stage)) return "script";
  return "story";
}

/** One episode from idea to video: a tab for each stage, with that stage's main actions. */
export default function EpisodePage() {
  const { id } = useParams<{ id: string }>();
  const [story, setStory] = useState<Story | null>(null);
  const [topic, setTopic] = useState<Topic | null>(null);
  const [script, setScript] = useState<ScriptInfo | null>(null);
  const [episode, setEpisode] = useState<Episode | null>(null);
  const [tab, setTab] = useState<Stage | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    const current = await api<Story>(`/api/stories/${id}`);
    setStory(current);
    setTab((value) => value ?? stageFor(current));
    const [topicData, scriptData, episodeData] = await Promise.all([
      api<Topic>(`/api/topics/${current.topic_id}`).catch(() => null),
      current.production.script_id ? api<ScriptInfo>(`/api/scripts/${current.production.script_id}`).catch(() => null) : null,
      current.production.episode_id ? api<Episode>(`/api/episodes/${current.production.episode_id}`).catch(() => null) : null,
    ]);
    setTopic(topicData);
    setScript(scriptData);
    setEpisode(episodeData);
  }, [id]);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);
  useRealtimeEvent(["story.changed", "script_draft.completed", "script_draft.failed", "render.progress", "render.completed", "render.failed", "publish.completed"] as const,
    () => load().catch(() => {}));
  useRealtimeReconnect(() => load().catch(() => {}));

  async function act(key: string, action: () => Promise<unknown>, done: string) {
    setBusy(key);
    setError("");
    setMessage("");
    try {
      await action();
      await load();
      setMessage(done);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy("");
    }
  }

  if (!story) return <div>{error ? <Banner tone="bad">{error}</Banner> : <p className="text-sm text-muted">Loading…</p>}</div>;
  const review = story.score_breakdown?.review;
  const stage = story.production.stage;

  return (
    <div>
      <EpisodeRail kind="story" id={id} active="story" />
      <PageHeader kicker={topic?.title ? `Episode · ${topic.title}` : "Episode"} title={story.title}
        action={<Link className="rounded-full border border-line px-3 py-1.5 text-xs" href="/episodes">← All episodes</Link>} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      <Tabs<Stage>
        tabs={[["idea", "1 · Idea"], ["story", "2 · Story"], ["script", "3 · Script"], ["video", "4 · Video"]]}
        value={tab || "story"}
        onChange={setTab}
      />

      {tab === "idea" ? (
        <section className="desk-card space-y-2 p-5 text-sm">
          <h2 className="font-display text-2xl">{topic?.title}</h2>
          {topic?.angle ? <p>{topic.angle}</p> : null}
          {topic?.description ? <p className="text-muted">{topic.description}</p> : null}
          {topic?.keywords?.length ? <p className="text-xs text-muted">Search phrases: {topic.keywords.join(", ")}</p> : null}
          <Link className="inline-block text-sm underline" href={`/topics/${story.topic_id}`}>Open the topic (all its stories)</Link>
        </section>
      ) : null}

      {tab === "story" ? (
        <section className="desk-card space-y-3 p-5 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge tone={story.status === "approved" ? "good" : story.status === "rejected" ? "bad" : "warn"}>{story.status}</StatusBadge>
            {story.source === "ai" ? <span className="text-xs text-muted">Score {Math.round(story.predicted_engagement)}</span> : null}
          </div>
          <p className="text-base"><span className="text-muted">Hook: </span>{story.hook}</p>
          <p>{story.summary}</p>
          <p className="text-xs text-muted">Characters: {story.characters.map((c) => c.name).join(", ") || "none"} · {story.setting}</p>
          {story.progression.length ? <ol className="list-decimal space-y-0.5 pl-5">{story.progression.map((beat, i) => <li key={i}>{beat}</li>)}</ol> : null}
          {review ? (
            <div className="flex flex-wrap gap-1.5 text-xs">
              {Object.entries(review.checks).map(([name, ok]) => (
                <span key={name} className={`rounded-full border px-2 py-0.5 ${ok ? "border-good/40 text-good" : "border-bad/40 text-bad"}`}>{ok ? "✓" : "✗"} {CHECKS[name] || name}</span>
              ))}
            </div>
          ) : null}
          {story.quality_flags.length ? (
            <ul className="space-y-0.5 text-xs text-warn">{story.quality_flags.map((flag) => <li key={flag}>{flagLabel(flag)}</li>)}</ul>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {story.status === "draft" ? (
              <>
                <PrimaryButton disabled={!!busy} onClick={() => act("approve-draft", () => approveStory(story.id, true), "Approved. Writing the script now.")}>
                  Approve &amp; write script
                </PrimaryButton>
                <GhostButton disabled={!!busy} onClick={() => act("approve", () => storyAction(story, "approve"), "Approved.")}>Approve only</GhostButton>
                <GhostButton disabled={!!busy} onClick={() => act("reject", () => storyAction(story, "reject"), "Rejected.")}>Reject</GhostButton>
              </>
            ) : null}
            {story.status === "approved" && ["not_scripted", "script_failed", "script_rejected"].includes(stage) ? (
              <PrimaryButton disabled={!!busy} onClick={() => act("script", () => draftStoryScript(story.id), "Writing the script. It appears in the Script tab.")}>
                {stage === "script_failed" ? "Try the script again" : "Write the script"}
              </PrimaryButton>
            ) : null}
            <Link className="rounded-full border border-line px-4 py-2 text-sm" href={`/stories/${story.id}`}>Edit the story</Link>
          </div>
          {story.production.draft?.status === "failed" && story.production.draft.error ? (
            <Banner tone="bad">Last script attempt failed: {story.production.draft.error}</Banner>
          ) : null}
        </section>
      ) : null}

      {tab === "script" ? (
        script ? (
          <div className="space-y-4">
            <section className="desk-card flex flex-wrap items-center justify-between gap-2 p-4 text-sm">
              <div>
                <p className="font-semibold">{script.title}</p>
                <p className="text-xs text-muted">{scriptStatusLabel(script.status)} · {script.payload.scenes?.length || 0} scenes</p>
              </div>
              <Link className="rounded-full bg-ink px-4 py-2 text-sm text-paper" href={`/scripts/${script.id}`}>
                {script.status === "draft" ? "Review & approve the script" : "Open the script"}
              </Link>
            </section>
            <Storyboard scriptId={script.id} version={script.updated_at || ""} />
          </div>
        ) : (
          <section className="desk-card p-5 text-sm text-muted">
            {stage === "scripting" ? "The script is being written…" : "No script yet. Approve the story and write the script in the Story tab."}
          </section>
        )
      ) : null}

      {tab === "video" ? (
        episode && !["draft", "script_approved"].includes(episode.state) ? (
          <section className="desk-card space-y-2 p-5 text-sm">
            <div className="flex items-center gap-2">
              <StatusBadge tone={episodeStateTone(episode.state)}>{episodeStateLabel(episode.state)}</StatusBadge>
              {episode.duration_seconds ? <span className="text-xs text-muted">{Math.round(episode.duration_seconds)} s</span> : null}
            </div>
            {episode.qc_report?.failures?.length ? (
              <ul className="list-disc pl-5 text-xs text-bad">{episode.qc_report.failures.map((f) => <li key={f}>{f}</li>)}</ul>
            ) : null}
            {episode.qc_report?.warnings?.length ? (
              <ul className="list-disc pl-5 text-xs text-muted">{episode.qc_report.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            ) : null}
            {episode.qc_report?.picture_check_summary?.checked ? (
              <details className="text-xs">
                <summary className="cursor-pointer text-muted">
                  Picture check: {episode.qc_report.picture_check_summary.passed}/{episode.qc_report.picture_check_summary.checked} scenes
                  match the script (average {episode.qc_report.picture_check_summary.average_score}/100
                  {episode.qc_report.picture_check_summary.repainted ? `, ${episode.qc_report.picture_check_summary.repainted} repainted` : ""})
                </summary>
                <ul className="mt-1 space-y-1">
                  {(episode.qc_report.picture_checks || []).map((check) => (
                    <li key={check.scene_index} className={check.passed ? "text-muted" : "text-bad"}>
                      Scene {check.scene_index + 1}: {check.skipped ? "not checked" : `${check.score}/100`}
                      {check.missing?.length ? ` · missing ${check.missing.join(", ")}` : ""}
                      {check.stray_text ? " · text in the picture" : ""}
                      {check.problems?.length ? ` · ${check.problems.join("; ")}` : ""}
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
            {episode.error ? <Banner tone="bad">{episode.error}</Banner> : null}
            {playsOnYouTube(episode) && episode.youtube_video_id ? (
              <YouTubePlayer className="w-full max-w-[18rem]" videoId={episode.youtube_video_id} />
            ) : episode.has_video ? (
              <EpisodeVideo episodeId={episode.id} version={episode.render_started_at || ""} />
            ) : null}
            {episode.video_cleared && !playsOnYouTube(episode) ? (
              <p className="text-sm text-muted">
                {episode.youtube_video_id
                  ? "This video was removed from this computer to save space. It is on YouTube and in the Google Drive backup folder."
                  : "This video was removed from this computer after it was rejected."}
              </p>
            ) : null}
            <Link className="inline-block rounded-full bg-ink px-4 py-2 text-sm text-paper" href={`/production/${episode.id}`}>
              {episode.state === "qc_passed" ? "Watch & publish" : "Open the video"}
            </Link>
            {episode.youtube_video_id ? (
              <a className="ml-2 text-sm underline" href={`https://www.youtube.com/watch?v=${episode.youtube_video_id}`} target="_blank" rel="noreferrer">On YouTube</a>
            ) : null}
          </section>
        ) : (
          <section className="desk-card p-5 text-sm text-muted">No video yet. Approve the script and render it from the script page.</section>
        )
      ) : null}
    </div>
  );
}

function EpisodeVideo({ episodeId, version }: { episodeId: string; version: string }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | null = null;
    mediaBlob(episodeId, "video", controller.signal)
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => setUrl(null));
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [episodeId, version]);
  if (!url) return <div className="aspect-[9/16] w-full max-w-[18rem] animate-pulse rounded-2xl bg-black/10" />;
  return <video className="aspect-[9/16] w-full max-w-[18rem] rounded-2xl bg-black" controls playsInline preload="metadata" src={url} />;
}
