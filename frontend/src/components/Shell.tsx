"use client";

import Link from "next/link";
import { Fragment } from "react";
import { AreaTab, PUBLISH_TABS, SETTINGS_TABS, SHOW_TABS, tabActive } from "@/components/ChannelTabs";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, clearToken, getInbox, getShows, getToken, ShowSummary } from "@/lib/api";
import { formatIST } from "@/lib/labels";
import {
  getRealtimeClient,
  useConnectionStatus,
  useRealtimeEvent,
  useRealtimeReconnect,
  WebSocketProvider,
} from "@/lib/realtime";

/** Fired after a show is created, renamed, paused or archived, so the menu follows. */
export const SHOWS_CHANGED = "studio-shows-changed";

type NavLink = { href: string; label: string; badge?: boolean; also?: string[]; children?: AreaTab[] };

// Five places. The area you are in lists its pages underneath (desktop); every page also has them as a tab bar.
const NAV_GROUPS: Array<{ title: string | null; links: NavLink[] }> = [
  {
    title: null,
    links: [
      { href: "/", label: "Home" },
      { href: "/shows", label: "Shows", also: ["/cast", "/episodes", "/topics", "/stories", "/scripts", "/production"], children: SHOW_TABS },
      { href: "/inbox", label: "Inbox", badge: true },
      { href: "/calendar", label: "Publishing", also: ["/publishing", "/analytics"], children: PUBLISH_TABS },
      { href: "/settings", label: "Settings", also: ["/automation", "/templates", "/categories", "/account"], children: SETTINGS_TABS },
    ],
  },
];

/** Phones: the five places as a bar at the bottom, always in reach. */
function PhoneNav({ pathname, inboxCount }: { pathname: string; inboxCount: number | null }) {
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-white/10 bg-sidebar pb-[env(safe-area-inset-bottom)] lg:hidden">
      {NAV_GROUPS[0].links.map((link) => {
        const active = linkActive(link, pathname);
        return (
          <Link key={link.href} href={link.href} aria-current={active ? "page" : undefined}
            className={`flex h-14 items-center justify-center gap-1 border-t-2 text-xs ${active ? "border-accent font-semibold text-white" : "border-transparent text-[#d7cbb8]"}`}>
            {link.label}
            {link.badge && inboxCount ? (
              <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-accent px-1 text-[10px] font-semibold text-white" aria-label={`${inboxCount} items need you`}>
                {inboxCount > 99 ? "99+" : inboxCount}
              </span>
            ) : null}
          </Link>
        );
      })}
    </nav>
  );
}

function linkActive(link: NavLink, pathname: string) {
  return link.href === "/" ? pathname === "/" : [link.href, ...(link.also || [])].some((path) => pathname.startsWith(path));
}

function NavGroup({
  title,
  links,
  pathname,
  inboxCount,
  shows,
}: {
  title: string | null;
  links: NavLink[];
  pathname: string;
  inboxCount: number | null;
  shows: ShowSummary[];
}) {
  return (
    <>
      {title ? (
        <p className="hidden px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-[#a99e8d] lg:mt-5 lg:block">
          {title}
        </p>
      ) : null}
      <nav className="hidden gap-1 lg:flex lg:flex-col" aria-label={title || "Main"}>
        {links.map((link) => {
          const active = linkActive(link, pathname);
          return (
            <Fragment key={link.href}>
              <Link
                href={link.href}
                aria-current={active ? "page" : undefined}
                className={`flex shrink-0 items-center justify-between gap-2 rounded-full px-3 py-2 text-sm transition lg:rounded-xl ${
                  active ? "bg-white/15 font-medium text-white" : "text-[#d7cbb8] hover:bg-white/5"
                }`}
              >
                <span>{link.label}</span>
                {link.badge && inboxCount ? (
                  <span
                    className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-accent px-1.5 text-[11px] font-semibold text-white"
                    aria-label={`${inboxCount} items need you`}
                  >
                    {inboxCount > 99 ? "99+" : inboxCount}
                  </span>
                ) : null}
              </Link>
              {link.href === "/shows" && shows.length ? (
                // Every running show is one click away from any page.
                <div className="hidden flex-col gap-0.5 pl-4 lg:flex">
                  {shows.map((show) => {
                    const on = pathname === `/shows/${show.id}`;
                    return (
                      <Link key={show.id} href={`/shows/${show.id}`} aria-current={on ? "page" : undefined}
                        className={`flex items-center justify-between gap-2 rounded-lg px-3 py-1 text-[13px] transition ${on ? "bg-white/10 text-white" : "text-[#d7cbb8] hover:bg-white/5"}`}>
                        <span className="truncate">{show.name}</span>
                        {show.counts.waiting ? <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" title={`${show.counts.waiting} waiting for you`} /> : null}
                      </Link>
                    );
                  })}
                </div>
              ) : null}
              {link.children && active ? (
                // Desktop: the area's pages under it. Phones use the tab bar at the top of each page instead.
                <div className="hidden flex-col gap-0.5 pb-1 pl-4 lg:flex">
                  {link.children.filter((child) => child.href !== "/shows").map((child) => {
                    const on = tabActive(child, pathname);
                    return (
                      <Link key={child.href} href={child.href} aria-current={on ? "page" : undefined}
                        className={`rounded-lg px-3 py-1 text-[13px] transition ${on ? "bg-white/10 text-white" : "text-[#a99e8d] hover:bg-white/5 hover:text-[#d7cbb8]"}`}>
                        {child.label}
                      </Link>
                    );
                  })}
                </div>
              ) : null}
            </Fragment>
          );
        })}
      </nav>
    </>
  );
}

/* ------------------------------------------------------------------ inbox badge */

type InboxBadgeValue = { count: number | null; setCount: (count: number) => void; refresh: () => void };

const InboxBadgeContext = createContext<InboxBadgeValue>({ count: null, setCount: () => {}, refresh: () => {} });

/** Lets the Inbox page push its fresh count to the nav badge (and ask for a refresh). */
export function useInboxBadge() {
  return useContext(InboxBadgeContext);
}

const INBOX_EVENTS = [
  "render.completed",
  "render.failed",
  "publish.completed",
  "publish.failed",
  "script_draft.completed",
  "script_draft.failed",
  "script.status_changed",
  "story.changed",
  "story_run.completed",
  "automation.completed",
  "automation.failed",
  "research.completed",
] as const;

function useInboxCount(): InboxBadgeValue {
  const [count, setCount] = useState<number | null>(null);
  const refresh = useCallback(() => {
    getInbox()
      .then((inbox) => setCount(inbox.counts.needs_me))
      .catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 60_000);
    return () => clearInterval(timer);
  }, [refresh]);

  useRealtimeEvent(INBOX_EVENTS, () => refresh());
  useRealtimeReconnect(refresh);

  return useMemo(() => ({ count, setCount, refresh }), [count, refresh]);
}

/* ------------------------------------------------------------------ toasts */

type Toast = { id: string; tone: "good" | "bad"; title: string; body?: string; href?: string };

function useToastFeed() {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const push = useCallback((toast: Omit<Toast, "id">) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts((current) => [...current.slice(-3), { ...toast, id }]);
    setTimeout(() => setToasts((current) => current.filter((item) => item.id !== id)), 6000);
  }, []);

  const dismiss = useCallback((id: string) => setToasts((current) => current.filter((item) => item.id !== id)), []);

  useRealtimeEvent(["render.completed", "render.failed"] as const, (event) => {
    const episode = event.payload;
    const ok = event.type === "render.completed";
    push({
      tone: ok ? "good" : "bad",
      title: ok ? "Render finished" : "Render failed",
      body: episode.title || undefined,
      href: `/production/${episode.id}`,
    });
  });

  useRealtimeEvent(["publish.completed", "publish.failed"] as const, (event) => {
    const { job, status } = event.payload;
    const ok = event.type === "publish.completed";
    push({
      tone: ok ? "good" : "bad",
      title: ok ? (job.scheduled_for ? `Scheduled for ${formatIST(job.scheduled_for)}` : "Uploaded to YouTube") : "Upload failed",
      body: ok ? job.title || undefined : status.error || job.title || undefined,
      href: `/production/${status.episode_id}`,
    });
  });

  useRealtimeEvent(["automation.completed", "automation.failed"] as const, (event) => {
    const run = event.payload;
    const ok = event.type === "automation.completed";
    push({
      tone: ok ? "good" : "bad",
      title: ok ? "Autopilot run finished" : "Autopilot run failed",
      body: ok
        ? `${run.summary.stories_created ?? 0} stories · ${run.summary.scripts_drafted?.length ?? 0} scripts · ${run.summary.renders_started?.length ?? 0} renders`
        : run.error || undefined,
      href: "/automation",
    });
  });

  return { toasts, dismiss };
}

function ToastStack() {
  const { toasts, dismiss } = useToastFeed();
  if (!toasts.length) return null;
  return (
    <div
      className="pointer-events-none fixed inset-x-0 bottom-14 z-40 flex flex-col gap-2 p-3 sm:inset-x-auto sm:right-4 lg:bottom-4 sm:w-80 sm:p-0"
      aria-live="polite"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={`pointer-events-auto flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm shadow-desk ${
            toast.tone === "good" ? "border-good/30 bg-[#eef8f2] text-good" : "border-bad/30 bg-[#fff1f2] text-bad"
          }`}
          role="status"
        >
          <div className="min-w-0 flex-1">
            <p className="font-semibold">{toast.title}</p>
            {toast.body ? <p className="mt-0.5 line-clamp-2 text-xs text-ink/80">{toast.body}</p> : null}
            {toast.href ? (
              <Link className="mt-1 inline-block text-xs font-medium underline" href={toast.href} onClick={() => dismiss(toast.id)}>
                Open
              </Link>
            ) : null}
          </div>
          <button type="button" className="text-lg leading-none text-ink/50 hover:text-ink" aria-label="Dismiss" onClick={() => dismiss(toast.id)}>
            ×
          </button>
        </div>
      ))}
    </div>
  );
}

export const VIDEO_TYPE_LABELS: Record<string, string> = {
  auto: "Auto (AI picks format)",
  "2d_animated": "Full 2D Animated",
  "3d_animated": "Full 3D Animated",
  block_world: "Block World 3D",
  jungle_band: "Clay and paper band",
  cartoon: "Cartoon-Style Animated",
  image_to_video: "Image-to-Video Animation",
  motion_graphics: "Motion Graphics",
  image_based: "Basic Image-Based",
  hybrid: "Hybrid (Multi-Engine)",
  storybook: "Storybook (your cast on painted backgrounds)",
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
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [name, setName] = useState("Curiosity Desk");
  const [problem, setProblem] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    api<{ username: string }>("/api/auth/me")
      .then(() => api<{ name: string }>("/api/settings"))
      .then((settings) => {
        if (cancelled) return;
        setName(settings.name);
        setProblem("");
        setReady(true);
      })
      .catch((error: unknown) => {
        // An ended session is handled inside api() (sign out + redirect). Anything else, such as
        // the backend restarting or the network dropping, is not a reason to log out: retry.
        if (cancelled || (error instanceof Error && error.message === "Login required")) return;
        setProblem(error instanceof Error ? error.message : "Could not reach the studio server");
        retry = setTimeout(() => setAttempt((n) => n + 1), 5000);
      });
    return () => {
      cancelled = true;
      if (retry) clearTimeout(retry);
    };
  }, [router, attempt]);

  if (!ready) {
    if (problem) {
      return (
        <div className="grid min-h-screen place-items-center px-6 text-center">
          <div className="max-w-md space-y-3">
            <p className="font-display text-3xl">Can't reach the studio server</p>
            <p className="text-sm opacity-70">{problem}</p>
            <p className="text-sm opacity-70">You're still logged in. Retrying every few seconds…</p>
            <button
              className="rounded-full border px-4 py-2 text-sm"
              onClick={() => setAttempt((n) => n + 1)}
              type="button"
            >
              Retry now
            </button>
          </div>
        </div>
      );
    }
    return <div className="grid min-h-screen place-items-center font-display text-3xl">Opening the studio…</div>;
  }

  return (
    <WebSocketProvider>
      <StudioFrame name={name}>
        {children}
      </StudioFrame>
    </WebSocketProvider>
  );
}

function StudioFrame({ name, children }: { name: string; children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const badge = useInboxCount();
  const [shows, setShows] = useState<ShowSummary[]>([]);
  // Refreshed when the inbox count moves (a video finished or was decided) and when a show is edited.
  const loadShows = useCallback(() => {
    getShows().then((rows) => setShows(rows.filter((row) => row.status === "active" && row.id !== "other"))).catch(() => {});
  }, []);
  useEffect(() => {
    loadShows();
    window.addEventListener(SHOWS_CHANGED, loadShows);
    return () => window.removeEventListener(SHOWS_CHANGED, loadShows);
  }, [loadShows, badge.count]);

  return (
    <InboxBadgeContext.Provider value={badge}>
      <div className="min-h-screen lg:grid lg:grid-cols-[250px_1fr]">
        <aside className="sticky top-0 z-20 flex items-center gap-2 overflow-x-auto bg-sidebar px-3 py-2.5 text-paper lg:h-screen lg:flex-col lg:items-stretch lg:gap-1 lg:overflow-y-auto lg:px-5 lg:py-7">
          <div className="mr-2 shrink-0 lg:mb-6 lg:mr-0">
            <p className="hidden text-[11px] uppercase tracking-[0.22em] text-[#d7cbb8] lg:block">AI Media Factory</p>
            <p className="font-display text-lg leading-none text-[#f6f1e6] lg:text-3xl">{name}</p>
          </div>

          <Link
            href="/new"
            aria-current={pathname.startsWith("/new") ? "page" : undefined}
            className="shrink-0 rounded-full bg-accent px-3 py-2 text-center text-sm font-semibold text-white hover:opacity-90 lg:mb-2 lg:rounded-xl"
          >
            + New video
          </Link>

          {NAV_GROUPS.map((group) => (
            <NavGroup key={group.title || "inbox"} title={group.title} links={group.links} pathname={pathname} inboxCount={badge.count} shows={shows} />
          ))}

          <div className="ml-auto flex shrink-0 items-center gap-2 lg:ml-0 lg:mt-auto lg:flex-col lg:items-stretch lg:pt-6">
            <ConnectionBadge />
            <button
              className="shrink-0 rounded-full border border-white/15 px-3 py-2 text-sm text-[#d7cbb8] hover:bg-white/10"
              onClick={() => {
                getRealtimeClient().disconnect();
                clearToken();
                router.replace("/login");
              }}
              type="button"
            >
              Log out
            </button>
          </div>
        </aside>
        <main className="mx-auto w-full min-w-0 max-w-6xl px-4 py-6 pb-24 sm:px-8 sm:pt-8">{children}</main>
      </div>
      <PhoneNav pathname={pathname} inboxCount={badge.count} />
      <ToastStack />
    </InboxBadgeContext.Provider>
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
        <h1 className="pt-1 font-display text-4xl leading-snug sm:text-5xl sm:leading-snug">{title}</h1>
        {subtitle ? <p className="mt-1 max-w-2xl text-sm text-muted">{subtitle}</p> : null}
      </div>
      {action ? <div className="flex flex-wrap items-center gap-2">{action}</div> : null}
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
