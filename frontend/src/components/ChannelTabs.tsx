"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export type AreaTab = { href: string; label: string; exact?: boolean };

export const EPISODE_TABS: AreaTab[] = [
  { href: "/episodes", label: "Board", exact: true },
  { href: "/topics", label: "Topics" },
  { href: "/stories", label: "Stories" },
  { href: "/scripts", label: "Scripts" },
  { href: "/production", label: "Videos" },
  { href: "/publishing", label: "Publishing" },
];

export const CHANNEL_TABS: AreaTab[] = [
  { href: "/series", label: "Series & cast" },
  { href: "/automation", label: "Autopilot" },
  { href: "/templates", label: "Formats" },
  { href: "/categories", label: "Categories" },
  { href: "/settings", label: "Settings" },
];

export function tabActive(tab: AreaTab, pathname: string): boolean {
  return tab.exact ? pathname === tab.href : pathname.startsWith(tab.href);
}

/** The tab bar shared by the pages of one menu area (Episodes, Channel). */
export function AreaTabs({ tabs, label }: { tabs: AreaTab[]; label: string }) {
  const pathname = usePathname();
  return (
    <nav aria-label={label} className="-mx-1 mb-4 flex gap-1 overflow-x-auto px-1">
      {tabs.map((tab) => {
        const active = tabActive(tab, pathname);
        return (
          <Link key={tab.href} href={tab.href} aria-current={active ? "page" : undefined}
            className={`shrink-0 rounded-full border px-3 py-1.5 text-sm ${active ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function ChannelTabs() {
  return <AreaTabs tabs={CHANNEL_TABS} label="Channel" />;
}

export function EpisodeTabs() {
  return <AreaTabs tabs={EPISODE_TABS} label="Episodes" />;
}
