"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { Banner, GhostButton, PrimaryButton, StatusBadge } from "@/components/Shell";
import { api, getAutomationSettings, getNextSlot, mediaBlob, PublishSettings, PublishStatus } from "@/lib/api";
import { usePublishUpdates } from "@/lib/realtime";

type Mode = "now" | "schedule";
type Visibility = "public" | "unlisted" | "private";

const VISIBILITY_OPTIONS: Array<{ value: Visibility; label: string; hint: string }> = [
  { value: "private", label: "Private", hint: "Only visible to you in Studio" },
  { value: "unlisted", label: "Unlisted", hint: "Anyone with the link can watch" },
  { value: "public", label: "Public", hint: "Live on your channel immediately" },
];

function pad2(n: number) {
  return String(n).padStart(2, "0");
}

function toLocalDateInput(date: Date) {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function toLocalTimeInput(date: Date) {
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function parseLocalDateTime(dateStr: string, timeStr: string): Date | null {
  if (!dateStr || !timeStr) return null;
  const [y, m, d] = dateStr.split("-").map(Number);
  const [hh, mm] = timeStr.split(":").map(Number);
  if (!y || !m || !d || Number.isNaN(hh) || Number.isNaN(mm)) return null;
  const dt = new Date(y, m - 1, d, hh, mm, 0, 0);
  return Number.isNaN(dt.getTime()) ? null : dt;
}

function formatRelative(target: Date): string {
  const diffMin = Math.round((target.getTime() - Date.now()) / 60000);
  if (diffMin < 1) return "now";
  if (diffMin < 60) return `in ${diffMin} min`;
  const hours = Math.round(diffMin / 60);
  if (hours < 24) return `in ${hours} hr${hours === 1 ? "" : "s"}`;
  const days = Math.round(hours / 24);
  return `in ${days} day${days === 1 ? "" : "s"}`;
}

function formatUtcOffset(date: Date): string {
  const offsetMin = -date.getTimezoneOffset();
  const sign = offsetMin >= 0 ? "+" : "-";
  const abs = Math.abs(offsetMin);
  return `UTC${sign}${pad2(Math.floor(abs / 60))}:${pad2(abs % 60)}`;
}

function buildPresets(): Array<{ label: string; getDate: () => Date }> {
  return [
    {
      label: "+1 hour",
      getDate: () => {
        const d = new Date(Date.now() + 60 * 60 * 1000);
        d.setMinutes(Math.ceil(d.getMinutes() / 5) * 5, 0, 0);
        return d;
      },
    },
    {
      label: "Tonight 7 PM",
      getDate: () => {
        const d = new Date();
        d.setHours(19, 0, 0, 0);
        if (d.getTime() <= Date.now() + 5 * 60 * 1000) d.setDate(d.getDate() + 1);
        return d;
      },
    },
    {
      label: "Tomorrow 9 AM",
      getDate: () => {
        const d = new Date();
        d.setDate(d.getDate() + 1);
        d.setHours(9, 0, 0, 0);
        return d;
      },
    },
    {
      label: "Tomorrow 6 PM",
      getDate: () => {
        const d = new Date();
        d.setDate(d.getDate() + 1);
        d.setHours(18, 0, 0, 0);
        return d;
      },
    },
    {
      label: "Next Monday 9 AM",
      getDate: () => {
        const d = new Date();
        const daysUntilMon = ((8 - d.getDay()) % 7) || 7;
        d.setDate(d.getDate() + daysUntilMon);
        d.setHours(9, 0, 0, 0);
        return d;
      },
    },
  ];
}

function privacyLabel(privacy: string | null | undefined): string {
  if (privacy === "public") return "Public";
  if (privacy === "unlisted") return "Unlisted";
  if (privacy === "scheduled") return "Scheduled";
  return "Private";
}

type TextField = "title" | "description" | "tags";

/** Rewrite one box with the AI, and bring back what was there. Nothing is saved until Save or Publish. */
function RewriteTools({ name, busy, disabled, canUndo, onRewrite, onUndo }: {
  name: string; busy: boolean; disabled: boolean; canUndo: boolean; onRewrite: () => void; onUndo: () => void;
}) {
  const style = "rounded-full border border-line bg-card px-2.5 py-0.5 text-xs hover:border-ink/40 disabled:opacity-40";
  return (
    <div className="!mt-1.5 flex gap-1.5">
      <button type="button" className={style} disabled={disabled} onClick={onRewrite}>{busy ? "Writing…" : `↻ New ${name}`}</button>
      {canUndo ? <button type="button" className={style} disabled={disabled} aria-label={`Bring back the previous ${name}`} onClick={onUndo}>↶ Undo</button> : null}
    </div>
  );
}

export function PublishPanel({
  episodeId,
  connected,
  onPublished,
  compact = false,
}: {
  episodeId: string;
  connected: boolean;
  onPublished?: () => void;
  compact?: boolean;
}) {
  const [settings, setSettings] = useState<PublishSettings | null>(null);
  const shownEpisode = useRef(episodeId);
  const [loading, setLoading] = useState(true);
  // Safe defaults until the channel's autopilot defaults load: schedule, never public.
  const [mode, setMode] = useState<Mode>("schedule");
  const [visibility, setVisibility] = useState<Visibility>("private");
  const [confirm, confirmDialog] = useConfirm();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState("");
  const [categoryId, setCategoryId] = useState("24");

  // Schedule state (defaults to tomorrow 6:00 PM local time)
  const [scheduleDate, setScheduleDate] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(18, 0, 0, 0);
    return toLocalDateInput(d);
  });
  const [scheduleTime, setScheduleTime] = useState("18:00");

  // Thumbnail preview
  const [thumbUrl, setThumbUrl] = useState("");
  const [thumbVersion, setThumbVersion] = useState(0);
  const [uploadingThumb, setUploadingThumb] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Live publish status
  const [status, setStatus] = useState<PublishStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [rewriting, setRewriting] = useState<"" | TextField>("");
  const [before, setBefore] = useState<{ title?: string; description?: string; tags?: string[] }>({});
  const [savingDraft, setSavingDraft] = useState(false);
  const [savedNotice, setSavedNotice] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  const timezoneName = useMemo(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || "Local";
    } catch {
      return "Local";
    }
  }, []);

  const presets = useMemo(() => buildPresets(), []);

  // Default visibility = the autopilot publish privacy; default time = the next free publish slot.
  useEffect(() => {
    let active = true;
    Promise.all([
      getAutomationSettings().then((view) => view.settings.publish_privacy).catch(() => "scheduled" as const),
      getNextSlot().then((row) => row.next_slot).catch(() => null),
    ]).then(([privacy, nextSlot]) => {
      if (!active) return;
      if (privacy === "scheduled" || !privacy) {
        setMode("schedule");
      } else {
        setMode("now");
        setVisibility(privacy);
      }
      if (nextSlot) {
        const slot = new Date(nextSlot);
        if (!Number.isNaN(slot.getTime()) && slot.getTime() > Date.now() + 5 * 60 * 1000) {
          setScheduleDate(toLocalDateInput(slot));
          setScheduleTime(toLocalTimeInput(slot));
        }
      }
    });
    return () => {
      active = false;
    };
  }, []);

  // Load episode publishing settings
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setSavedNotice("");
    setStatus(null);
    setBefore({});
    shownEpisode.current = episodeId;
    api<PublishSettings>(`/api/episodes/${episodeId}/publish/settings`)
      .then((data) => {
        if (!active) return;
        setSettings(data);
        setTitle(data.title || "");
        setDescription(data.description || "");
        setTags(data.tags || []);
        setCategoryId(data.category_id || "24");
        if (data.job) {
          setStatus({
            episode_id: episodeId,
            status: data.job.status,
            progress: data.job.progress ?? (data.job.status === "uploaded" ? 100 : 0),
            stage: data.job.stage ?? null,
            privacy: data.job.privacy,
            scheduled_for: data.job.scheduled_for,
            youtube_video_id: data.job.youtube_video_id,
            youtube_url: data.job.youtube_url,
            error: data.job.error,
            detail: data.job.detail,
          });
        } else if (data.youtube_video_id) {
          setStatus({
            episode_id: episodeId,
            status: "uploaded",
            progress: 100,
            stage: "Published to YouTube",
            privacy: data.state === "public" ? "public" : data.state === "unlisted" ? "unlisted" : data.state === "scheduled" ? "scheduled" : "private",
            scheduled_for: null,
            youtube_video_id: data.youtube_video_id,
            youtube_url: data.youtube_url,
            error: null,
            detail: null,
          });
        }
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Could not load publishing settings");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [episodeId]);

  // Load thumbnail blob preview
  useEffect(() => {
    setThumbUrl("");
    if (!settings?.has_thumbnail) return;
    const controller = new AbortController();
    let objectUrl = "";
    mediaBlob(episodeId, "thumbnail", controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob);
        setThumbUrl(objectUrl);
      })
      .catch(() => {
        /* ignore missing thumbnail preview */
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [episodeId, settings?.has_thumbnail, thumbVersion]);

  // Live upload status via WebSockets (with REST resync on reconnect)
  const isUploading = status?.status === "uploading";
  const resyncStatus = useCallback(async () => {
    try {
      const next = await api<PublishStatus>(`/api/episodes/${episodeId}/publish/status`);
      setStatus(next);
      if (next.status === "uploaded") {
        onPublished?.();
      } else if (next.status === "failed") {
        setError(next.error || "YouTube upload failed");
      }
    } catch {
      /* ignore transient resync errors */
    }
  }, [episodeId, onPublished]);

  usePublishUpdates({
    episodeId,
    onStatus: (next) => {
      setStatus(next);
    },
    onCompleted: () => {
      setError("");
      onPublished?.();
    },
    onFailed: (payload) => {
      setError(payload.status.error || "YouTube upload failed");
    },
    onResync: () => {
      void resyncStatus();
    },
  });

  const parsedSchedule = useMemo(() => parseLocalDateTime(scheduleDate, scheduleTime), [scheduleDate, scheduleTime]);
  const scheduleError = useMemo(() => {
    if (mode !== "schedule") return "";
    if (!parsedSchedule) return "Select both a date and a time.";
    if (parsedSchedule.getTime() <= Date.now() + 5 * 60 * 1000) {
      return "Choose a time at least 5 minutes in the future.";
    }
    return "";
  }, [mode, parsedSchedule]);

  const titleError = !title.trim() ? "Title is required." : title.trim().length > 100 ? "Title must be 100 characters or fewer." : "";
  const isPublished = status?.status === "uploaded" && Boolean(status.youtube_video_id);
  const canSubmit = connected && !isUploading && !submitting && !titleError && !scheduleError && Boolean(settings?.has_video);

  function addTagsFromText(raw: string) {
    const pieces = raw
      .split(",")
      .map((s) => s.trim().replace(/^#+/, "").slice(0, 30))
      .filter(Boolean);
    if (!pieces.length) return;
    setTags((prev) => {
      const seen = new Set(prev.map((t) => t.toLowerCase()));
      const next = [...prev];
      for (const p of pieces) {
        if (next.length >= 15) break;
        if (!seen.has(p.toLowerCase())) {
          seen.add(p.toLowerCase());
          next.push(p);
        }
      }
      return next;
    });
    setTagInput("");
  }

  function removeTag(tag: string) {
    setTags((prev) => prev.filter((item) => item !== tag));
  }

  async function handleThumbnailUpload(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setError("Thumbnail must be 2 MB or smaller.");
      return;
    }
    setError("");
    setUploadingThumb(true);
    try {
      const form = new FormData();
      form.append("file", file);
      await api(`/api/episodes/${episodeId}/thumbnail`, { method: "POST", body: form });
      setSettings((prev) => (prev ? { ...prev, has_thumbnail: true } : prev));
      setThumbVersion((v) => v + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not upload thumbnail");
    } finally {
      setUploadingThumb(false);
    }
  }

  async function sendThumbnail() {
    setError("");
    setSavedNotice("");
    setUploadingThumb(true);
    try {
      await api(`/api/episodes/${episodeId}/thumbnail/youtube`, { method: "POST" });
      setSavedNotice("The thumbnail on YouTube is replaced. YouTube can take a few minutes to show it.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not replace the thumbnail on YouTube");
    } finally {
      setUploadingThumb(false);
    }
  }

  async function rewrite(what: TextField) {
    setRewriting(what);
    setError("");
    try {
      const fresh = await api<{ title?: string; description?: string; tags?: string[] }>(`/api/episodes/${episodeId}/publish/suggest`, {
        method: "POST",
        body: JSON.stringify({ what, title: title.slice(0, 200), description, tags }),
      });
      if (shownEpisode.current !== episodeId) return;
      setBefore((now) => ({ ...now, [what]: what === "title" ? title : what === "description" ? description : tags }));
      if (fresh.title) setTitle(fresh.title);
      if (fresh.description) setDescription(fresh.description);
      if (fresh.tags) setTags(fresh.tags);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not write that");
    } finally {
      setRewriting("");
    }
  }

  function undoRewrite(what: TextField) {
    if (what === "title" && before.title !== undefined) setTitle(before.title);
    if (what === "description" && before.description !== undefined) setDescription(before.description);
    if (what === "tags" && before.tags) setTags(before.tags);
    setBefore((now) => ({ ...now, [what]: undefined }));
  }

  async function saveDraftSettings() {
    if (titleError) return;
    setSavingDraft(true);
    setError("");
    setSavedNotice("");
    try {
      const updated = await api<PublishSettings>(`/api/episodes/${episodeId}/publish/settings`, {
        method: "PATCH",
        body: JSON.stringify({
          title: title.trim(),
          description: description.trim(),
          tags,
          category_id: categoryId,
        }),
      });
      setSettings(updated);
      setTags(updated.tags);
      setSavedNotice("Publishing settings saved.");
      setTimeout(() => setSavedNotice(""), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings");
    } finally {
      setSavingDraft(false);
    }
  }

  async function handlePublish() {
    if (!canSubmit) return;
    if (mode === "now" && visibility === "public") {
      const ok = await confirm({
        title: "Publish publicly now?",
        message: "The video goes live on your channel immediately and everyone can see it.",
        confirmLabel: "Publish publicly",
        tone: "danger",
      });
      if (!ok) return;
    }
    setError("");
    setSavedNotice("");
    setSubmitting(true);
    const privacy = mode === "schedule" ? "scheduled" : visibility;
    const publishAt = mode === "schedule" && parsedSchedule ? parsedSchedule.toISOString() : null;
    try {
      const job = await api<{
        status: string;
        privacy: string;
        scheduled_for: string | null;
        youtube_video_id: string | null;
        youtube_url: string | null;
        error: string | null;
        detail: string | null;
        progress?: number;
        stage?: string | null;
      }>(`/api/episodes/${episodeId}/publish`, {
        method: "POST",
        body: JSON.stringify({
          privacy,
          publish_at: publishAt,
          title: title.trim(),
          description: description.trim(),
          tags,
          category_id: categoryId,
          async_upload: true,
        }),
      });
      setStatus({
        episode_id: episodeId,
        status: job.status,
        progress: job.progress ?? (job.status === "uploaded" ? 100 : 8),
        stage: job.stage ?? (job.status === "uploaded" ? "Published to YouTube" : "Starting upload…"),
        privacy: job.privacy,
        scheduled_for: job.scheduled_for,
        youtube_video_id: job.youtube_video_id,
        youtube_url: job.youtube_url,
        error: job.error,
        detail: job.detail,
      });
      if (job.status === "uploaded") {
        onPublished?.();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  }

  function copyYoutubeUrl(url: string) {
    navigator.clipboard?.writeText(url).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  }

  if (loading) {
    return (
      <div className="desk-card p-5 text-sm text-muted" role="status">
        Loading publishing studio…
      </div>
    );
  }

  if (!settings) {
    return error ? <Banner tone="bad">{error}</Banner> : null;
  }

  const youtubeUrl = status?.youtube_url || (status?.youtube_video_id ? `https://www.youtube.com/watch?v=${status.youtube_video_id}` : null);
  const shortsUrl = status?.youtube_video_id ? `https://youtube.com/shorts/${status.youtube_video_id}` : null;

  return (
    <section className="desk-card p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">YouTube Distribution</p>
          <h2 className="font-display text-2xl sm:text-3xl">
            {isPublished ? "Published to YouTube" : "Publish or Schedule Video"}
          </h2>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {connected ? (
            <StatusBadge tone="good">YouTube Connected</StatusBadge>
          ) : (
            <Link href="/settings" className="rounded-full border border-warn/40 bg-[#fff6e8] px-3 py-1 text-xs font-medium text-warn">
              Connect YouTube in Settings →
            </Link>
          )}
          {settings.duration_seconds ? <StatusBadge>{settings.duration_seconds.toFixed(1)}s</StatusBadge> : null}
        </div>
      </div>

      {error ? (
        <div className="mt-4">
          <Banner tone="bad">{error}</Banner>
        </div>
      ) : null}
      {savedNotice ? (
        <div className="mt-4">
          <Banner tone="good">{savedNotice}</Banner>
        </div>
      ) : null}

      {/* Real-time Upload Progress */}
      {isUploading ? (
        <div className="mt-5 rounded-2xl border border-accent/30 bg-accent/5 p-5" role="status" aria-live="polite">
          <div className="flex items-center justify-between gap-2 text-sm font-semibold">
            <span>{status?.stage || "Uploading to YouTube…"}</span>
            <span className="tabular-nums text-accent">{Math.max(5, Math.min(100, status?.progress ?? 10))}%</span>
          </div>
          <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-black/10">
            <div
              className="h-full rounded-full bg-accent transition-all duration-300"
              style={{ width: `${Math.max(5, Math.min(100, status?.progress ?? 10))}%` }}
            />
          </div>
          <p className="mt-2.5 text-xs text-muted">
            Uploading directly to your connected YouTube channel. You can stay on this page while the upload completes.
          </p>
        </div>
      ) : null}

      {/* Publishing Confirmation Card */}
      {isPublished && youtubeUrl ? (
        <div className="mt-5 rounded-2xl border border-good/30 bg-[#eef8f2] p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge tone="good">
                  {status?.privacy === "scheduled" ? "Scheduled on YouTube" : `Published · ${privacyLabel(status?.privacy)}`}
                </StatusBadge>
                {status?.scheduled_for ? (
                  <span className="text-xs text-good">
                    Goes live {new Date(status.scheduled_for).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                  </span>
                ) : null}
              </div>
              <p className="mt-2 text-base font-semibold text-ink">{title || settings.title}</p>
              <a
                href={youtubeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-1 inline-block break-all text-sm font-medium text-good underline"
              >
                {youtubeUrl}
              </a>
              {shortsUrl ? (
                <p className="mt-0.5 text-xs text-muted">
                  Shorts link:{" "}
                  <a href={shortsUrl} target="_blank" rel="noopener noreferrer" className="underline">
                    {shortsUrl}
                  </a>
                </p>
              ) : null}
            </div>
            <div className="flex flex-wrap gap-2">
              <a
                href={youtubeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white transition hover:opacity-90"
              >
                Open on YouTube ↗
              </a>
              <GhostButton type="button" onClick={() => copyYoutubeUrl(youtubeUrl)}>
                {copied ? "Copied!" : "Copy URL"}
              </GhostButton>
              {settings.has_thumbnail ? (
                <GhostButton type="button" disabled={uploadingThumb} onClick={() => void sendThumbnail()}>
                  {uploadingThumb ? "Sending…" : "Send thumbnail to YouTube"}
                </GhostButton>
              ) : null}
            </div>
          </div>
          {status?.detail ? (
            <p className="mt-3 rounded-xl border border-warn/30 bg-[#fff6e8] px-3 py-2 text-xs text-warn">
              {status.detail}
            </p>
          ) : null}
        </div>
      ) : null}

      {/* Main Publishing Form (hidden once already published) */}
      {!isPublished ? (
        <div className="mt-5 space-y-6">
          {/* Step A: Choose Publish Mode */}
          <div>
            <p className="mb-2 text-xs font-semibold uppercase tracking-[0.14em] text-muted">1. Choose Publishing Mode</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <button
                type="button"
                disabled={isUploading}
                onClick={() => setMode("now")}
                className={`rounded-2xl border p-4 text-left transition ${
                  mode === "now"
                    ? "border-accent bg-accent/10 shadow-sm"
                    : "border-line bg-white/60 hover:border-ink/40"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-ink">Publish Now</span>
                  <span
                    className={`h-4 w-4 rounded-full border-2 ${
                      mode === "now" ? "border-accent bg-accent" : "border-line bg-transparent"
                    }`}
                  />
                </div>
                <p className="mt-1 text-xs text-muted">
                  Upload and publish directly to your YouTube channel right away.
                </p>
              </button>

              <button
                type="button"
                disabled={isUploading}
                onClick={() => setMode("schedule")}
                className={`rounded-2xl border p-4 text-left transition ${
                  mode === "schedule"
                    ? "border-accent bg-accent/10 shadow-sm"
                    : "border-line bg-white/60 hover:border-ink/40"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-ink">Schedule for Later</span>
                  <span
                    className={`h-4 w-4 rounded-full border-2 ${
                      mode === "schedule" ? "border-accent bg-accent" : "border-line bg-transparent"
                    }`}
                  />
                </div>
                <p className="mt-1 text-xs text-muted">
                  Upload now as private and automatically go public at a chosen date &amp; time.
                </p>
              </button>
            </div>
          </div>

          {/* Step B: Visibility (Publish Now) OR Date & Time Picker (Schedule) */}
          {mode === "now" ? (
            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-[0.14em] text-muted">2. Visibility</p>
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                {VISIBILITY_OPTIONS.map((opt) => {
                  const active = visibility === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      disabled={isUploading}
                      onClick={() => setVisibility(opt.value)}
                      className={`rounded-xl border px-3.5 py-3 text-left transition ${
                        active ? "border-accent bg-accent/10" : "border-line bg-white/60 hover:border-ink/40"
                      }`}
                    >
                      <p className="text-sm font-semibold text-ink">{opt.label}</p>
                      <p className="mt-0.5 text-xs text-muted">{opt.hint}</p>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="rounded-2xl border border-line bg-white/60 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">2. Schedule Date &amp; Time</p>
                <span className="rounded-full border border-line bg-card px-2.5 py-0.5 text-[11px] text-muted">
                  {timezoneName} ({formatUtcOffset(parsedSchedule || new Date())})
                </span>
              </div>

              {/* Quick Presets */}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {presets.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    disabled={isUploading}
                    onClick={() => {
                      const d = preset.getDate();
                      setScheduleDate(toLocalDateInput(d));
                      setScheduleTime(toLocalTimeInput(d));
                    }}
                    className="rounded-full border border-line bg-card px-3 py-1 text-xs font-medium text-ink transition hover:border-accent hover:text-accent"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>

              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block text-xs font-medium text-muted">
                  Publish Date
                  <input
                    type="date"
                    className="field mt-1 text-sm"
                    min={toLocalDateInput(new Date())}
                    value={scheduleDate}
                    disabled={isUploading}
                    onChange={(e) => setScheduleDate(e.target.value)}
                  />
                </label>
                <label className="block text-xs font-medium text-muted">
                  Publish Time
                  <input
                    type="time"
                    className="field mt-1 text-sm"
                    value={scheduleTime}
                    disabled={isUploading}
                    onChange={(e) => setScheduleTime(e.target.value)}
                  />
                </label>
              </div>

              {scheduleError ? (
                <p className="mt-2.5 text-xs font-medium text-bad">{scheduleError}</p>
              ) : parsedSchedule ? (
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-good/25 bg-[#eef8f2] px-3 py-2 text-xs text-good">
                  <span>
                    Will publish publicly on{" "}
                    <strong>
                      {parsedSchedule.toLocaleString(undefined, {
                        weekday: "short",
                        month: "short",
                        day: "numeric",
                        year: "numeric",
                        hour: "numeric",
                        minute: "2-digit",
                      })}
                    </strong>
                  </span>
                  <span className="font-semibold">{formatRelative(parsedSchedule)}</span>
                </div>
              ) : null}
            </div>
          )}

          {/* Step C: Publishing Settings */}
          <div className="space-y-4 border-t border-line pt-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">3. Video Details &amp; Thumbnail</p>
              <GhostButton type="button" onClick={saveDraftSettings} disabled={savingDraft || isUploading || Boolean(titleError)}>
                {savingDraft ? "Saving…" : "Save draft details"}
              </GhostButton>
            </div>

            <div className={compact ? "space-y-4" : "grid gap-5 lg:grid-cols-[1fr_220px]"}>
              <div className="space-y-4">
                {/* Title */}
                <label className="block text-sm font-medium">
                  <div className="flex items-center justify-between">
                    <span>Title</span>
                    <span className={`text-xs ${title.trim().length > 100 ? "text-bad" : "text-muted"}`}>
                      {title.trim().length} / 100
                    </span>
                  </div>
                  <input
                    className="field mt-1"
                    type="text"
                    maxLength={100}
                    value={title}
                    disabled={isUploading}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Enter a compelling YouTube title"
                  />
                  {titleError ? <span className="mt-1 block text-xs text-bad">{titleError}</span> : null}
                </label>
                <RewriteTools name="title" busy={rewriting === "title"} disabled={Boolean(rewriting) || isUploading || Boolean(settings.youtube_video_id)}
                      canUndo={before.title !== undefined} onRewrite={() => rewrite("title")} onUndo={() => undoRewrite("title")} />

                {/* Description */}
                <label className="block text-sm font-medium">
                  <div className="flex items-center justify-between">
                    <span>Description</span>
                    <span className="text-xs text-muted">{description.length} / 5000</span>
                  </div>
                  <textarea
                    className="field mt-1 min-h-[104px] resize-y"
                    maxLength={5000}
                    value={description}
                    disabled={isUploading}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Describe your video, include hashtags or call-to-action…"
                  />
                </label>
                <RewriteTools name="description" busy={rewriting === "description"} disabled={Boolean(rewriting) || isUploading || Boolean(settings.youtube_video_id)}
                      canUndo={before.description !== undefined} onRewrite={() => rewrite("description")} onUndo={() => undoRewrite("description")} />

                {/* Category + Audience */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="block text-sm font-medium">
                    Category
                    <select
                      className="field mt-1"
                      value={categoryId}
                      disabled={isUploading}
                      onChange={(e) => setCategoryId(e.target.value)}
                    >
                      {settings.categories.map((cat) => (
                        <option key={cat.id} value={cat.id}>
                          {cat.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="rounded-xl border border-line bg-white/60 px-3.5 py-2.5 text-xs">
                    <p className="font-semibold text-ink">Audience</p>
                    <p className="mt-0.5 text-muted">
                      {settings.made_for_kids ? "Made for Kids" : "Not made for kids (General audience)"}
                    </p>
                    {settings.made_for_kids_reason ? (
                      <p className="mt-0.5 text-muted">
                        {settings.made_for_kids_reason}
                        {settings.made_for_kids ? " Comments and notifications will be off on YouTube." : ""}
                      </p>
                    ) : null}
                  </div>
                </div>

                {/* Tags */}
                <div>
                  <div className="flex items-center justify-between text-sm font-medium">
                    <span>Tags</span>
                    <span className="text-xs text-muted">{tags.length} / 15</span>
                  </div>
                  <RewriteTools name="tags" busy={rewriting === "tags"} disabled={Boolean(rewriting) || isUploading || Boolean(settings.youtube_video_id)}
                      canUndo={before.tags !== undefined} onRewrite={() => rewrite("tags")} onUndo={() => undoRewrite("tags")} />
                  <div className="mt-1 rounded-xl border border-line bg-[#fffdf8] p-2.5">
                    <div className="flex flex-wrap gap-1.5">
                      {tags.map((tag) => (
                        <span
                          key={tag}
                          className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2.5 py-0.5 text-xs font-medium text-ink"
                        >
                          #{tag}
                          <button
                            type="button"
                            disabled={isUploading}
                            onClick={() => removeTag(tag)}
                            aria-label={`Remove tag ${tag}`}
                            className="ml-0.5 text-muted hover:text-bad"
                          >
                            ×
                          </button>
                        </span>
                      ))}
                      {tags.length < 15 ? (
                        <input
                          type="text"
                          value={tagInput}
                          disabled={isUploading}
                          onChange={(e) => setTagInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === ",") {
                              e.preventDefault();
                              addTagsFromText(tagInput);
                            } else if (e.key === "Backspace" && !tagInput && tags.length > 0) {
                              removeTag(tags[tags.length - 1]);
                            }
                          }}
                          onBlur={() => {
                            if (tagInput.trim()) addTagsFromText(tagInput);
                          }}
                          placeholder={tags.length === 0 ? "Type a tag and press Enter…" : "Add tag…"}
                          className="min-w-[120px] flex-1 bg-transparent px-1 py-0.5 text-sm outline-none"
                        />
                      ) : null}
                    </div>
                  </div>
                </div>
              </div>

              {/* Thumbnail Card */}
              <div className="space-y-2.5">
                <p className="text-sm font-medium">Thumbnail</p>
                <div className="overflow-hidden rounded-2xl border border-line bg-ink">
                  {thumbUrl ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={thumbUrl} alt="Video thumbnail preview" className="aspect-video w-full object-cover" />
                  ) : (
                    <div className="grid aspect-video place-items-center p-4 text-center text-xs text-[#d7cbb8]">
                      No thumbnail yet
                    </div>
                  )}
                </div>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="hidden"
                  onChange={handleThumbnailUpload}
                />
                <GhostButton
                  type="button"
                  className="w-full text-center text-xs"
                  disabled={uploadingThumb || isUploading}
                  onClick={() => fileInputRef.current?.click()}
                >
                  {uploadingThumb ? "Uploading…" : thumbUrl ? "Replace thumbnail" : "Upload thumbnail"}
                </GhostButton>
                <p className="text-[11px] text-muted">JPG, PNG, or WebP · max 2 MB.</p>
              </div>
            </div>
          </div>

          {/* Primary Action Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <div className="text-xs text-muted">
              {!connected ? (
                <span>Connect YouTube in Settings before publishing.</span>
              ) : mode === "now" ? (
                <span>
                  Ready to upload and publish immediately as <strong>{privacyLabel(visibility)}</strong>.
                </span>
              ) : parsedSchedule && !scheduleError ? (
                <span>
                  Will upload now and publish automatically on{" "}
                  <strong>{parsedSchedule.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</strong>.
                </span>
              ) : (
                <span>Select a valid future date &amp; time to schedule.</span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {status?.status === "failed" ? (
                <StatusBadge tone="bad">Last attempt failed — ready to retry</StatusBadge>
              ) : status?.status === "waiting_limit" ? (
                <StatusBadge tone="warn">YouTube&apos;s daily upload limit — retries automatically</StatusBadge>
              ) : null}
              <PrimaryButton type="button" onClick={handlePublish} disabled={!canSubmit}>
                {submitting || isUploading
                  ? "Uploading…"
                  : mode === "now"
                    ? `Publish Now (${privacyLabel(visibility)})`
                    : "Schedule Video"}
              </PrimaryButton>
            </div>
          </div>
        </div>
      ) : null}
      {confirmDialog}
    </section>
  );
}
