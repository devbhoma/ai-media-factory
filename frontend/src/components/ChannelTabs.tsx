"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export type AreaTab = { href: string; label: string; exact?: boolean; also?: string[] };

export const SHOW_TABS: AreaTab[] = [
  { href: "/shows", label: "Shows" },
  { href: "/cast", label: "Characters" },
  { href: "/episodes", label: "All work", also: ["/topics", "/stories", "/scripts", "/production"] },
];

export const PUBLISH_TABS: AreaTab[] = [
  { href: "/calendar", label: "Calendar" },
  { href: "/publishing", label: "Uploads" },
  { href: "/analytics", label: "Results" },
];

export const SETTINGS_TABS: AreaTab[] = [
  { href: "/settings", label: "Channel" },
  { href: "/automation", label: "Autopilot" },
  { href: "/templates", label: "Video looks" },
  { href: "/account", label: "Account" },
];

/** The four full lists behind "All work", across every show. */
export const WORK_TABS: AreaTab[] = [
  { href: "/episodes", label: "Board" },
  { href: "/topics", label: "Ideas" },
  { href: "/stories", label: "Stories" },
  { href: "/scripts", label: "Scripts" },
  { href: "/production", label: "Videos" },
];

export function tabActive(tab: AreaTab, pathname: string): boolean {
  if (tab.exact) return pathname === tab.href;
  return [tab.href, ...(tab.also || [])].some((path) => pathname === path || pathname.startsWith(`${path}/`));
}

/** The tab bar shared by the pages of one menu area. */
export function AreaTabs({ tabs, label, small = false }: { tabs: AreaTab[]; label: string; small?: boolean }) {
  const pathname = usePathname();
  return (
    <nav aria-label={label} className="-mx-1 mb-4 flex gap-1 overflow-x-auto px-1">
      {tabs.map((tab) => {
        const active = tabActive(tab, pathname);
        return (
          <Link key={tab.href} href={tab.href} aria-current={active ? "page" : undefined}
            className={`shrink-0 rounded-full border px-3 ${small ? "py-1 text-xs" : "py-1.5 text-sm"} ${active ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}

export const ShowTabs = () => <AreaTabs tabs={SHOW_TABS} label="Shows" />;
export const PublishTabs = () => <AreaTabs tabs={PUBLISH_TABS} label="Publishing" />;
export const SettingsTabs = () => <AreaTabs tabs={SETTINGS_TABS} label="Settings" />;

export type Crumb = { label: string; href?: string };

/** "Shows › बंटी का घर › Scripts": where this page is, with a way back at every step. */
export function Crumbs({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted">
      {items.map((item, index) => (
        <span key={`${item.label}-${index}`} className="flex items-center gap-2">
          {index ? <span aria-hidden>›</span> : null}
          {item.href ? <Link className="underline-offset-2 hover:text-ink hover:underline" href={item.href}>{item.label}</Link>
            : <span aria-current="page" className="text-ink">{item.label}</span>}
        </span>
      ))}
    </nav>
  );
}

/** Top of the full lists: back to the shows, and between the lists. */
export function WorkTabs() {
  const pathname = usePathname();
  const here = WORK_TABS.find((tab) => tabActive(tab, pathname));
  return (
    <>
      <Crumbs items={[{ label: "Shows", href: "/shows" }, { label: "All work", href: "/episodes" }, { label: here?.label || "Board" }]} />
      <AreaTabs tabs={WORK_TABS} label="All work" small />
    </>
  );
}
