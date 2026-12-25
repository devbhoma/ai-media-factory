/** Human-readable labels shared by every page, so raw state names never leak into the UI. */

export type Tone = "good" | "warn" | "bad" | "accent" | "neutral";

export const EPISODE_STATE_LABELS: Record<string, string> = {
  draft: "Script draft",
  script_approved: "Script approved",
  rendering: "Rendering",
  qc_passed: "Ready for review",
  qc_failed: "Needs fixing",
  approved_for_upload: "Approved",
  uploading: "Uploading",
  uploaded_private: "Uploaded (private)",
  unlisted: "Published (unlisted)",
  scheduled: "Scheduled",
  public: "Published (public)",
  failed: "Failed",
};

export const SCRIPT_STATUS_LABELS: Record<string, string> = {
  draft: "Draft",
  approved: "Approved",
  rejected: "Rejected",
};

export const PUBLISH_STATUS_LABELS: Record<string, string> = {
  waiting_limit: "Waiting for YouTube limit",
  pending: "Queued",
  uploading: "Uploading",
  uploaded: "Uploaded",
  failed: "Failed",
};

export const PRIVACY_LABELS: Record<string, string> = {
  scheduled: "Scheduled (private until the slot)",
  public: "Public",
  unlisted: "Unlisted",
  private: "Private",
};

function humanize(value: string) {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function episodeStateLabel(state: string | null | undefined): string {
  if (!state) return "";
  return EPISODE_STATE_LABELS[state] || humanize(state);
}

export function scriptStatusLabel(status: string | null | undefined): string {
  if (!status) return "";
  return SCRIPT_STATUS_LABELS[status] || humanize(status);
}

export function publishStatusLabel(status: string | null | undefined): string {
  if (!status) return "";
  return PUBLISH_STATUS_LABELS[status] || humanize(status);
}

export function privacyLabel(privacy: string | null | undefined): string {
  if (!privacy) return "";
  return PRIVACY_LABELS[privacy] || humanize(privacy);
}

export function episodeStateTone(state: string | null | undefined): Tone {
  if (!state) return "neutral";
  if (["approved_for_upload", "uploaded_private", "unlisted", "scheduled", "public"].includes(state)) return "good";
  if (state === "qc_passed") return "accent";
  if (state === "rendering") return "accent";
  if (state === "qc_failed" || state === "failed") return "bad";
  return "neutral";
}

/* ------------------------------------------------------------------ IST time helpers */

export const IST = "Asia/Kolkata";

/** "Sat 14 Dec, 6:30 pm IST" */
export function formatIST(iso: string | null | undefined, withZone = true): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const text = date.toLocaleString("en-IN", {
    timeZone: IST,
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
  return withZone ? `${text} IST` : text;
}

/** "6:30 pm" in IST */
export function formatISTTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("en-IN", { timeZone: IST, hour: "numeric", minute: "2-digit" });
}

/** Calendar day key in IST, "2026-12-14". */
export function istDayKey(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-CA", { timeZone: IST });
}

/** "Saturday, 14 December" for a day key. */
export function formatISTDay(dayKey: string): string {
  const date = new Date(`${dayKey}T12:00:00+05:30`);
  if (Number.isNaN(date.getTime())) return dayKey;
  return date.toLocaleDateString("en-IN", { timeZone: IST, weekday: "long", day: "numeric", month: "long" });
}

/** ISO instant → value for <input type="datetime-local"> expressed in IST. */
export function toISTInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const shifted = new Date(date.getTime() + 330 * 60 * 1000);
  return shifted.toISOString().slice(0, 16);
}

/** datetime-local value typed in IST → ISO instant. */
export function fromISTInput(value: string): string | null {
  if (!value) return null;
  const date = new Date(`${value}:00+05:30`);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const diff = Date.parse(iso) - Date.now();
  if (Number.isNaN(diff)) return "";
  const abs = Math.abs(diff);
  const minutes = Math.round(abs / 60000);
  let text: string;
  if (minutes < 1) text = "moments";
  else if (minutes < 60) text = `${minutes} min`;
  else if (minutes < 60 * 24) text = `${Math.round(minutes / 60)} hr`;
  else text = `${Math.round(minutes / 1440)} days`;
  if (text === "moments") return diff >= 0 ? "now" : "just now";
  return diff >= 0 ? `in ${text}` : `${text} ago`;
}

/** A raw provider error as one plain sentence, where we know what it means. */
export function plainError(text: string): string {
  if (/prepayment credits are depleted|Gemini[^.]*\(402\)/i.test(text)) return "Gemini has no credit left, so the pictures could not be made. Retry to draw them again.";
  return text;
}
