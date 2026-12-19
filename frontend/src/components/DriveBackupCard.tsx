"use client";

import { useCallback, useEffect, useState } from "react";
import { api, startDriveOAuth, type DriveStatus } from "@/lib/api";

/** Google Drive backup: published videos go to Drive, then leave this computer. */
export function DriveBackupCard({ flag }: { flag: string | null }) {
  const [status, setStatus] = useState<DriveStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<DriveStatus>("/api/drive/status").then(setStatus).catch(() => setStatus(null));
  }, []);
  useEffect(load, [load]);

  async function connect() {
    setError("");
    try {
      await startDriveOAuth();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google Drive connection needs client credentials");
    }
  }

  async function backupNow() {
    setBusy(true);
    setError("");
    setNote("");
    try {
      const result = await api<{ uploaded: number; failed: number; cleared: number; rejected_cleared: number; freed_mb: number; status: DriveStatus }>(
        "/api/drive/backup", { method: "POST" });
      setStatus(result.status);
      const parts = [`${result.uploaded} backed up`];
      if (result.failed) parts.push(`${result.failed} failed, will retry tonight`);
      parts.push(`${result.cleared + result.rejected_cleared} removed from this computer (${result.freed_mb} MB freed)`);
      setNote(parts.join(" · "));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backup failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="desk-card mt-4 space-y-3 p-5">
      <h2 className="text-base font-semibold">Video backups on Google Drive</h2>
      <p className="text-sm text-muted">
        Every night, videos that are on YouTube are copied to a Drive folder. Once a video has been public for{" "}
        {status?.keep_days ?? 1} {(status?.keep_days ?? 1) === 1 ? "day" : "days"} and Drive holds an exact copy, it is
        deleted from this computer; the app then plays it from YouTube. Videos you rejected are deleted after{" "}
        {status?.rejected_keep_days ?? 7} days, without a backup.
      </p>
      {flag === "connected" ? <p className="text-sm text-good">Google Drive connected.</p> : null}
      {flag === "error" ? <p className="text-sm text-bad">Google Drive connection did not finish.</p> : null}
      {error ? <p className="text-sm text-bad">{error}</p> : null}
      {note ? <p className="text-sm">{note}</p> : null}
      {status ? (
        <p className="text-sm">
          {status.videos_on_disk} videos on this computer ({status.disk_mb} MB) · {status.backed_up} on Drive
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button className="rounded-full border border-line px-4 py-2 text-sm" type="button" onClick={connect}>
          {status?.connected ? "Reconnect Google Drive" : "Connect Google Drive"}
        </button>
        {status?.connected ? (
          <button className="rounded-full border border-line px-4 py-2 text-sm disabled:opacity-50" type="button"
            onClick={backupNow} disabled={busy}>
            {busy ? "Backing up…" : "Back up now"}
          </button>
        ) : null}
      </div>
    </section>
  );
}
