"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { ConfirmOptions } from "@/components/ConfirmDialog";
import { GhostButton, PrimaryButton, StatusBadge } from "@/components/Shell";
import { flagLabel } from "@/components/content";
import { StoryboardStrip } from "@/components/storyboard";
import {
  api,
  approveScript,
  approveStory,
  bulkTopics,
  FactReview,
  InboxItem,
  mediaBlob,
  PublishPrivacy,
  releaseEpisode,
  renderScript,
  resolveAlert,
  discardEpisode,
  sendEpisodeBack,
  startMetaOAuth,
  startYoutubeOAuth,
} from "@/lib/api";
import { plainError, formatIST, fromISTInput, privacyLabel, toISTInput, Tone } from "@/lib/labels";

export type InboxActions = {
  /** Run an action for an item; shows errors and reloads the inbox afterwards. */
  run: (item: InboxItem, label: string, task: () => Promise<string | void>) => Promise<void>;
  confirm: (options: ConfirmOptions) => Promise<boolean>;
  busy: (itemId: string) => boolean;
  nextSlot: string | null;
  defaultPrivacy: PublishPrivacy;
};

type ItemOf<T extends InboxItem["type"]> = Extract<InboxItem, { type: T }>;

const SEVERITY_TONE: Record<InboxItem["severity"], Tone> = {
  error: "bad",
  warning: "warn",
  action: "accent",
  info: "neutral",
};

const TYPE_LABEL: Record<InboxItem["type"], string> = {
  alert: "Alert",
  review_video: "Video ready",
  approve_script: "Script to approve",
  approve_story: "Story to approve",
  triage_topics: "New ideas",
  failed_render: "Render failed",
  failed_upload: "Upload failed",
  failed_draft: "Draft failed",
  empty_slots: "Empty slots",
};

const BIG = "w-full justify-center py-3 text-base sm:w-auto sm:py-2 sm:text-sm";

function CardShell({
  item,
  children,
  aside,
}: {
  item: InboxItem;
  children: React.ReactNode;
  aside?: React.ReactNode;
}) {
  return (
    <article className={`desk-card overflow-hidden ${item.severity === "error" ? "border-bad/40" : ""}`}>
      <div className={aside ? "grid gap-0 sm:grid-cols-[220px_1fr]" : ""}>
        {aside}
        <div className="min-w-0 p-4 sm:p-5">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge tone={SEVERITY_TONE[item.severity]}>{TYPE_LABEL[item.type]}</StatusBadge>
            {item.created_at ? <span className="text-xs text-muted">{formatIST(item.created_at)}</span> : null}
          </div>
          <h3 className="mt-1.5 text-lg font-semibold leading-snug">
            {item.link ? (
              <Link className="hover:underline" href={item.link}>
                {item.title}
              </Link>
            ) : (
              item.title
            )}
          </h3>
          {children}
        </div>
      </div>
    </article>
  );
}

export function InboxCard({ item, actions }: { item: InboxItem; actions: InboxActions }) {
  switch (item.type) {
    case "review_video":
      return <ReviewVideoCard item={item} actions={actions} />;
    case "approve_script":
      return <ApproveScriptCard item={item} actions={actions} />;
    case "approve_story":
      return <ApproveStoryCard item={item} actions={actions} />;
    case "triage_topics":
      return <TriageTopicsCard item={item} actions={actions} />;
    case "failed_render":
      return <FailedRenderCard item={item} actions={actions} />;
    case "failed_upload":
      return <FailedUploadCard item={item} actions={actions} />;
    case "failed_draft":
      return <FailedDraftCard item={item} />;
    case "empty_slots":
      return <EmptySlotsCard item={item} />;
    case "alert":
      return <AlertCard item={item} actions={actions} />;
    default:
      return null;
  }
}

/* ------------------------------------------------------------------ review video */

function LazyVideo({ episodeId, hasVideo }: { episodeId: string; hasVideo: boolean }) {
  const holder = useRef<HTMLDivElement | null>(null);
  const [visible, setVisible] = useState(false);
  const [url, setUrl] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const node = holder.current;
    if (!node || visible) return;
    if (typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "200px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!visible || !hasVideo) return;
    const controller = new AbortController();
    let objectUrl = "";
    mediaBlob(episodeId, "video", controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [episodeId, hasVideo, visible]);

  return (
    <div ref={holder} className="bg-ink p-3 sm:p-0">
      <div className="mx-auto aspect-[9/16] w-full max-w-[220px] overflow-hidden rounded-xl sm:max-w-none sm:rounded-none">
        {url ? (
          <video className="h-full w-full bg-black object-contain" controls playsInline preload="metadata" src={url} />
        ) : (
          <div className="grid h-full place-items-center p-4 text-center text-xs text-[#d7cbb8]">
            {!hasVideo ? "No video file" : failed ? "Could not load the preview" : "Loading preview…"}
          </div>
        )}
      </div>
    </div>
  );
}

function verdictTone(verdict: string): Tone {
  const v = verdict.toLowerCase();
  if (/(support|verif|true|correct|ok|pass)/.test(v)) return "good";
  if (/(false|wrong|contradict|refut|unsupported|incorrect)/.test(v)) return "bad";
  return "warn";
}

function FactList({ claims, review }: { claims: string[]; review: FactReview | null }) {
  if (!claims.length && !review?.claims?.length) return null;
  const needsReview = review?.status === "needs_review";
  const statusText: Record<string, string> = {
    verified: "Facts checked by AI",
    needs_review: "Some facts need you",
    not_needed: "No fact check needed",
    approved_by_operator: "Facts approved by you",
  };
  const rows = review?.claims?.length ? review.claims : claims.map((claim) => ({ claim, verdict: "", note: "" }));
  return (
    <div className={`mt-3 rounded-2xl border p-3 ${needsReview ? "border-warn/40 bg-[#fff6e8]" : "border-line bg-black/[0.02]"}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Fact claims</p>
        {review ? (
          <StatusBadge tone={needsReview ? "warn" : review.status === "verified" || review.status === "approved_by_operator" ? "good" : "neutral"}>
            {statusText[review.status] || review.status}
          </StatusBadge>
        ) : (
          <StatusBadge>Not checked</StatusBadge>
        )}
      </div>
      <ul className="mt-2 space-y-1.5 text-sm">
        {rows.map((row, index) => (
          <li key={`${row.claim}-${index}`} className="flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between sm:gap-3">
            <span className="min-w-0">
              {row.claim}
              {row.note ? <span className="block text-xs text-muted">{row.note}</span> : null}
            </span>
            {row.verdict ? (
              <span className="shrink-0">
                <StatusBadge tone={verdictTone(row.verdict)}>{row.verdict.replace(/_/g, " ")}</StatusBadge>
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

const PRIVACY_CHOICES: PublishPrivacy[] = ["scheduled", "public", "unlisted", "private"];

function ReleaseForm({
  defaultPrivacy,
  nextSlot,
  disabled,
  onSubmit,
  onCancel,
}: {
  defaultPrivacy: PublishPrivacy;
  nextSlot: string | null;
  disabled: boolean;
  onSubmit: (privacy: PublishPrivacy, publishAt: string | null) => void;
  onCancel: () => void;
}) {
  const [privacy, setPrivacy] = useState<PublishPrivacy>(defaultPrivacy);
  const [when, setWhen] = useState(() => toISTInput(nextSlot));
  const publishAt = privacy === "scheduled" ? fromISTInput(when) : null;
  const tooSoon = privacy === "scheduled" && (!publishAt || Date.parse(publishAt) < Date.now() + 5 * 60 * 1000);

  return (
    <form
      className="mt-3 grid grid-cols-1 gap-3 rounded-2xl border border-line bg-black/[0.02] p-3 sm:grid-cols-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!tooSoon) onSubmit(privacy, publishAt);
      }}
    >
      <label className="block text-xs uppercase tracking-wide text-muted">
        Visibility
        <select className="field mt-1 text-sm normal-case" value={privacy} onChange={(e) => setPrivacy(e.target.value as PublishPrivacy)}>
          {PRIVACY_CHOICES.map((choice) => (
            <option key={choice} value={choice}>
              {privacyLabel(choice)}
            </option>
          ))}
        </select>
      </label>
      {privacy === "scheduled" ? (
        <label className="block text-xs uppercase tracking-wide text-muted">
          Goes public at (IST)
          <input type="datetime-local" className="field mt-1 text-sm" value={when} onChange={(e) => setWhen(e.target.value)} />
          {tooSoon ? <span className="mt-1 block normal-case text-bad">Pick a time at least 5 minutes ahead.</span> : null}
        </label>
      ) : (
        <p className="self-end text-xs text-muted">
          {privacy === "public" ? "Uploads and goes live immediately." : `Uploads now as ${privacyLabel(privacy).toLowerCase()}.`}
        </p>
      )}
      <div className="flex flex-col gap-2 sm:col-span-2 sm:flex-row">
        <PrimaryButton type="submit" disabled={disabled || tooSoon} className={BIG}>
          {privacy === "scheduled" ? "Schedule" : privacy === "public" ? "Publish now" : "Upload"}
        </PrimaryButton>
        <GhostButton type="button" onClick={onCancel} className={BIG}>
          Cancel
        </GhostButton>
      </div>
    </form>
  );
}

function releasedMessage(title: string, job: { scheduled_for: string | null; privacy: string }) {
  if (job.scheduled_for) return `“${title}” scheduled for ${formatIST(job.scheduled_for)}.`;
  return `“${title}” is uploading as ${privacyLabel(job.privacy).toLowerCase()}.`;
}

function ReviewVideoCard({ item, actions }: { item: ItemOf<"review_video">; actions: InboxActions }) {
  const { meta } = item;
  const episodeId = item.entity_id || meta.episode.id;
  const [picking, setPicking] = useState(false);
  const busy = actions.busy(item.id);
  const held = item.detail && item.detail !== "Ready to publish";

  async function approve() {
    await actions.run(item, "Approve & schedule", async () => releasedMessage(item.title, await releaseEpisode(episodeId)));
  }

  async function release(privacy: PublishPrivacy, publishAt: string | null) {
    if (privacy === "public") {
      const ok = await actions.confirm({
        title: "Publish publicly now?",
        message: "The video goes live on your channel immediately. You can't undo this from here.",
        confirmLabel: "Publish publicly",
        tone: "danger",
      });
      if (!ok) return;
    }
    await actions.run(item, "Release", async () => {
      const job = await releaseEpisode(episodeId, publishAt ? { privacy, publish_at: publishAt } : { privacy });
      setPicking(false);
      return releasedMessage(item.title, job);
    });
  }

  async function sendBack() {
    const ok = await actions.confirm({
      title: "Send this video back?",
      message: "The script reopens for edits. The video is rendered again after you approve the script.",
      confirmLabel: "Send back",
      tone: "danger",
    });
    if (!ok) return;
    await actions.run(item, "Send back", async () => {
      await sendEpisodeBack(episodeId);
      return `“${item.title}” sent back to its script.`;
    });
  }

  async function discard() {
    const ok = await actions.confirm({
      title: "Discard this video?",
      message: "The video, its script and its story are closed and it is never uploaded. The idea can get a new story.",
      confirmLabel: "Discard",
      tone: "danger",
    });
    if (!ok) return;
    await actions.run(item, "Discard", async () => {
      await discardEpisode(episodeId);
      return `“${item.title}” discarded.`;
    });
  }

  return (
    <CardShell item={item} aside={<LazyVideo episodeId={episodeId} hasVideo={meta.episode.has_video} />}>
      <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
        {meta.language ? <StatusBadge>{meta.language === "hi" ? "Hindi" : meta.language === "en" ? "English" : meta.language}</StatusBadge> : null}
        {meta.episode.duration_seconds ? <span>{meta.episode.duration_seconds.toFixed(1)}s</span> : null}
      </div>
      {meta.hook ? <p className="mt-2 text-sm italic text-ink/80">“{meta.hook}”</p> : null}
      {held ? (
        <p className="mt-2 rounded-xl border border-warn/30 bg-[#fff6e8] px-3 py-2 text-sm text-warn">
          <span className="font-semibold">Held: </span>
          {plainError(item.detail)}
        </p>
      ) : null}
      {meta.qc_warnings.length ? (
        <ul className="mt-2 list-disc pl-5 text-xs text-warn">
          {meta.qc_warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}
      <FactList claims={meta.fact_claims} review={meta.fact_review} />
      {meta.spoken_lines.length ? (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-muted">
            Spoken lines ({meta.spoken_lines.length})
          </summary>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-ink/80">
            {meta.spoken_lines.filter(Boolean).map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ol>
        </details>
      ) : null}

      {picking ? (
        <ReleaseForm
          defaultPrivacy={actions.defaultPrivacy}
          nextSlot={actions.nextSlot}
          disabled={busy}
          onSubmit={release}
          onCancel={() => setPicking(false)}
        />
      ) : null}

      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
        <PrimaryButton onClick={approve} disabled={busy} className={BIG}>
          {busy ? "Working…" : "Approve & schedule"}
        </PrimaryButton>
        <GhostButton onClick={sendBack} disabled={busy} className={BIG}>
          Send back
        </GhostButton>
        <GhostButton onClick={discard} disabled={busy} className={BIG}>
          Discard
        </GhostButton>
        <div className="flex items-center justify-center gap-4 pt-1 text-sm sm:pt-0">
          {!picking ? (
            <button type="button" className="underline" onClick={() => setPicking(true)} disabled={busy}>
              Pick time / privacy
            </button>
          ) : null}
          <Link className="underline" href={item.link || `/production/${episodeId}`}>
            Details
          </Link>
        </div>
      </div>
      {actions.nextSlot && !picking ? (
        <p className="mt-2 text-center text-xs text-muted sm:text-left">
          Next free slot: {formatIST(actions.nextSlot)} · {privacyLabel(actions.defaultPrivacy).toLowerCase()}
        </p>
      ) : null}
    </CardShell>
  );
}

/* ------------------------------------------------------------------ approvals */

function ApproveScriptCard({ item, actions }: { item: ItemOf<"approve_script">; actions: InboxActions }) {
  const [checked, setChecked] = useState(false);
  const busy = actions.busy(item.id);
  const claims = item.meta.fact_claims || [];
  const scriptId = item.entity_id || "";

  return (
    <CardShell item={item}>
      <p className="mt-1 text-sm text-muted">{plainError(item.detail)}</p>
      {scriptId ? <StoryboardStrip scriptId={scriptId} /> : null}
      {claims.length ? (
        <div className="mt-3 rounded-2xl border border-line bg-black/[0.02] p-3 text-sm">
          <ul className="list-disc space-y-1 pl-5">
            {claims.map((claim) => (
              <li key={claim}>{claim}</li>
            ))}
          </ul>
          <label className="mt-2 flex items-start gap-2 font-medium">
            <input type="checkbox" className="mt-1" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
            I checked these facts
          </label>
        </div>
      ) : null}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
        <PrimaryButton
          className={BIG}
          disabled={busy || (claims.length > 0 && !checked)}
          onClick={() =>
            actions.run(item, "Approve & render", async () => {
              await approveScript(scriptId, { facts_acknowledged: claims.length > 0 ? checked : true, render: true });
              return `“${item.title}” approved. Rendering started.`;
            })
          }
        >
          {busy ? "Working…" : "Approve & render"}
        </PrimaryButton>
        <Link
          className="rounded-full border border-line bg-card px-4 py-3 text-center text-base transition hover:border-ink/40 sm:py-2 sm:text-sm"
          href={item.link || `/scripts/${scriptId}`}
        >
          Open &amp; review
        </Link>
      </div>
    </CardShell>
  );
}

function ApproveStoryCard({ item, actions }: { item: ItemOf<"approve_story">; actions: InboxActions }) {
  const busy = actions.busy(item.id);
  const storyId = item.entity_id || "";
  return (
    <CardShell item={item}>
      {item.detail ? <p className="mt-1 line-clamp-3 text-sm text-muted">{plainError(item.detail)}</p> : null}
      <div className="mt-2 flex flex-wrap gap-1.5">
        {item.meta.language === "en" ? <StatusBadge tone="accent">EN suggested</StatusBadge> : null}
        <span className="text-xs text-muted">Priority {Math.round(item.meta.priority || 0)}</span>
        {item.meta.flags.map((flag) => (
          <span key={flag} className="rounded-full border border-warn/30 bg-[#fff6e8] px-2 py-0.5 text-[11px] text-warn">
            {flagLabel(flag)}
          </span>
        ))}
      </div>
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
        <PrimaryButton
          className={BIG}
          disabled={busy}
          onClick={() =>
            actions.run(item, "Approve & draft", async () => {
              await approveStory(storyId, true);
              return `“${item.title}” approved. Drafting its script.`;
            })
          }
        >
          {busy ? "Working…" : "Approve & draft script"}
        </PrimaryButton>
        <GhostButton
          className={BIG}
          disabled={busy}
          onClick={async () => {
            const ok = await actions.confirm({ title: "Reject this story?", message: item.title, confirmLabel: "Reject", tone: "danger" });
            if (!ok) return;
            await actions.run(item, "Reject", async () => {
              await api(`/api/stories/${storyId}/reject`, { method: "POST" });
              return `“${item.title}” rejected.`;
            });
          }}
        >
          Reject
        </GhostButton>
        <Link className="text-center text-sm underline" href={item.link || `/stories/${storyId}`}>
          Open story
        </Link>
      </div>
    </CardShell>
  );
}

function TriageTopicsCard({ item, actions }: { item: ItemOf<"triage_topics">; actions: InboxActions }) {
  const busy = actions.busy(item.id);
  const [handled, setHandled] = useState<string[]>([]);
  const topics = item.meta.topics.filter((topic) => !handled.includes(topic.id));

  async function act(ids: string[], action: "accept" | "dismiss") {
    if (!ids.length) return;
    await actions.run(item, action === "accept" ? "Accept ideas" : "Dismiss ideas", async () => {
      const result = await bulkTopics(ids, action);
      const ok = result.results.filter((row) => row.ok).map((row) => row.id);
      setHandled((current) => [...current, ...ok]);
      const failed = result.results.length - ok.length;
      if (failed) throw new Error(result.results.find((row) => !row.ok)?.error || `${failed} idea(s) could not be updated`);
      return `${ok.length} idea${ok.length === 1 ? "" : "s"} ${action === "accept" ? "accepted" : "dismissed"}.`;
    });
  }

  return (
    <CardShell item={item}>
      <p className="mt-1 text-sm text-muted">{plainError(item.detail)}</p>
      <ul className="mt-3 divide-y divide-line rounded-2xl border border-line">
        {topics.map((topic) => (
          <li key={topic.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
            <Link className="min-w-0 flex-1 hover:underline" href={`/topics/${topic.id}`}>
              {topic.title}
            </Link>
            <span className="font-display text-lg">{Math.round(topic.score || 0)}</span>
            <div className="flex gap-1.5">
              <GhostButton className="px-3 py-1.5 text-xs" disabled={busy} onClick={() => act([topic.id], "dismiss")}>
                Dismiss
              </GhostButton>
              <PrimaryButton className="px-3 py-1.5 text-xs" disabled={busy} onClick={() => act([topic.id], "accept")}>
                Accept
              </PrimaryButton>
            </div>
          </li>
        ))}
        {!topics.length ? <li className="px-3 py-2 text-sm text-muted">All shown ideas handled.</li> : null}
      </ul>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center">
        <PrimaryButton className={BIG} disabled={busy || !topics.length} onClick={() => act(topics.map((t) => t.id), "accept")}>
          Accept all
        </PrimaryButton>
        <GhostButton className={BIG} disabled={busy || !topics.length} onClick={() => act(topics.map((t) => t.id), "dismiss")}>
          Dismiss all
        </GhostButton>
        <Link className="text-center text-sm underline" href={item.link || "/topics?status=new"}>
          See all new ideas
        </Link>
      </div>
    </CardShell>
  );
}

/* ------------------------------------------------------------------ failures and alerts */

function ErrorText({ text }: { text: string }) {
  if (!text) return null;
  return <p className="mt-2 rounded-xl border border-bad/20 bg-[#fff1f2] px-3 py-2 text-sm text-bad">{text}</p>;
}

function FailedRenderCard({ item, actions }: { item: ItemOf<"failed_render">; actions: InboxActions }) {
  const busy = actions.busy(item.id);
  const failures = item.meta.episode.qc_report?.failures || [];
  return (
    <CardShell item={item}>
      <ErrorText text={plainError(item.detail)} />
      {failures.length && !failures.includes(item.detail) ? (
        <ul className="mt-2 list-disc pl-5 text-xs text-bad">
          {failures.map((failure) => (
            <li key={failure}>{failure}</li>
          ))}
        </ul>
      ) : null}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
        <PrimaryButton
          className={BIG}
          disabled={busy}
          onClick={() =>
            actions.run(item, "Retry render", async () => {
              await renderScript(item.meta.script_id);
              return `Rendering “${item.title}” again.`;
            })
          }
        >
          {busy ? "Starting…" : "Retry render"}
        </PrimaryButton>
        <Link className="text-center text-sm underline" href={`/scripts/${item.meta.script_id}`}>
          Edit script
        </Link>
        <Link className="text-center text-sm underline" href={item.link || `/production/${item.entity_id}`}>
          Details
        </Link>
      </div>
    </CardShell>
  );
}

function FailedUploadCard({ item, actions }: { item: ItemOf<"failed_upload">; actions: InboxActions }) {
  const busy = actions.busy(item.id);
  const episodeId = item.entity_id || "";
  const privacy = item.meta.privacy as PublishPrivacy | undefined;
  return (
    <CardShell item={item}>
      <ErrorText text={plainError(item.detail)} />
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
        <PrimaryButton
          className={BIG}
          disabled={busy}
          onClick={() =>
            actions.run(item, "Retry upload", async () => {
              const job = await releaseEpisode(episodeId, privacy && privacy !== "scheduled" ? { privacy } : {});
              return releasedMessage(item.title, job);
            })
          }
        >
          {busy ? "Retrying…" : "Retry upload"}
        </PrimaryButton>
        <Link className="text-center text-sm underline" href={item.link || `/production/${episodeId}`}>
          Details
        </Link>
      </div>
    </CardShell>
  );
}

function FailedDraftCard({ item }: { item: ItemOf<"failed_draft"> }) {
  return (
    <CardShell item={item}>
      <ErrorText text={plainError(item.detail)} />
      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        {item.meta.story_id ? (
          <Link className="rounded-full bg-accent px-4 py-3 text-center text-base font-semibold text-white sm:py-2 sm:text-sm" href={`/stories/${item.meta.story_id}`}>
            Open story
          </Link>
        ) : null}
        <Link
          className="rounded-full border border-line bg-card px-4 py-3 text-center text-base hover:border-ink/40 sm:py-2 sm:text-sm"
          href={`/topics/${item.meta.topic_id}`}
        >
          Open the idea
        </Link>
      </div>
    </CardShell>
  );
}

function EmptySlotsCard({ item }: { item: ItemOf<"empty_slots"> }) {
  return (
    <CardShell item={item}>
      <p className="mt-1 text-sm text-muted">{plainError(item.detail)}</p>
      <ul className="mt-2 flex flex-wrap gap-1.5 text-xs">
        {item.meta.slots.map((slot) => <li key={slot} className="rounded-full border border-line px-2.5 py-1">{slot}</li>)}
      </ul>
      {item.link ? (
        <div className="mt-4">
          <Link className="rounded-full bg-accent px-4 py-3 text-center text-base font-semibold text-white sm:py-2 sm:text-sm" href={item.link}>
            Open this show’s episodes
          </Link>
        </div>
      ) : null}
    </CardShell>
  );
}

function AlertCard({ item, actions }: { item: ItemOf<"alert">; actions: InboxActions }) {
  const busy = actions.busy(item.id);
  const alertId = item.meta.id || item.entity_id || "";
  const [oauthError, setOauthError] = useState("");
  return (
    <CardShell item={item}>
      <p className="mt-1 text-sm text-muted">{plainError(item.detail)}</p>
      {oauthError ? <ErrorText text={oauthError} /> : null}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
        {item.meta.kind === "youtube_auth" ? (
          <PrimaryButton
            className={BIG}
            onClick={() => {
              setOauthError("");
              startYoutubeOAuth().catch((err) => setOauthError(err instanceof Error ? err.message : "Could not start the YouTube login"));
            }}
          >
            Reconnect YouTube
          </PrimaryButton>
        ) : null}
        {item.meta.kind === "meta_auth" ? (
          <PrimaryButton
            className={BIG}
            onClick={() => {
              setOauthError("");
              startMetaOAuth().catch((err) => setOauthError(err instanceof Error ? err.message : "Could not start the Facebook login"));
            }}
          >
            Reconnect Facebook and Instagram
          </PrimaryButton>
        ) : null}
        <GhostButton
          className={BIG}
          disabled={busy}
          onClick={() =>
            actions.run(item, "Dismiss", async () => {
              await resolveAlert(alertId);
            })
          }
        >
          Dismiss
        </GhostButton>
      </div>
    </CardShell>
  );
}
