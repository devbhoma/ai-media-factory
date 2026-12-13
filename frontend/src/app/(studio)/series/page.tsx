"use client";

import { PageHeader } from "@/components/Shell";
import { SeriesManager } from "@/components/series";

import { ChannelTabs } from "@/components/ChannelTabs";
export default function SeriesPage() {
  return (
    <div>
      <ChannelTabs />
      <PageHeader kicker="Channel" title="Series & cast" subtitle="Recurring shows and the characters who appear in every episode." />
      <SeriesManager />
    </div>
  );
}
