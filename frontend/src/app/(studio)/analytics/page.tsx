"use client";

import { useCallback, useEffect, useState } from "react";
import { Banner, PageHeader, PrimaryButton } from "@/components/Shell";
import { api } from "@/lib/api";
import { useRealtimeEvent, useRealtimeReconnect } from "@/lib/realtime";

type Row = {
  id: string;
  title: string | null;
  window: string;
  metrics: Record<string, number | string | null>;
  captured_at: string | null;
};

type Recommendation = {
  id: string;
  kind: string;
  summary: string;
  payload: { keywords?: string[]; hook?: string; series?: string };
};

export default function AnalyticsPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    const [analytics, recs] = await Promise.all([
      api<Row[]>("/api/analytics"),
      api<Recommendation[]>("/api/recommendations"),
    ]);
    setRows(analytics);
    setRecommendations(recs);
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  useRealtimeEvent("analytics.collected", () => {
    load().catch(() => {});
  });

  useRealtimeReconnect(() => {
    load().catch(() => {});
  });

  async function collect() {
    setError("");
    setMessage("");
    try {
      const result = await api<{ snapshots_added: number }>("/api/analytics/collect", { method: "POST" });
      setMessage(`Saved ${result.snapshots_added} analytics snapshots.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Analytics collection failed");
    }
  }

  return (
    <div>
      <PageHeader
        kicker="Learning"
        title="Analytics"
        action={<PrimaryButton onClick={collect}>Collect due windows</PrimaryButton>}
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      <p className="mb-4 max-w-2xl text-sm text-muted">
        Snapshots are taken at 24 hours, 72 hours, and 7 days. The next research run uses the winning pattern as a seed, not as a script to copy.
      </p>
      <div className="mb-6 space-y-3">
        {recommendations.map((item) => (
          <article key={item.id} className="desk-card p-4">
            <p className="text-xs uppercase tracking-[0.16em] text-muted">{item.kind.replace(/_/g, " ")}</p>
            <p>{item.summary}</p>
          </article>
        ))}
      </div>
      <div className="space-y-2">
        {rows.map((row) => (
          <article key={row.id} className="desk-card p-4 text-sm">
            <p className="font-semibold">{row.title || "Video"} · {row.window}</p>
            <p className="text-muted">
              Views {String(row.metrics.views ?? "–")} · viewed {String(row.metrics.averageViewPercentage ?? "–")}% · CTR{" "}
              {String(row.metrics.impressionClickThroughRate ?? "–")}
            </p>
          </article>
        ))}
        {rows.length === 0 ? <p className="text-muted">No snapshots yet.</p> : null}
      </div>
    </div>
  );
}
