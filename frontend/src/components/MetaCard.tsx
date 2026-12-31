"use client";

import { useCallback, useEffect, useState } from "react";
import { useConfirm } from "@/components/ConfirmDialog";
import { api, startMetaOAuth, type MetaAuto, type MetaStatus } from "@/lib/api";

type Page = { id: string; name: string; instagram: string | null };

const PROBLEMS: Record<string, string> = {
  error: "The connection did not finish. Please try again.",
  no_page: "No Facebook Page was found. Create a Page first, or choose it in the Facebook window, then connect again.",
  permission: "Facebook did not give the permission to post. Connect again and allow everything it asks.",
};

/** The Facebook Page of this channel and the Instagram account linked to it. */
export function MetaCard({ flag }: { flag: string | null }) {
  const [status, setStatus] = useState<MetaStatus | null>(null);
  const [auto, setAuto] = useState<MetaAuto | null>(null);
  const [pages, setPages] = useState<Page[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, confirmDialog] = useConfirm();

  const act = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }, []);
  const showPages = useCallback(() => act(async () => setPages(await api<Page[]>("/api/meta/pages"))), [act]);

  useEffect(() => {
    api<MetaStatus>("/api/meta/status")
      .then((row) => {
        setStatus(row);
        if (row.signed_in && !row.page) showPages();
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load the connection"));
  }, [showPages]);

  const pageId = status?.page?.id;
  useEffect(() => {
    if (pageId) api<MetaAuto>("/api/meta/auto").then(setAuto).catch(() => setAuto(null));
    else setAuto(null);
  }, [pageId]);

  const turn = (on: boolean) => act(async () => setAuto(await api<MetaAuto>("/api/meta/auto", { method: "POST", body: JSON.stringify({ on }) })));

  const choose = (id: string) =>
    act(async () => {
      setStatus(await api<MetaStatus>("/api/meta/page", { method: "POST", body: JSON.stringify({ page_id: id }) }));
      setPages(null);
    });

  async function disconnect() {
    if (!(await confirm({ title: "Disconnect Facebook and Instagram?", message: "Posts that are already out stay there.", confirmLabel: "Disconnect", tone: "danger" }))) return;
    await act(async () => {
      setStatus(await api<MetaStatus>("/api/meta/disconnect", { method: "POST" }));
      setPages(null);
    });
  }

  const button = "rounded-full border border-line px-4 py-2 text-sm disabled:opacity-50";
  return (
    <section className="desk-card mt-4 space-y-3 p-5">
      {confirmDialog}
      <h2 className="text-base font-semibold">Facebook and Instagram</h2>
      <p className="text-sm text-muted">
        One sign-in connects your Facebook Page and the Instagram account linked to it. You can post
        any video from its own page, or let all videos go out by themselves.
      </p>
      {flag === "connected" && status?.page ? <p className="text-sm text-good">Connected.</p> : null}
      {flag && PROBLEMS[flag] ? <p className="text-sm text-bad">{PROBLEMS[flag]}</p> : null}
      {error ? <p className="text-sm text-bad">{error}</p> : null}
      {status && !status.configured ? (
        <p className="text-sm text-warn">
          One step comes first: create a Meta app and put META_APP_ID and META_APP_SECRET in the .env file. The guide is
          docs/facebook-instagram.md.
        </p>
      ) : null}
      {status?.page ? (
        <ul className="space-y-1 text-sm">
          <li>Facebook Page: <strong>{status.page.name}</strong></li>
          <li>
            Instagram:{" "}
            {status.instagram ? <strong>@{status.instagram.name}</strong> : (
              <span className="text-warn">not connected. Link a professional Instagram account to this Page, then reconnect.</span>
            )}
          </li>
        </ul>
      ) : null}
      {auto ? (
        <div className="space-y-2 rounded-2xl border border-line p-4 text-sm">
          <label className="flex items-center gap-2 font-medium">
            <input type="checkbox" checked={auto.on} disabled={busy} onChange={(event) => turn(event.target.checked)} />
            Post all videos by themselves
          </label>
          <p className="text-muted">
            New videos go out about an hour after they are public on YouTube. Old ones follow at{" "}
            {auto.old_hours.map((hour) => `${hour}:00`).join(", ")}, the most viewed first. Shows for kids and long videos go too.
          </p>
          <p className="text-muted">
            {auto.posted} posted · {auto.old_waiting} old videos waiting
            {auto.no_file ? ` · ${auto.no_file} old videos have no file any more` : ""}
          </p>
          {auto.stopped ? <p className="text-bad">{auto.stopped}</p> : null}
        </div>
      ) : null}
      {pages ? (
        <div className="space-y-2">
          <p className="text-sm">Which Page belongs to this channel?</p>
          <div className="flex flex-wrap gap-2">
            {pages.map((page) => (
              <button key={page.id} type="button" className={button} disabled={busy} onClick={() => choose(page.id)}>
                {page.name}{page.instagram ? ` · @${page.instagram}` : " · no Instagram"}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button type="button" className={button} disabled={busy || !status?.configured} onClick={() => act(startMetaOAuth)}>
          {status?.signed_in ? "Reconnect Facebook and Instagram" : "Connect Facebook and Instagram"}
        </button>
        {status?.page && !pages ? <button type="button" className={button} disabled={busy} onClick={showPages}>Change Page</button> : null}
        {status?.signed_in ? <button type="button" className={button} disabled={busy} onClick={disconnect}>Disconnect</button> : null}
      </div>
    </section>
  );
}
