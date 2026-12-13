"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export const CHANNEL_TABS: Array<[string, string]> = [
  ["/series", "Series & cast"],
  ["/automation", "Autopilot"],
  ["/templates", "Formats"],
  ["/categories", "Categories"],
  ["/settings", "Settings"],
];

/** One "Channel" area: the channel's setup pages share this tab bar instead of five menu items. */
export function ChannelTabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="Channel" className="-mx-1 mb-4 flex gap-1 overflow-x-auto px-1">
      {CHANNEL_TABS.map(([href, label]) => {
        const active = pathname.startsWith(href);
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined}
            className={`shrink-0 rounded-full border px-3 py-1.5 text-sm ${active ? "border-ink bg-ink text-paper" : "border-line bg-card text-muted hover:border-ink/40"}`}>
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
