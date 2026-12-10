"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import {
  getRealtimeClient,
  useConnectionStatus,
  WebSocketProvider,
} from "@/lib/realtime";

const WORKFLOW_LINKS: Array<[string, string, string]> = [
  ["/", "Overview", "Home"],
  ["/topics", "Topics", "1"],
  ["/stories", "Stories", "2"],
  ["/scripts", "Scripts", "3"],
  ["/production", "Production", "4"],
  ["/publishing", "Publishing", "5"],
];

const LIBRARY_LINKS: Array<[string, string]> = [
  ["/categories", "Categories"],
  ["/templates", "Content profiles"],
];

const STUDIO_LINKS: Array<[string, string]> = [
  ["/automation", "Automation"],
  ["/analytics", "Analytics"],
  ["/calendar", "Calendar"],
  ["/settings", "Settings"],
];

function NavGroup({ title, links, pathname }: { title: string; links: Array<[string, string]>; pathname: string }) {
  return (
    <>
      <p className="hidden px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-[#a99e8d] lg:mt-5 lg:block">
        {title}
      </p>
      <nav className="flex gap-1 lg:flex-col">
        {links.map(([href, label]) => {
          const active = pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`shrink-0 rounded-full px-3 py-2 text-sm transition lg:rounded-xl ${
                active ? "bg-white/15 font-medium text-white" : "text-[#d7cbb8] hover:bg-white/5"
              }`}
            >
              {label}
            </Link>
          );
        })}
      </nav>
    </>
  );
}

export const VIDEO_TYPE_LABELS: Record<string, string> = {
  auto: "Auto (AI picks format)",
  "2d_animated": "Full 2D Animated",
  "3d_animated": "Full 3D Animated",
  cartoon: "Cartoon-Style Animated",
  image_to_video: "Image-to-Video Animation",
  motion_graphics: "Motion Graphics",
  image_based: "Basic Image-Based",
  hybrid: "Hybrid (Multi-Engine)",
};

function ConnectionBadge() {
  const { status, reconnectNow } = useConnectionStatus();
  if (status === "idle") return null;

  const isLive = status === "connected";
  const isRetrying = status === "connecting" || status === "reconnecting";
  const dotClass = isLive
    ? "bg-emerald-400"
    : isRetrying
      ? "bg-amber-400 animate-pulse"
      : "bg-rose-400";
  const label = isLive ? "Live" : isRetrying ? "Reconnecting…" : "Offline";

  return (
    <div className="flex items-center justify-between gap-2 rounded-full bg-white/5 px-3 py-1.5 text-[11px] text-[#d7cbb8] lg:rounded-xl">
      <span className="inline-flex items-center gap-2">
        <span className={`h-2 w-2 rounded-full ${dotClass}`} />
        <span>{label}</span>
      </span>
      {!isLive ? (
        <button
          className="text-[11px] underline decoration-white/30 hover:text-white"
          onClick={reconnectNow}
          type="button"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [name, setName] = useState("Curiosity Desk");
  const [videoType, setVideoType] = useState("2d_animated");

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token");
    if (!token) {
      router.replace("/login");
      return;
    }
    api<{ username: string }>("/api/auth/me")
      .then(() => api<{ name: string; default_video_type?: string }>("/api/settings"))
      .then((settings) => {
        setName(settings.name);
        if (settings.default_video_type) setVideoType(settings.default_video_type);
        setReady(true);
      })
      .catch(() => router.replace("/login"));
  }, [router]);

  if (!ready) {
    return <div className="grid min-h-screen place-items-center font-display text-3xl">Opening the studio…</div>;
  }

  return (
    <WebSocketProvider>
      <div className="min-h-screen lg:grid lg:grid-cols-[250px_1fr]">
        <aside className="sticky top-0 z-10 flex gap-2 overflow-x-auto bg-sidebar px-4 py-4 text-paper lg:flex-col lg:gap-1 lg:overflow-visible lg:px-5 lg:py-7">
          <div className="mr-6 shrink-0 lg:mb-6 lg:mr-0">
            <p className="text-[11px] uppercase tracking-[0.22em] text-[#d7cbb8]">AI Media Factory</p>
            <p className="font-display text-3xl leading-none text-[#f6f1e6]">{name}</p>
            <p className="mt-2 inline-block rounded-full bg-white/10 px-2.5 py-0.5 text-[11px] text-[#e7dcc8]">
              Default: {VIDEO_TYPE_LABELS[videoType] || videoType}
            </p>
          </div>

          <p className="hidden px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-[#a99e8d] lg:mt-2 lg:block">
            Pipeline
          </p>
          <nav className="flex gap-1 lg:flex-col">
            {WORKFLOW_LINKS.map(([href, label, step]) => {
              const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
              return (
                <Link
                  key={href}
                  href={href}
                  className={`flex shrink-0 items-center justify-between rounded-full px-3 py-2 text-sm transition lg:rounded-xl ${
                    active ? "bg-white/15 font-medium text-white" : "text-[#d7cbb8] hover:bg-white/5"
                  }`}
                >
                  <span>{label}</span>
                  {step !== "Home" ? (
                    <span className="ml-2 hidden h-5 w-5 items-center justify-center rounded-full bg-white/10 text-[11px] lg:inline-flex">
                      {step}
                    </span>
                  ) : null}
                </Link>
              );
            })}
          </nav>

          <NavGroup title="Library" links={LIBRARY_LINKS} pathname={pathname} />
          <NavGroup title="Studio" links={STUDIO_LINKS} pathname={pathname} />

          <div className="ml-auto flex shrink-0 items-center gap-2 lg:ml-0 lg:mt-auto lg:flex-col lg:items-stretch">
            <ConnectionBadge />
            <button
              className="shrink-0 rounded-full border border-white/15 px-3 py-2 text-sm text-[#d7cbb8] hover:bg-white/10"
              onClick={() => {
                getRealtimeClient().disconnect();
                sessionStorage.removeItem("mf_token");
                router.replace("/login");
              }}
              type="button"
            >
              Log out
            </button>
          </div>
        </aside>
        <main className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-8 sm:py-8">{children}</main>
      </div>
    </WebSocketProvider>
  );
}

export function PageHeader({
  kicker,
  title,
  subtitle,
  action,
}: {
  kicker: string;
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="text-xs uppercase tracking-[0.18em] text-muted">{kicker}</p>
        <h1 className="font-display text-4xl leading-tight sm:text-5xl">{title}</h1>
        {subtitle ? <p className="mt-1 max-w-2xl text-sm text-muted">{subtitle}</p> : null}
      </div>
      {action ? <div className="flex flex-wrap items-center gap-2">{action}</div> : null}
    </div>
  );
}

export function WorkflowBar({ activeStep }: { activeStep: 1 | 2 | 3 | 4 | 5 }) {
  const steps: Array<{ step: 1 | 2 | 3 | 4 | 5; label: string; href: string }> = [
    { step: 1, label: "1. Topics", href: "/topics" },
    { step: 2, label: "2. Stories", href: "/stories" },
    { step: 3, label: "3. Script & Storyboard", href: "/scripts" },
    { step: 4, label: "4. Animate & Render", href: "/production" },
    { step: 5, label: "5. Approve & Publish", href: "/publishing" },
  ];
  return (
    <div className="mb-5 grid gap-2 sm:grid-cols-5">
      {steps.map((item) => {
        const current = item.step === activeStep;
        const done = item.step < activeStep;
        return (
          <Link
            key={item.step}
            href={item.href}
            className={`rounded-2xl border px-3.5 py-2.5 text-xs font-medium transition ${
              current
                ? "border-accent bg-accent/10 text-ink"
                : done
                  ? "border-good/30 bg-[#eef8f2] text-good"
                  : "border-line bg-card/70 text-muted hover:border-ink/40"
            }`}
          >
            {item.label}
          </Link>
        );
      })}
    </div>
  );
}

export function StatusBadge({
  children,
  tone = "neutral",
}: {
  children: React.ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad" | "accent";
}) {
  const styles = {
    neutral: "bg-black/5 text-ink border-line",
    good: "bg-[#eef8f2] text-good border-good/30",
    warn: "bg-[#fff6e8] text-warn border-warn/30",
    bad: "bg-[#fff1f2] text-bad border-bad/30",
    accent: "bg-accent/10 text-accent border-accent/30",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${styles[tone]}`}>
      {children}
    </span>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="desk-card p-8 text-center">
      <p className="font-display text-2xl">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-muted">{description}</p>
      {action ? <div className="mt-4 flex justify-center gap-2">{action}</div> : null}
    </div>
  );
}

export function Banner({ children, tone = "warn" }: { children: React.ReactNode; tone?: "warn" | "bad" | "good" }) {
  const tones = {
    warn: "border-warn/30 bg-[#fff6e8] text-warn",
    bad: "border-bad/30 bg-[#fff1f2] text-bad",
    good: "border-good/30 bg-[#eef8f2] text-good",
  };
  return <div className={`mb-4 rounded-2xl border px-4 py-3 text-sm ${tones[tone]}`}>{children}</div>;
}

export function PrimaryButton(props: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white transition hover:opacity-90 disabled:opacity-50 ${props.className || ""}`}
    />
  );
}

export function GhostButton(props: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`rounded-full border border-line bg-card px-4 py-2 text-sm transition hover:border-ink/40 disabled:opacity-50 ${props.className || ""}`}
    />
  );
}
