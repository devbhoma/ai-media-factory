"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { PrimaryButton, StatusBadge } from "@/components/Shell";
import { api, type MetaStatus } from "@/lib/api";

type Post = { id: string; status: "waiting" | "posting" | "posted" | "failed"; caption: string; url: string | null; error: string | null };
type Place = { platform: "facebook" | "instagram"; name: string; obstacle: string; post: Post | null };
type Overview = { account: MetaStatus; caption: string; caption_limit: number; for_children: boolean; places: Place[] };

const LABELS: Record<Post["status"], string> = { waiting: "Waiting", posting: "Posting…", posted: "Posted", failed: "Not posted" };

/** Post this video to the Facebook Page and to Instagram. */
export function SocialPanel({ episodeId }: { episodeId: string }) {
  const [data, setData] = useState<Overview | null>(null);
  const [caption, setCaption] = useState("");
  const [wanted, setWanted] = useState<Record<string, boolean>>({ facebook: true, instagram: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, confirmDialog] = useConfirm();
  const filled = useRef(false);

  const take = useCallback((row: Overview) => {
    setData(row);
    if (!filled.current) {
      filled.current = true;
      // A failed post keeps the text you wrote for it.
      setCaption(row.places.find((place) => place.post?.status === "failed")?.post?.caption || row.caption);
    }
  }, []);
  const load = useCallback(() => api<Overview>(`/api/episodes/${episodeId}/social`).then(take), [episodeId, take]);

  useEffect(() => {
    load().catch((err) => setError(err instanceof Error ? err.message : "Could not load Facebook and Instagram"));
  }, [load]);

  const moving = Boolean(data?.places.some((place) => place.post && ["waiting", "posting"].includes(place.post.status)));
  useEffect(() => {
    if (!moving) return;
    const timer = setInterval(() => load().catch(() => {}), 5000);
    return () => clearInterval(timer);
  }, [moving, load]);

  if (!data) return error ? <section className="desk-card p-5 text-sm text-bad">{error}</section> : null;
  const connected = (place: Place) => Boolean(place.platform === "facebook" ? data.account.page : data.account.instagram);
  const open = data.places.filter((place) => connected(place) && !place.obstacle && (!place.post || place.post.status === "failed"));
  const chosen = open.filter((place) => wanted[place.platform]);

  async function post() {
    const names = chosen.map((place) => place.name).join(" and ");
    if (!(await confirm({ title: `Post to ${names}?`, message: "Everybody can see it as soon as it is posted.", confirmLabel: "Post now" }))) return;
    setBusy(true);
    setError("");
    try {
      take(await api<Overview>(`/api/episodes/${episodeId}/social`, {
        method: "POST", body: JSON.stringify({ platforms: chosen.map((place) => place.platform), caption }),
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not post");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="desk-card space-y-3 p-5">
      {confirmDialog}
      <h2 className="font-display text-2xl">Facebook and Instagram</h2>
      {!data.account.page ? (
        <p className="text-sm text-muted">Not connected yet. <Link className="underline" href="/settings">Connect them in Settings</Link>.</p>
      ) : null}
      <ul className="space-y-2">
        {data.places.map((place) => {
          const canPost = open.includes(place);
          return (
            <li key={place.platform} className="text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-2">
                  <input type="checkbox" disabled={!canPost || busy} checked={canPost && Boolean(wanted[place.platform])}
                    onChange={(event) => setWanted({ ...wanted, [place.platform]: event.target.checked })} />
                  {place.name}
                </label>
                {place.post ? (
                  <StatusBadge tone={place.post.status === "posted" ? "good" : place.post.status === "failed" ? "bad" : "warn"}>{LABELS[place.post.status]}</StatusBadge>
                ) : null}
                {place.post?.url ? <a className="underline" href={place.post.url} target="_blank" rel="noreferrer">Open</a> : null}
              </div>
              {place.post?.error ? <p className="mt-1 text-xs text-bad">{place.post.error}</p> : null}
              {place.post?.status !== "posted" && (place.obstacle || (data.account.page && !connected(place))) ? (
                <p className="mt-1 text-xs text-muted">{place.obstacle || "No Instagram account is linked to your Page."}</p>
              ) : null}
            </li>
          );
        })}
      </ul>
      {open.length ? (
        <>
          <label className="block text-sm">
            Text under the video
            <textarea className="field mt-1" rows={6} maxLength={data.caption_limit} value={caption} disabled={busy}
              onChange={(event) => setCaption(event.target.value)} />
          </label>
          <p className="text-xs text-muted">
            A last line is added when the video is public on YouTube: its link on Facebook, the channel&apos;s name on Instagram.
          </p>
          {data.for_children ? (
            <p className="text-xs text-warn">This video is marked as made for kids on YouTube. Facebook and Instagram have no such mark, so check that it fits there.</p>
          ) : null}
          <PrimaryButton onClick={post} disabled={busy || !chosen.length}>{busy ? "Starting…" : "Post now"}</PrimaryButton>
        </>
      ) : null}
      {error ? <p className="text-sm text-bad">{error}</p> : null}
    </section>
  );
}
