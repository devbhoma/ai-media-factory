"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { PageHeader } from "@/components/Shell";
import { api } from "@/lib/api";

type Item = {
  script_id: string;
  episode_id: string | null;
  title: string;
  series: string | null;
  script_status: string;
  episode_state: string | null;
  when: string | null;
};

export default function CalendarPage() {
  const [items, setItems] = useState<Item[]>([]);

  useEffect(() => {
    api<Item[]>("/api/calendar").then(setItems).catch(() => setItems([]));
  }, []);

  const groups = new Map<string, Item[]>();
  for (const item of items) {
    const key = item.when ? new Date(item.when).toLocaleDateString() : "Undated";
    groups.set(key, [...(groups.get(key) || []), item]);
  }

  return (
    <div>
      <PageHeader kicker="Schedule" title="Content calendar" />
      {[...groups.entries()].map(([day, rows]) => (
        <section key={day} className="mb-6">
          <h2 className="mb-2 font-display text-2xl">{day}</h2>
          <div className="space-y-2">
            {rows.map((item) => (
              <Link
                key={item.script_id}
                href={item.episode_id && item.episode_state && item.episode_state !== "draft" ? `/production/${item.episode_id}` : `/scripts/${item.script_id}`}
                className="desk-card block p-4 transition hover:border-ink/40"
              >
                <p className="text-xs uppercase tracking-[0.16em] text-muted">
                  {item.series?.replace(/_/g, " ") || "short"} · {item.script_status}
                  {item.episode_state ? ` · ${item.episode_state}` : ""}
                </p>
                <p className="text-lg">{item.title}</p>
              </Link>
            ))}
          </div>
        </section>
      ))}
      {items.length === 0 ? <p className="text-muted">Scripts and episodes will land here.</p> : null}
    </div>
  );
}
