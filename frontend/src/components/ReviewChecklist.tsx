"use client";

import { useEffect, useState } from "react";
import { StatusBadge } from "@/components/Shell";
import { api, ReviewCheck, ReviewSummary } from "@/lib/api";

const ICON: Record<ReviewCheck["status"], string> = { pass: "✓", warn: "!", fail: "✕" };
const TONE: Record<ReviewCheck["status"], "good" | "warn" | "bad"> = { pass: "good", warn: "warn", fail: "bad" };
const VERDICT: Record<ReviewSummary["verdict"], { label: string; tone: "good" | "warn" | "bad"; note: string }> = {
  ready: { label: "Ready", tone: "good", note: "Everything checked out. Watch it once, then approve." },
  check: { label: "Look first", tone: "warn", note: "It can go out, but look at the points marked !" },
  fix: { label: "Needs a fix", tone: "bad", note: "Fix the points marked ✕ before it goes out." },
};

/** "Ready to publish?": the render's own checks in plain words, worst first, each with the cheapest fix. */
export function ReviewChecklist({ episodeId, version }: { episodeId: string; version: string }) {
  const [review, setReview] = useState<ReviewSummary | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api<ReviewSummary>(`/api/episodes/${episodeId}/review`, { signal: controller.signal })
      .then((data) => {
        setReview(data);
        setOpen(data.verdict !== "ready");
      })
      .catch(() => {});
    return () => controller.abort();
  }, [episodeId, version]);

  if (!review || !review.checks.length) return null;
  const order = { fail: 0, warn: 1, pass: 2 };
  const checks = [...review.checks].sort((a, b) => order[a.status] - order[b.status]);
  const verdict = VERDICT[review.verdict];
  const passed = checks.filter((c) => c.status === "pass").length;
  return (
    <section className="desk-card p-5" aria-label="Review checklist">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-2xl">Ready to publish?</h2>
        <StatusBadge tone={verdict.tone}>{verdict.label} · {passed}/{checks.length} checks</StatusBadge>
      </div>
      <p className="mt-1 text-sm text-muted">{verdict.note}</p>
      <ul className="mt-3 divide-y divide-line">
        {checks.filter((c) => open || c.status !== "pass").map((check) => (
          <li key={check.key} className="flex gap-3 py-2 text-sm">
            <span aria-hidden className={`mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
              check.status === "pass" ? "bg-[#eef8f2] text-good" : check.status === "warn" ? "bg-[#fff6e8] text-warn" : "bg-[#fff1f2] text-bad"}`}>
              {ICON[check.status]}
            </span>
            <span className="flex-1">
              <span className="font-medium">{check.label}</span>{" "}
              <span className="text-muted">{check.detail}</span>
              {check.fix ? <span className="block text-xs">Fix: {check.fix}</span> : null}
            </span>
            <span className="sr-only">{TONE[check.status]}</span>
          </li>
        ))}
      </ul>
      <button type="button" className="mt-2 text-xs underline" onClick={() => setOpen(!open)}>
        {open ? "Hide passed checks" : `Show all ${checks.length} checks`}
      </button>
    </section>
  );
}
