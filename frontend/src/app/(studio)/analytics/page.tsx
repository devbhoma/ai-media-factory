"use client";

import Link from "next/link";
import { PublishTabs } from "@/components/ChannelTabs";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { Tabs } from "@/components/content";
import { GrowthCard } from "@/components/GrowthCard";
import { api, InsightReport, Rollup } from "@/lib/api";
import { formatIST } from "@/lib/labels";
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

type CollectStatus = {
  published_videos: number;
  live_rows: number;
  settled_rows: number;
  last_collected_at: string | null;
  automatic: boolean;
  schedule: string;
};

const WINDOW_LABEL: Record<string, string> = { live: "Now (live counts)", "24h": "First 24 hours", "72h": "First 3 days", "7d": "First 7 days" };

type Section = "insights" | "breakdown" | "snapshots";
type SortKey = "avg_views" | "avg_view_percentage" | "engagement_rate" | "videos" | "cost_per_1k_views";

const CONFIDENCE_TONE = { high: "good", medium: "accent", low: "warn", none: "neutral" } as const;

function fmt(value: number | null | undefined, kind: "int" | "pct" | "rate" | "usd" = "int") {
  if (value === null || value === undefined) return "–";
  if (kind === "pct") return `${Math.round(value)}%`;
  if (kind === "rate") return `${(value * 100).toFixed(1)}%`;
  if (kind === "usd") return `$${value.toFixed(3)}`;
  return Math.round(value).toLocaleString();
}

export default function AnalyticsPage() {
  const [section, setSection] = useState<Section>("insights");
  const [rows, setRows] = useState<Row[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [report, setReport] = useState<InsightReport | null>(null);
  const [rollups, setRollups] = useState<Rollup[]>([]);
  const [dimensions, setDimensions] = useState<Record<string, string>>({});
  const [dimension, setDimension] = useState("category");
  const [sortKey, setSortKey] = useState<SortKey>("avg_views");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState<CollectStatus | null>(null);
  const [collecting, setCollecting] = useState(false);

  const load = useCallback(async () => {
    const [analytics, recs, insights, rollupData, collectStatus] = await Promise.all([
      api<Row[]>("/api/analytics"),
      api<Recommendation[]>("/api/recommendations"),
      api<InsightReport>("/api/analytics/insights"),
      api<{ dimensions: Record<string, string>; rows: Rollup[] }>("/api/analytics/rollups"),
      api<CollectStatus>("/api/analytics/status"),
    ]);
    setStatus(collectStatus);
    setRows(analytics);
    setRecommendations(recs);
    setReport(insights);
    setRollups(rollupData.rows);
    setDimensions(rollupData.dimensions);
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  useRealtimeEvent("analytics.collected", () => load().catch(() => {}));
  useRealtimeReconnect(() => load().catch(() => {}));

  async function collect() {
    setError("");
    setMessage("");
    setCollecting(true);
    try {
      const result = await api<{ snapshots_added: number; live_updated: number; failed: number; setup_problem: string | null }>(
        "/api/analytics/collect", { method: "POST" },
      );
      if (result.setup_problem) setError(result.setup_problem);
      const parts = [`Updated live counts for ${result.live_updated} videos`, `saved ${result.snapshots_added} settled reports`];
      setMessage(parts.join(", ") + (result.failed ? `. ${result.failed} requests failed; see the server log.` : "."));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Analytics collection failed");
    } finally {
      setCollecting(false);
    }
  }

  async function refresh() {
    setError("");
    try {
      const result = await api<{ groups: number }>("/api/analytics/rollups/refresh", { method: "POST" });
      setMessage(`Recomputed ${result.groups} performance groups.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not refresh");
    }
  }

  const baseline = report?.baseline;
  const actual = report?.insights.filter((item) => item.basis === "actual") || [];
  const experiments = report?.insights.filter((item) => item.basis === "exploration") || [];

  const tableRows = useMemo(() => {
    const list = rollups.filter((row) => row.dimension === dimension);
    return [...list].sort((a, b) => {
      const av = (sortKey === "videos" ? a.videos : a.metrics[sortKey]) ?? -1;
      const bv = (sortKey === "videos" ? b.videos : b.metrics[sortKey]) ?? -1;
      return sortKey === "cost_per_1k_views" ? (av as number) - (bv as number) : (bv as number) - (av as number);
    });
  }, [rollups, dimension, sortKey]);
  const maxViews = Math.max(1, ...tableRows.map((row) => row.metrics.avg_views || 0));
  const availableDimensions = Object.keys(dimensions).filter((key) => key !== "channel" && rollups.some((row) => row.dimension === key));

  return (
    <div>
      <PublishTabs />
      <PageHeader
        kicker="Publishing"
        title="Results"
        subtitle="Measured YouTube results, broken down by idea, story and production choices. Predictions are never mixed in."
        action={
          <>
            <GhostButton onClick={refresh}>Recompute</GhostButton>
            <PrimaryButton onClick={collect} disabled={collecting}>{collecting ? "Collecting…" : "Collect now"}</PrimaryButton>
          </>
        }
      />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}
      {status ? (
        status.automatic ? (
          <p className="mb-3 text-xs text-muted">
            {status.last_collected_at ? `Last collected ${formatIST(status.last_collected_at)}. ` : "Not collected yet. "}
            {status.schedule}.
          </p>
        ) : (
          <Banner tone="bad">
            View data is collected only when you press Collect now: scheduled jobs are switched off (INLINE_SCHEDULER=false and no Celery beat).
          </Banner>
        )
      ) : null}

      <GrowthCard />

      <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-4">
        <Tile label="Videos with data" value={fmt(baseline?.videos)} />
        <Tile label="Channel avg views" value={fmt(baseline?.avg_views)} />
        <Tile label="Avg viewed" value={fmt(baseline?.avg_view_percentage, "pct")} />
        <Tile label="Cost / 1k views" value={fmt(baseline?.cost_per_1k_views, "usd")} />
      </div>

      <Tabs<Section>
        tabs={[["insights", "Insights"], ["breakdown", "Performance breakdown"], ["snapshots", "Snapshots"]]}
        value={section}
        onChange={setSection}
      />

      {section === "insights" ? (
        <div className="space-y-4">
          <section>
            <h2 className="font-display text-2xl">From actual results</h2>
            <p className="mb-2 text-xs text-muted">Each insight needs at least 2 published videos with analytics. Confidence grows with sample size.</p>
            {actual.length === 0 ? (
              <p className="desk-card p-4 text-sm text-muted">Not enough published videos yet. Insights appear once categories and styles have results to compare.</p>
            ) : null}
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {actual.map((item) => (
                <article key={item.id} className="desk-card p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge tone="good">Actual</StatusBadge>
                    <StatusBadge tone={CONFIDENCE_TONE[item.confidence]}>{item.confidence} confidence</StatusBadge>
                    <span className="text-[11px] uppercase tracking-wide text-muted">{item.kind.replace(/_/g, " ")}</span>
                  </div>
                  <p className="mt-2 font-medium">{item.summary}</p>
                  <p className="text-sm text-muted">{item.action}</p>
                  <p className="mt-2 text-xs text-muted">
                    {item.evidence.videos} videos · {fmt(item.evidence.avg_views)} avg views vs {fmt(item.evidence.channel_avg_views)} channel
                    {item.evidence.avg_view_percentage != null ? ` · ${fmt(item.evidence.avg_view_percentage, "pct")} viewed` : ""}
                  </p>
                  {item.dimension === "topic" ? (
                    <Link className="mt-1 inline-block text-xs underline" href={`/topics/${item.key}`}>Open the idea</Link>
                  ) : null}
                </article>
              ))}
            </div>
          </section>

          {experiments.length ? (
            <section>
              <h2 className="font-display text-2xl">Worth testing</h2>
              <p className="mb-2 text-xs text-muted">Exploration ideas: options you haven&apos;t published yet. No evidence either way.</p>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {experiments.map((item) => (
                  <article key={item.id} className="rounded-2xl border border-dashed border-ink/25 p-4">
                    <StatusBadge>Exploration</StatusBadge>
                    <p className="mt-2 font-medium">{item.label}</p>
                    <p className="text-sm text-muted">{item.summary} {item.action}</p>
                  </article>
                ))}
              </div>
            </section>
          ) : null}

          {report?.calibration ? (
            <section className="desk-card p-4">
              <h2 className="font-display text-xl">How good are the predictions?</h2>
              {report.calibration.stories_with_actuals ? (
                <p className="text-sm">
                  {report.calibration.stories_with_actuals} AI stories have results.{" "}
                  {report.calibration.high_prediction_hit_rate != null
                    ? `${Math.round(report.calibration.high_prediction_hit_rate * 100)}% of the ${report.calibration.high_prediction_count} predicted at 70+ beat the channel average.`
                    : "None were predicted at 70+ yet."}
                </p>
              ) : (
                <p className="text-sm text-muted">No AI-generated story has published results yet.</p>
              )}
              {report.calibration.note ? <p className="text-xs text-muted">{report.calibration.note}</p> : null}
            </section>
          ) : null}

          {recommendations.length ? (
            <section>
              <h2 className="font-display text-2xl">Research seeds</h2>
              <div className="space-y-2">
                {recommendations.map((item) => (
                  <article key={item.id} className="desk-card p-4">
                    <p className="text-xs uppercase tracking-[0.16em] text-muted">{item.kind.replace(/_/g, " ")}</p>
                    <p>{item.summary}</p>
                  </article>
                ))}
              </div>
            </section>
          ) : null}
        </div>
      ) : null}

      {section === "breakdown" ? (
        <section>
          <div className="mb-3 flex flex-wrap gap-1.5">
            {availableDimensions.length === 0 ? <p className="text-sm text-muted">No performance data yet.</p> : null}
            {availableDimensions.map((key) => (
              <button key={key} type="button" onClick={() => setDimension(key)}
                className={`rounded-full border px-3 py-1.5 text-xs ${dimension === key ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
                {dimensions[key]}
              </button>
            ))}
          </div>
          {tableRows.length ? (
            <div className="desk-card overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-muted">
                  <tr className="border-b border-line">
                    <th className="px-4 py-3">{dimensions[dimension]}</th>
                    {([
                      ["videos", "Videos"],
                      ["avg_views", "Avg views"],
                      ["avg_view_percentage", "Viewed"],
                      ["engagement_rate", "Engagement"],
                      ["cost_per_1k_views", "Cost / 1k"],
                    ] as Array<[SortKey, string]>).map(([key, label]) => (
                      <th key={key} className="px-3 py-3 text-right">
                        <button type="button" className={sortKey === key ? "text-ink underline" : ""} onClick={() => setSortKey(key)}>{label}</button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {tableRows.map((row) => {
                    const ratio = baseline?.avg_views ? (row.metrics.avg_views || 0) / baseline.avg_views : null;
                    return (
                      <tr key={row.key} className="border-b border-line/60 last:border-0">
                        <td className="px-4 py-2.5">
                          {dimension === "topic" ? (
                            <Link className="hover:underline" href={`/topics/${row.key}`}>{row.label}</Link>
                          ) : dimension === "story" ? (
                            <Link className="hover:underline" href={`/stories/${row.key}`}>{row.label}</Link>
                          ) : row.label}
                          {row.videos < 2 ? <span className="ml-1 text-[11px] text-muted">(1 video, low confidence)</span> : null}
                        </td>
                        <td className="px-3 py-2.5 text-right">{row.videos}</td>
                        <td className="px-3 py-2.5 text-right">
                          <div className="flex items-center justify-end gap-2">
                            <div className="hidden h-1.5 w-20 overflow-hidden rounded-full bg-black/5 sm:block">
                              <div className="h-full rounded-full bg-accent/70" style={{ width: `${((row.metrics.avg_views || 0) / maxViews) * 100}%` }} />
                            </div>
                            <span>{fmt(row.metrics.avg_views)}</span>
                            {ratio !== null ? (
                              <span className={`text-[11px] ${ratio >= 1 ? "text-good" : "text-muted"}`}>{ratio.toFixed(1)}×</span>
                            ) : null}
                          </div>
                        </td>
                        <td className="px-3 py-2.5 text-right">{fmt(row.metrics.avg_view_percentage, "pct")}</td>
                        <td className="px-3 py-2.5 text-right">{fmt(row.metrics.engagement_rate, "rate")}</td>
                        <td className="px-3 py-2.5 text-right">{fmt(row.metrics.cost_per_1k_views, "usd")}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>
      ) : null}

      {section === "snapshots" ? (
        <div>
          <p className="mb-4 max-w-2xl text-sm text-muted">
            Live counts update on every collection, from the day a video goes out. YouTube&apos;s detailed reports (time viewed,
            click rate) arrive about two days late, so they are saved for the first 24 hours, 3 days and 7 days. Breakdowns
            prefer the detailed reports and use live counts until one exists.
          </p>
          <div className="space-y-2">
            {rows.map((row) => (
              <article key={row.id} className="desk-card p-4 text-sm">
                <p className="font-semibold">{row.title || "Video"} · {WINDOW_LABEL[row.window] || row.window}</p>
                {row.window === "live" ? (
                  <p className="text-muted">
                    Views {String(row.metrics.views ?? "–")} · likes {String(row.metrics.likes ?? "–")} · comments {String(row.metrics.comments ?? "–")}
                    {row.metrics.privacy === "unavailable" ? " · no longer available on YouTube" : row.metrics.privacy ? ` · ${row.metrics.privacy}` : ""}
                    {row.captured_at ? ` · ${formatIST(row.captured_at)}` : ""}
                  </p>
                ) : (
                  <p className="text-muted">
                    Views {String(row.metrics.views ?? "–")} · viewed {String(row.metrics.averageViewPercentage ?? "–")}% · CTR{" "}
                    {String(row.metrics.impressionClickThroughRate ?? "–")}
                  </p>
                )}
              </article>
            ))}
            {rows.length === 0 ? <p className="text-muted">No snapshots yet.</p> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="desk-card p-4">
      <p className="text-[11px] uppercase tracking-wide text-muted">{label}</p>
      <p className="mt-1 font-display text-3xl">{value}</p>
    </div>
  );
}
